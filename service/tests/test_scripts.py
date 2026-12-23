"""catalog.py and the dream docs (design §4.3 C, triage X1, X3, X23-X28)."""
import json
import importlib.util
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

from service.tests.harness import REPO, SERVICE


class CatalogTests(unittest.TestCase):
    CATALOG = REPO / 'skill/dream-memory/scripts/catalog.py'

    def home_with_log(self, tmp):
        home = Path(tmp) / 'home'
        log = home / '.claude/projects/p/a.jsonl'
        log.parent.mkdir(parents=True)
        log.write_text('{}\n')
        return home

    def catalog(self, *arguments, **options):
        env = {key: value for key, value in os.environ.items() if key != 'XDG_STATE_HOME'}
        ran = subprocess.run([sys.executable, str(self.CATALOG), *arguments], check=True, capture_output=True,
                             text=True, timeout=30, env=env | options)
        return json.loads(ran.stdout)

    def test_repeated_scans_reuse_immutable_batch_without_acknowledging(self):
        with tempfile.TemporaryDirectory() as tmp:
            home, root = self.home_with_log(tmp), Path(tmp) / 'root'
            first = self.catalog('--home', str(home), '--root', str(root))
            second = self.catalog('--home', str(home), '--root', str(root))
            self.assertEqual(first['sessions'], second['sessions'])
            self.assertEqual((first['pending'], second['pending'], second['changed']), (1, 1, 0))
            self.assertEqual(len(list((root / 'sources/batches').iterdir())), 1)

    def test_writes_outside_the_checkout_by_default(self):
        with tempfile.TemporaryDirectory() as tmp:
            home = self.home_with_log(tmp)
            sessions = Path(self.catalog('--home', str(home))['sessions'])
            self.assertEqual(sessions.parent, home / '.local/state/agent-memory/sources/batches')
            self.assertTrue(sessions.is_file())

    def test_honours_xdg_state_home(self):
        with tempfile.TemporaryDirectory() as tmp:
            home, state = self.home_with_log(tmp), Path(tmp) / 'state'
            sessions = Path(self.catalog('--home', str(home), XDG_STATE_HOME=str(state))['sessions'])
            self.assertEqual(sessions.parent, state / 'agent-memory/sources/batches')

    def test_offers_every_pending_log_and_only_acknowledged_content_leaves_queue(self):
        with tempfile.TemporaryDirectory() as tmp:
            home, root = self.home_with_log(tmp), Path(tmp) / 'root'
            for n in range(100):
                (home / f'.claude/projects/p/extra-{n}.jsonl').write_text('{}\n')
            args = ('--home', str(home), '--root', str(root))
            first = self.catalog(*args)
            self.assertEqual(first['selected'], 101)
            self.assertNotIn('sessions_left_out', first)
            self.assertEqual(self.catalog(*args)['pending'], 101)
            ack = self.catalog(*args, '--ack', first['sessions'])
            self.assertEqual(ack['new_acknowledgements'], 101)
            self.assertEqual(self.catalog(*args)['selected'], 0)
            self.assertEqual(self.catalog(*args, '--ack', first['sessions'])['new_acknowledgements'], 0)
            self.assertEqual(self.catalog(*args)['pending'], 0)

    def test_late_ack_preserves_new_content_and_other_reviewers_acknowledgements(self):
        with tempfile.TemporaryDirectory() as tmp:
            home, root = self.home_with_log(tmp), Path(tmp) / 'root'
            args = ('--home', str(home), '--root', str(root))
            old = self.catalog(*args)
            (home / '.claude/projects/p/a.jsonl').write_text('{"new":true}\n')
            new = self.catalog(*args)
            self.catalog(*args, '--ack', old['sessions'])
            self.assertEqual(self.catalog(*args)['pending'], 1)
            self.catalog(*args, '--ack', new['sessions'])
            self.catalog(*args, '--ack', old['sessions'])
            self.assertEqual(self.catalog(*args)['pending'], 0)

    def test_partial_ack_and_unoffered_or_modified_manifests(self):
        with tempfile.TemporaryDirectory() as tmp:
            home, root = self.home_with_log(tmp), Path(tmp) / 'root'
            (home / '.claude/projects/p/b.jsonl').write_text('{}\n')
            args = ('--home', str(home), '--root', str(root))
            first = self.catalog(*args)
            rows = json.loads(Path(first['sessions']).read_text())
            self.catalog(*args, '--ack', first['sessions'], '--only', rows[0]['locator'])
            self.assertEqual(self.catalog(*args)['pending'], 1)
            for path in [root / 'sources/changed-sessions.json', Path(first['sessions'])]:
                path.write_text('[]\n')
                run = subprocess.run([sys.executable, str(self.CATALOG), *args, '--ack', str(path)], capture_output=True)
                self.assertNotEqual(run.returncode, 0)
            self.assertEqual(len(json.loads((root / 'sources/review-state.json').read_text())['acknowledged']), 1)

    def test_legacy_discovery_does_not_fabricate_review_and_corruption_fails_closed(self):
        with tempfile.TemporaryDirectory() as tmp:
            home, root = self.home_with_log(tmp), Path(tmp) / 'root'
            args = ('--home', str(home), '--root', str(root))
            self.catalog(*args)  # latest-catalog alone is what the legacy scanner left.
            self.assertEqual(self.catalog(*args)['pending'], 1)
            (root / 'sources/review-state.json').write_text('{broken')
            result = subprocess.run([sys.executable, str(self.CATALOG), *args], capture_output=True)
            self.assertNotEqual(result.returncode, 0)
            self.assertEqual((root / 'sources/review-state.json').read_text(), '{broken')

    def test_unavailable_and_replaced_versions_stay_in_coverage(self):
        with tempfile.TemporaryDirectory() as tmp:
            home, root = self.home_with_log(tmp), Path(tmp) / 'root'
            args = ('--home', str(home), '--root', str(root))
            log = home / '.claude/projects/p/a.jsonl'
            self.catalog(*args)
            log.write_text('{"replacement":true}\n')
            newer = self.catalog(*args)
            self.assertEqual((newer['pending'], newer['unavailable'], newer['selected']), (2, 1, 1))
            log.unlink()
            for _ in range(2):
                result = self.catalog(*args)
                self.assertEqual((result['pending'], result['unavailable'], result['selected']), (2, 2, 0))
            log.write_text('{"replacement":true}\n')
            result = self.catalog(*args)
            self.assertEqual((result['pending'], result['unavailable'], result['selected']), (2, 1, 1))

    def test_unstable_log_is_deferred(self):
        spec = importlib.util.spec_from_file_location('catalog_test', self.CATALOG)
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        with tempfile.TemporaryDirectory() as tmp:
            home, out = self.home_with_log(tmp), Path(tmp) / 'sources'
            out.mkdir()
            real = module.fingerprint
            def unstable(*args):
                return dict(real(*args), stable_during_scan=False)
            with patch.object(module, 'fingerprint', unstable):
                result = module.catalog(home, out)
            self.assertEqual((result['unstable'], result['pending'], result['selected']), (1, 0, 0))
            self.assertEqual(module.catalog(home, out)['selected'], 1)

    def test_scans_antigravity_compact_transcripts_only(self):
        with tempfile.TemporaryDirectory() as tmp:
            home, root = Path(tmp) / 'home', Path(tmp) / 'root'
            expected = []
            for idx, iface in enumerate(('antigravity', 'antigravity-cli', 'antigravity-ide')):
                logs = home / f'.gemini/{iface}/brain/conv-{idx}/.system_generated/logs'
                logs.mkdir(parents=True)
                compact = logs / 'transcript.jsonl'
                compact.write_text('{"type":"USER_INPUT","content":"hello"}\n')
                (logs / 'transcript_full.jsonl').write_text('{"type":"USER_INPUT","content":"full"}\n')
                expected.append(('antigravity', str(compact.resolve())))
            result = self.catalog('--home', str(home), '--root', str(root))
            self.assertEqual((result['files'], result['selected']), (3, 3))
            rows = json.loads(Path(result['sessions']).read_text())
            self.assertEqual(sorted((r['source'], r['locator']) for r in rows), sorted(expected))
            ack = self.catalog('--home', str(home), '--root', str(root), '--ack', result['sessions'])
            self.assertEqual(ack['new_acknowledgements'], 3)


