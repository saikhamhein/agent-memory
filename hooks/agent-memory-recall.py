#!/usr/bin/env python3
"""SessionStart hook for Claude Code and Antigravity: inject the shared-memory start view once per session.

~/.claude/hooks/agent-memory-recall.py and ~/.gemini/config/hooks/agent-memory-recall.py link here;
the client is service/client.py beside it. If the service is down or hangs, it injects the read-only
mirror's INDEX.md, cut to fit the 10,000-character cap. Each run appends one line to
~/.cache/agent-memory/recall-log.jsonl, so missed injections show up. It always exits 0. The client
reads ~/.config/agent-memory/client.json; the mirror is <database dir>/mnt, with the database named
in ~/.config/agent-memory/server.toml."""
import hashlib
import json
from pathlib import Path
import subprocess
import sys
import time
import tomllib

CLIENT = Path(__file__).resolve().parents[1] / 'service/client.py'
CONFIG = Path.home() / '.config/agent-memory'
LOG = Path.home() / '.cache/agent-memory/recall-log.jsonl'
START_MAX = 9500  # recall.rs START_MAX: Claude Code shows only a preview above 10,000 characters
sys.path.insert(0, str(CLIENT.parent))
sys.dont_write_bytecode = True  # Managed release generations contain only verified package files.
try:
    from client import canonical_root  # the main checkout for a worktree, so the log names the project
except Exception:  # without the client, from_service fails too; log cwd
    canonical_root = str


def from_service(project):
    try:
        recalled = subprocess.run([sys.executable, str(CLIENT), 'recall', '--project', project,
                                   '--client', 'session-start'], capture_output=True, encoding='utf-8',
                                  errors='replace', timeout=10)
    except (OSError, subprocess.SubprocessError):
        return ''
    return recalled.stdout if recalled.returncode == 0 else ''


def from_mirror():
    try:
        config = tomllib.loads((CONFIG / 'server.toml').read_text(encoding='utf-8'))
        selected = json.loads((CONFIG / 'client.json').read_text(encoding='utf-8'))
        # A server on this computer is not necessarily the server this session selected.
        if selected['url'].rstrip('/') != 'http://' + config['listen']:
            return ''
        token_hash = hashlib.sha256(selected['token'].encode()).hexdigest()
        if not any(t['sha256'] == token_hash and 'recall' in t['capabilities'] for t in config['tokens']):
            return ''
        index = Path(config['database']).with_name('mnt') / 'shared-agent-memory/INDEX.md'
        text = ('The memory service is unavailable; this is the mirror index. Use the mirror files until it is back.\n\n'
                + index.read_text(encoding='utf-8'))
    except (OSError, ValueError, KeyError, TypeError, AttributeError):
        return ''
    if len(text) <= START_MAX:
        return text
    tail = f'… truncated; full index: {index}\n'
    return text[:text.rfind('\n', 0, START_MAX - len(tail)) + 1] + tail


def string(value):
    return value if isinstance(value, str) else ''


def pick_project(event, antigravity):
    cwd = string(event.get('cwd'))
    if antigravity and isinstance(event.get('workspacePaths'), list):
        workspace = next((p for p in event['workspacePaths'] if isinstance(p, str) and p), '')
        if workspace:
            if cwd:
                try:
                    if Path(cwd).resolve().is_relative_to(Path(workspace).resolve()):
                        return cwd
                except (OSError, ValueError):
                    pass
            return workspace
    return cwd or str(Path.cwd())


try:
    event = json.load(sys.stdin)
    event = event if isinstance(event, dict) else {}
except ValueError:
    event = {}
antigravity = any(k in event for k in ('conversationId', 'workspacePaths', 'artifactDirectoryPath'))
source = string(event.get('source')) or ('antigravity' if antigravity else '')
project = canonical_root(pick_project(event, antigravity))
session_id = string(event.get('session_id')) or string(event.get('conversationId'))
if source in ('resume', 'fork'):  # the resumed or forked transcript already holds the start view
    text, via = '', 'skipped'
else:
    text, via = from_service(project), 'service'
    if not text:
        text, via = from_mirror(), 'index'
    if not text:
        via = 'none'
try:
    LOG.parent.mkdir(parents=True, exist_ok=True)
    with LOG.open('a', encoding='utf-8') as log:
        log.write(json.dumps({'ts': time.strftime('%Y-%m-%dT%H:%M:%S%z'), 'session_id': session_id,
                              'source': source, 'project': project, 'chars': len(text),
                              'ok': via != 'none', 'via': via}) + '\n')
except OSError:
    pass
if antigravity:
    print(json.dumps({'injectSteps': [{'systemMessage': {'systemMessage': text}}]} if text else {}))
elif text:
    print(json.dumps({'hookSpecificOutput': {'hookEventName': 'SessionStart', 'additionalContext': text}}))
