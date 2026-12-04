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
    return rehash({'protocol': 1, 'files': files})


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
            return updater.enroll(self.home)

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
        self.assertFalse(list((self.root / 'current').resolve().rglob('__pycache__')))
        self.assertEqual(updater.update(self.home)['installed'], expected['release'])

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

            def run(ok=True):
                result = subprocess.run([sys.executable, str(self.home / '.local/bin/agent-memory-update'), 'run'],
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
        value = bundle(); value['protocol'] = 2; invalid.append(value)
        value = bundle(); value['release'] = 'a' * 64; invalid.append(value)
        value = bundle(); value['files']['service/client.py']['content'] = 'invalid syntax !'; invalid.append(rehash(value))
        for value in invalid:
            with self.subTest(release=value['release']), patch.object(updater, 'fetch', return_value=value):
                with self.assertRaises((ValueError, SyntaxError)):
                    updater.update(self.home)
                self.assertEqual(updater.installed(self.root), before)

    def test_rejects_generation_drift_and_preserves_active_release(self):
        self.enroll()
        release = updater.installed(self.root)
        extra = self.root / 'releases' / release / 'service/json.py'
        extra.write_text('raise SystemExit(1)')
        with self.assertRaisesRegex(ValueError, 'Unexpected generation'):
            updater.update(self.home)
        self.assertEqual(updater.installed(self.root), release)

    def test_link_switch_recovers_after_interrupted_temporary_link(self):
        (self.root / 'current.new').symlink_to('missing')
        updater.atomic_link(self.root / 'current', Path('releases') / ('a' * 64))
        updater.atomic_link(self.root / 'current', Path('releases') / ('b' * 64))
        self.assertEqual(updater.installed(self.root), 'b' * 64)

    def test_no_manager_or_unreachable_server_does_not_change_existing_install(self):
        binary = self.home / '.local/bin/agent-memory-client'
        binary.parent.mkdir(parents=True)
        binary.write_text('old')
        with patch.object(updater, 'systemctl', side_effect=RuntimeError('no manager')):
            with self.assertRaises(RuntimeError):
                updater.enroll(self.home)
        self.assertEqual(binary.read_text(), 'old')
        self.assertFalse((self.root / 'enrollment.json').exists())
        self.enroll()
        before = updater.installed(self.root)
        self.server.stop()
        with self.assertRaises(OSError):
            updater.update(self.home)
        self.assertEqual(updater.installed(self.root), before)

    def test_origin_change_and_local_link_changes_fail_closed(self):
        self.enroll()
        settings = json.loads(self.config.read_text())
        settings['url'] = 'https://elsewhere.example'
        self.config.write_text(json.dumps(settings))
        with self.assertRaisesRegex(ValueError, 'origin changed'):
            updater.update(self.home)
        path = next(iter(self.links))
        path.unlink()
        path.write_text('custom')
        with self.assertRaisesRegex(ValueError, 'changed locally'):
            updater.update(self.home)
        self.assertEqual(path.read_text(), 'custom')

    def test_server_host_cannot_be_enrolled(self):
        (self.home / '.config/agent-memory/server.toml').write_text('')
        with self.assertRaisesRegex(ValueError, 'server host'):
            self.enroll()

    def test_timer_failure_is_repairable_by_enrollment_retry(self):
        def fail(*args):
            if args[0] == 'enable':
                raise RuntimeError('timer start failed')
        with patch.object(updater, 'systemctl', side_effect=fail):
            with self.assertRaises(RuntimeError):
                updater.enroll(self.home)
        self.assertTrue((self.root / 'enrollment.json').exists())
        self.enroll()
        updater.check_links(self.links)
        unit = (self.home / '.config/systemd/user/agent-memory-client-update.service').read_text()
        self.assertIn('agent-memory-update" run', unit)
        self.assertIn('ExecStart="' + sys.executable + '" ', unit)
        self.assertNotIn('sudo', unit)


if __name__ == '__main__':
    unittest.main()
