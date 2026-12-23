"""Client-only enrollment and updates; all homes, releases and servers are temporary."""
import importlib.util
import json
from pathlib import Path
import subprocess
import sys
import unittest
from unittest.mock import patch

from service.tests.harness import REPO, SERVICE, start_server

spec = importlib.util.spec_from_file_location('client_update', SERVICE / 'client_update.py')
updater = importlib.util.module_from_spec(spec)
spec.loader.exec_module(updater)


def bundle(extra=''):
    files = {name: {'content': (REPO / name).read_text()} for name in updater.FILES}
    files['README.md']['content'] += extra
    return rehash({'protocol': 2, 'files': files})


def rehash(value):
    canonical = ''
    for name, entry in sorted(value['files'].items()):
        entry['sha256'] = updater.digest(entry['content'].encode())
        canonical += name + '\0' + entry['sha256'] + '\n'
    value['release'] = updater.digest(canonical.encode())
    return value


class UpdateTests(unittest.TestCase):
    def setUp(self):
        self.server = start_server(self)
        self.home, self.env = self.server.home()
        (self.home / '.config/agent-memory/server.toml').unlink()
        self.config = self.home / '.config/agent-memory/client.json'
        self.root, self.links = updater.locations(self.home)
        self.root.mkdir(parents=True)

    def enroll(self):
        with patch.object(updater, 'systemctl'):
            origin = json.loads(self.config.read_text())['url']
            approved = updater.fetch(self.config, origin)['release']
            return updater.enroll(self.home, approved)

    def apply(self):
        return updater.update(self.home, bundle()['release'])

    def test_real_release_matches_source_and_enrollment_preserves_credentials(self):
        expected = bundle()
        received = updater.fetch(self.config, self.server.url)
        self.assertEqual(received, expected, 'Rebuild release server after embedded source changes')
        before = self.config.read_bytes()
        binary = self.home / '.local/bin/agent-memory-client'
        binary.parent.mkdir(parents=True)
        binary.write_text('old client')
        skill = self.home / '.agents/skills/dream-memory'
        skill.mkdir(parents=True)
        (skill / 'SKILL.md').write_text('old skill')
        result = self.enroll()
        self.assertEqual(result['installed'], expected['release'])
        self.assertEqual(self.config.read_bytes(), before)
        self.assertEqual((self.root / 'bootstrap-backup/0').read_text(), 'old client')
        self.assertEqual((self.root / 'bootstrap-backup/4/SKILL.md').read_text(), 'old skill')
        updater.check_links(self.links)
        self.assertEqual((skill / 'SKILL.md').read_text(), expected['files']['skill/dream-memory/SKILL.md']['content'])
        hook = subprocess.run([sys.executable, str(self.home / '.claude/hooks/agent-memory-recall.py')],
            input=json.dumps({'cwd': str(self.home), 'source': 'startup'}), capture_output=True,
            text=True, env=self.env, timeout=20)
        self.assertEqual(hook.returncode, 0, hook.stderr)
        self.assertIn('Shared agent memory', hook.stdout)
        agy_hook = subprocess.run([sys.executable, str(self.home / '.gemini/config/hooks/agent-memory-recall.py')],
            input=json.dumps({'conversationId': 'conv-1', 'workspacePaths': [str(self.home)], 'hookEventName': 'SessionStart'}),
            capture_output=True, text=True, env=self.env, timeout=20)
        self.assertEqual(agy_hook.returncode, 0, agy_hook.stderr)
        self.assertIn('Shared agent memory', json.loads(agy_hook.stdout)['injectSteps'][0]['systemMessage']['systemMessage'])
        self.assertFalse(list((self.root / 'current').resolve().rglob('__pycache__')))
        self.assertEqual(self.apply()['installed'], expected['release'])

    def test_existing_enrollment_backfills_antigravity_hook_and_refuses_local_edits(self):
        self.enroll()
        agy = self.home / '.gemini/config/hooks/agent-memory-recall.py'
        agy.unlink()  # Simulate an earlier enrollment created before Antigravity support existed.
        self.apply()
        self.assertTrue(agy.is_symlink())
        self.assertEqual(agy.readlink(), self.links[agy])
        agy.unlink()
        agy.write_text('custom hook')
        with self.assertRaisesRegex(ValueError, 'changed locally'):
            self.apply()
        self.assertEqual(agy.read_text(), 'custom hook')

    def test_installed_updater_progresses_a_b_c_and_rolls_back_failed_candidate(self):
        # A real HTTP release source permits exercising the installed executable and its successor.
        import http.server
        import threading
        selected = [bundle('\nA')]
        server = self.server

        class Handler(http.server.BaseHTTPRequestHandler):
            def do_GET(self):
                if self.path == '/v1/client-release':
                    body = selected[0]
                elif self.path == '/v1/status':
                    body = server.api('GET', '/v1/status')[1]
                    body['client_release'] = selected[0]['release']
                else:
                    self.send_error(404)
                    return
                if self.headers.get('Authorization') != 'Bearer fixture-agent-session':
                    self.send_error(401)
                    return
                encoded = json.dumps(body).encode()
                self.send_response(200)
                self.send_header('Content-Length', str(len(encoded)))
                self.end_headers()
                self.wfile.write(encoded)

            def log_message(self, *args):
                pass

        with http.server.ThreadingHTTPServer(('127.0.0.1', 0), Handler) as http:
            worker = threading.Thread(target=http.serve_forever, daemon=True)
            worker.start()
            self.addCleanup(http.shutdown)
            self.config.write_text(json.dumps({'url': 'http://127.0.0.1:' + str(http.server_port),
                'token': 'fixture-agent-session'}))
            self.enroll()
            first = updater.installed(self.root)

            def run(ok=True, command='apply'):
                args = [command]
                if command == 'apply':
                    args += ['--approved-release', selected[0]['release']]
                result = subprocess.run([sys.executable, str(self.home / '.local/bin/agent-memory-update'), *args],
                    capture_output=True, text=True, env=self.env, timeout=50)
                self.assertEqual(result.returncode == 0, ok, result.stderr)
                return result

            broken = bundle('\nbroken')
            broken['files']['service/client.py']['content'] = 'raise SystemExit(7)\n'
            selected[0] = rehash(broken)
            run(ok=False)
            self.assertEqual(updater.installed(self.root), first)
            self.assertIsNotNone(json.loads((self.root / 'status.json').read_text())['error'])
            selected[0] = bundle('\nB')
            second = selected[0]['release']
            run(command='run')
            self.assertEqual(updater.installed(self.root), first)  # An old timer command cannot install.
            run()
            self.assertEqual(updater.installed(self.root), second)
            self.assertEqual(updater.previous_release(self.root), first)
            selected[0] = bundle('\nC')
            run()
            self.assertEqual(updater.installed(self.root), selected[0]['release'])
            self.assertEqual(updater.previous_release(self.root), second)
            http.shutdown()
            worker.join(timeout=5)

    def test_rejects_untrusted_origins(self):
        for origin in ('http://example.com', 'http://localhost', 'https://u:p@example.com',
                       'https://example.com/?token=x', 'https://example.com/path', 'file:///tmp/x'):
            with self.subTest(origin=origin), self.assertRaises(ValueError):
                updater.trusted_url(origin)
        self.assertEqual(updater.trusted_url('https://example.com/'), 'https://example.com')
        self.assertEqual(updater.trusted_url('http://[::1]:8787'), 'http://[::1]:8787')

    def test_invalid_bundle_never_replaces_current(self):
        self.enroll()
        before = updater.installed(self.root)
        invalid = []
        value = bundle(); value['files']['../escape'] = value['files'].pop('README.md'); invalid.append(value)
        value = bundle(); value['files']['README.md']['content'] += 'corrupt'; invalid.append(value)
        value = bundle(); value['protocol'] = 1; invalid.append(value)
        value = bundle(); value['release'] = 'a' * 64; invalid.append(value)
        value = bundle(); value['files']['service/client.py']['content'] = 'invalid syntax !'; invalid.append(rehash(value))
        for value in invalid:
            with self.subTest(release=value['release']), patch.object(updater, 'fetch', return_value=value):
                with self.assertRaises((ValueError, SyntaxError)):
                    updater.update(self.home, value['release'])
                self.assertEqual(updater.installed(self.root), before)

    def test_rejects_generation_drift_and_preserves_active_release(self):
        self.enroll()
        release = updater.installed(self.root)
        extra = self.root / 'releases' / release / 'service/json.py'
        extra.write_text('raise SystemExit(1)')
        with self.assertRaisesRegex(ValueError, 'Unexpected generation'):
            self.apply()
        self.assertEqual(updater.installed(self.root), release)

    def test_link_switch_recovers_after_interrupted_temporary_link(self):
        (self.root / 'current.new').symlink_to('missing')
        updater.atomic_link(self.root / 'current', Path('releases') / ('a' * 64))
        updater.atomic_link(self.root / 'current', Path('releases') / ('b' * 64))
        self.assertEqual(updater.installed(self.root), 'b' * 64)

    def test_unreachable_server_does_not_change_existing_install(self):
        binary = self.home / '.local/bin/agent-memory-client'
        binary.parent.mkdir(parents=True)
        binary.write_text('old')
        self.enroll()
        before = updater.installed(self.root)
        self.server.stop()
        with self.assertRaises(OSError):
            self.apply()
        self.assertEqual(updater.installed(self.root), before)

    def test_origin_change_and_local_link_changes_fail_closed(self):
        self.enroll()
        settings = json.loads(self.config.read_text())
        settings['url'] = 'https://elsewhere.example'
        self.config.write_text(json.dumps(settings))
        with self.assertRaisesRegex(ValueError, 'origin changed'):
            self.apply()
        path = next(iter(self.links))
        path.unlink()
        path.write_text('custom')
        with self.assertRaisesRegex(ValueError, 'changed locally'):
            self.apply()
        self.assertEqual(path.read_text(), 'custom')

    def test_colocated_server_does_not_exempt_client_from_approval(self):
        server_config = self.home / '.config/agent-memory/server.toml'
        server_config.write_text('server config stays separate')
        with self.assertRaises(ValueError):
            updater.enroll(self.home)
        self.assertFalse((self.root / 'current').exists())
        self.enroll()
        self.assertEqual(updater.installed(self.root), bundle()['release'])
        self.assertEqual(server_config.read_text(), 'server config stays separate')
        result = subprocess.run([sys.executable, str(self.home / '.local/bin/agent-memory-client'),
            'recall', '--query', 'installed client version check'], env=self.env, text=True,
            capture_output=True, timeout=20)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertNotIn('Update now or Later?', result.stdout)

    def test_approved_migration_disables_old_timer_and_never_creates_one(self):
        timer = self.home / '.config/systemd/user/agent-memory-client-update.timer'
        timer.parent.mkdir(parents=True)
        timer.write_text('old timer')
        with patch.object(updater, 'systemctl', side_effect=RuntimeError('no manager')):
            with self.assertRaises(RuntimeError):
                updater.enroll(self.home, bundle()['release'])
        self.assertFalse((self.root / 'enrollment.json').exists())
        with patch.object(updater, 'systemctl') as ctl:
            updater.enroll(self.home, bundle()['release'])
        ctl.assert_called_once_with('disable', '--now', 'agent-memory-client-update.timer')
        updater.check_links(self.links)
        self.assertFalse((timer.parent / 'agent-memory-client-update.service').exists())

    def test_missing_or_stale_approval_cannot_stage_or_enroll(self):
        with patch.object(updater, 'stage', side_effect=AssertionError('must not execute')):
            for approved in (None, 'bad', 'a' * 64):
                with self.subTest(approved=approved), self.assertRaises(ValueError):
                    updater.enroll(self.home, approved)
        self.assertFalse((self.root / 'enrollment.json').exists())
        self.enroll()
        before = updater.installed(self.root)
        with patch.object(updater, 'stage', side_effect=AssertionError('must not execute')):
            for approved in (None, 'b' * 64):
                with self.assertRaises(ValueError):
                    updater.update(self.home, approved)
            self.assertEqual(updater.check(self.home)['available_release'], before)
        self.assertEqual(updater.installed(self.root), before)

    def test_later_preserves_install_and_survives_failed_checks(self):
        self.enroll()
        before = updater.installed(self.root)
        deferred = updater.later(self.home, before)
        self.assertEqual(deferred['origin'], self.server.url)
        self.assertEqual(deferred['release'], before)
        self.server.stop()
        with self.assertRaises(OSError):
            updater.check(self.home)
        self.assertEqual(json.loads((self.root / 'deferred.json').read_text()), deferred)
        self.assertEqual(updater.installed(self.root), before)

    def test_deployed_protocol_one_updater_rejects_consent_release(self):
        # Freeze the already deployed implementation rather than simulating its validator.
        # Frozen from commit bc121fd52029bd152a1807d0f83950c4efa9e7a5; works in source archives too.
        old = (SERVICE / 'tests/fixtures/client_update_v1.py').read_bytes()
        self.assertEqual(updater.digest(old), '4ec2e701e6eb9fab30f45072f0c14b1087c1d49709096684acce96c47a5bf53a')
        script = self.server.root / 'old-updater.py'
        script.write_bytes(old)
        self.enroll()
        before = updater.installed(self.root)
        (self.root / 'enrollment.json').write_text(json.dumps({'protocol': 1, 'origin': self.server.url}))
        generations = set((self.root / 'releases').iterdir())
        result = subprocess.run([sys.executable, str(script), 'run'], env=self.env,
            capture_output=True, text=True, timeout=30)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn('Unsupported update protocol', result.stderr)
        self.assertEqual(updater.installed(self.root), before)
        self.assertEqual(set((self.root / 'releases').iterdir()), generations)


    def test_windows_layout_uses_pointer_files_launchers_and_skill_copies(self):
        # Windows users cannot create symlinks; the same flow runs with files there.
        # This host has no cmd.exe to run the launchers; enrollment must still try them on Windows.
        with patch.object(updater, 'WINDOWS', True), patch.object(updater, 'smoke_launchers') as launched:
            root, links = updater.locations(self.home)
            self.assertIn(self.home / '.local/bin/agent-memory-client.cmd', links)
            first = self.enroll()['installed']
            launched.assert_called_once_with(links, self.config)
            current = root / 'current'
            self.assertFalse(current.is_symlink())
            self.assertEqual(current.read_text(), 'releases/' + first)
            self.assertFalse([path for path in links if path.is_symlink()])
            updater.check_links(links)
            skill = self.home / '.claude/skills/dream-memory'
            self.assertEqual((skill / 'SKILL.md').read_text(),
                             bundle()['files']['skill/dream-memory/SKILL.md']['content'])
            command = (self.home / '.local/bin/agent-memory-client.cmd').read_text()
            self.assertIn(str(current), command)
            self.assertNotIn(first, command)  # Launchers follow `current`; updates need not rewrite them.
            hook = subprocess.run([sys.executable, '-I', str(self.home / '.claude/hooks/agent-memory-recall.py')],
                input=json.dumps({'cwd': str(self.home), 'source': 'startup'}), capture_output=True,
                text=True, env=self.env, timeout=20)
            self.assertEqual(hook.returncode, 0, hook.stderr)
            self.assertIn('Shared agent memory', hook.stdout)
            agy_hook = subprocess.run([sys.executable, '-I', str(self.home / '.gemini/config/hooks/agent-memory-recall.py')],
                input=json.dumps({'conversationId': 'conv-win', 'workspacePaths': [str(self.home)]}),
                capture_output=True, text=True, env=self.env, timeout=20)
            self.assertEqual(agy_hook.returncode, 0, agy_hook.stderr)
            self.assertIn('Shared agent memory', json.loads(agy_hook.stdout)['injectSteps'][0]['systemMessage']['systemMessage'])

            newer = bundle()
            newer['files']['skill/dream-memory/SKILL.md']['content'] += '\nWindows copy refresh\n'
            newer = rehash(newer)
            with patch.object(updater, 'fetch', return_value=newer):
                self.assertEqual(updater.update(self.home, newer['release'])['installed'], newer['release'])
            self.assertEqual(updater.previous_release(root), first)
            self.assertIn('Windows copy refresh', (skill / 'SKILL.md').read_text())
            self.assertFalse(list(skill.parent.glob('.dream-memory.*')))
            updater.check_links(links)

            # A copy that fails midway is put back, so copies keep matching `current`.
            third = bundle()
            third['files']['skill/dream-memory/SKILL.md']['content'] += '\nnever installed\n'
            third = rehash(third)
            copies = [0]
            real_copy = updater.shutil.copytree

            def copy_failing_second(*args, **kwargs):
                copies[0] += 1
                if copies[0] == 2:
                    raise OSError('file in use')
                return real_copy(*args, **kwargs)
            with patch.object(updater, 'fetch', return_value=third), \
                    patch.object(updater.shutil, 'copytree', side_effect=copy_failing_second):
                with self.assertRaises(OSError):
                    updater.update(self.home, third['release'])
            self.assertEqual(updater.installed(root), newer['release'])
            updater.check_links(links)
            self.assertNotIn('never installed', (skill / 'SKILL.md').read_text())

            # A damaged pointer makes the hook stub exit quietly instead of running another file.
            current.write_text('../../elsewhere.py')
            hook = subprocess.run([sys.executable, '-I', str(self.home / '.claude/hooks/agent-memory-recall.py')],
                input='{}', capture_output=True, text=True, env=self.env, timeout=20)
            self.assertEqual((hook.returncode, hook.stdout), (0, ''), hook.stderr)
            current.write_text('releases/' + newer['release'])

            # An earlier release's launcher template is still managed, and the update rewrites it.
            stub = self.home / '.claude/hooks/agent-memory-recall.py'
            stub.write_text('# ' + updater.MANAGED + ': an earlier template\n')
            with patch.object(updater, 'fetch', return_value=newer):
                updater.update(self.home, newer['release'])
            self.assertIn('runpy', stub.read_text())
            stub.write_text('custom')
            with patch.object(updater, 'fetch', return_value=newer):
                with self.assertRaisesRegex(ValueError, 'changed locally'):
                    updater.update(self.home, newer['release'])
            updater.place(stub, links[stub])

            # Windows backfills a missing Antigravity stub from earlier enrollments and refuses local edits.
            agy_stub = self.home / '.gemini/config/hooks/agent-memory-recall.py'
            agy_stub.unlink()
            with patch.object(updater, 'fetch', return_value=newer):
                updater.update(self.home, newer['release'])
            self.assertIn('runpy', agy_stub.read_text())
            agy_stub.write_text('custom agy')
            with patch.object(updater, 'fetch', return_value=newer):
                with self.assertRaisesRegex(ValueError, 'changed locally'):
                    updater.update(self.home, newer['release'])
            updater.place(agy_stub, links[agy_stub])

            (skill / 'SKILL.md').write_text('edited')
            with patch.object(updater, 'fetch', return_value=newer):
                with self.assertRaisesRegex(ValueError, 'changed locally'):
                    updater.update(self.home, newer['release'])
            self.assertEqual(updater.installed(root), newer['release'])


if __name__ == '__main__':
    unittest.main()