class DocsTests(unittest.TestCase):
    """The skill and the daily prompt may only name commands that exist (X3, X23)."""
    DOCS = [REPO / 'skill/dream-memory/SKILL.md', REPO / 'ops/daily-memory-dream.md']

    def help_text(self, *command):
        return subprocess.run([sys.executable, str(SERVICE / 'client.py'), *command, '-h'],
                              capture_output=True, text=True, timeout=20).stdout

    def commands(self, text):
        """Client command lines written in backticks or code blocks: [(subcommand words, flags)]."""
        spans = re.findall(r'`([^`\n]+)`', text) + re.findall(r'```.*?\n(.*?)```', text, re.S)
        found = []
        for span in spans:
            for line in span.splitlines():
                if 'agent-memory-client' not in line:
                    continue
                words = [w.strip('`.,;:()"\'') for w in line.split('agent-memory-client', 1)[1].split()]
                words = [w for w in words if w and w != '…']
                flags = [w for w in words if w.startswith('--') and w != '--config']
                positional = []
                skip = False
                for w in words:
                    if skip:
                        skip = False
                    elif w == '--config':
                        skip = True
                    elif not w.startswith('-'):
                        positional.append(w)
                if positional:
                    found.append((positional, flags))
        return found

    def test_only_real_client_commands_are_named(self):
        top = self.help_text()
        self.assertIn('dream', top)
        for doc in self.DOCS:
            text = doc.read_text()
            self.assertEqual(re.findall(r'\bmemory_[a-z][a-z_]*', text), [], f'{doc.name} names MCP tools')
            for positional, flags in self.commands(text):
                sub = positional[:2] if positional[0] == 'dream' and len(positional) > 1 else positional[:1]
                self.assertIn(sub[0], top, f'{doc.name}: unknown client command {sub}')
                if len(sub) == 2:
                    self.assertIn(sub[1], self.help_text('dream'), f'{doc.name}: unknown dream command {sub}')
                for flag in flags:
                    self.assertIn(flag, self.help_text(*sub), f'{doc.name}: {sub} has no {flag}')

    def test_the_dream_cycle_matches_the_contract(self):
        text = '\n'.join(doc.read_text() for doc in self.DOCS)
        self.assertTrue('dream_running' in text, 'docs must say what to do on a dream_running 409 (X10)')
        self.assertTrue('hour' in text, 'docs must give the stale-dream rule: cancel one older than an hour (X10)')
        self.assertNotIn('observations_consumed', text)  # X10 removed it
        self.assertIsNone(re.search(r'\breviewed\s*[=:]|`reviewed`', text), 'the adopt body has no reviewed flag (X14)')
        self.assertIn('maintainer.json', text)  # dreams run through the client CLI with the maintenance credential
        self.assertIn('4,000', text)  # the pinned budget the report states


if __name__ == '__main__':
    unittest.main()
