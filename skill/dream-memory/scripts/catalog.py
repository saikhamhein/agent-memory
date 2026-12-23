#!/usr/bin/env python3
"""Inventory local logs and keep each content version pending until reviewed.

Scan (default) emits an immutable batch path as `sessions` for dream start.
After successful processing, --ack BATCH acknowledges its exact hashes; repeat
--only LOCATOR to acknowledge a reviewed subset. Scans never acknowledge work.
No transcript contents are copied. State lives under $XDG_STATE_HOME/agent-memory.
"""
import argparse
import datetime as dt
import fcntl
import hashlib
import json
import os
from pathlib import Path
import re
import sys
import tempfile

HASH = re.compile(r'[a-f0-9]{64}')
PROVIDERS = {'codex', 'claude', 'deepseek', 'antigravity'}


def scan(home):
    paths = []
    for provider, directory in [('codex', '.codex/sessions'), ('codex', '.codex/archived_sessions'),
                                ('claude', '.claude/projects')]:
        root = home / directory
        if root.exists():
            paths.extend((provider, p) for p in root.rglob('*.jsonl'))
    root = home / '.dsh/sessions'
    if root.exists():
        for directory in root.glob('*/*'):
            variants = sorted(directory.glob('session.v*.jsonl*'), key=lambda p: int(p.name.split('.')[1][1:]))
            if variants:
                paths.append(('deepseek', variants[-1]))
    for directory in ('.gemini/antigravity/brain', '.gemini/antigravity-cli/brain', '.gemini/antigravity-ide/brain'):
        root = home / directory
        if root.exists():
            paths.extend(('antigravity', p) for p in root.glob('*/.system_generated/logs/transcript.jsonl'))
    return sorted(paths, key=lambda x: (x[0], str(x[1])))


def encoded(value):
    return json.dumps(value, sort_keys=True, indent=2) + '\n'


def atomic_write(path, text):
    temporary = None
    try:
        with tempfile.NamedTemporaryFile('w', encoding='utf-8', dir=path.parent, delete=False) as f:
            temporary = Path(f.name)
            f.write(text)
            f.flush()
            os.fsync(f.fileno())
        temporary.replace(path)
        fd = os.open(path.parent, os.O_RDONLY | os.O_DIRECTORY)
        try:
            os.fsync(fd)
        finally:
            os.close(fd)
    finally:
        if temporary is not None:
            temporary.unlink(missing_ok=True)


def read_state(out):
    path = out / 'review-state.json'
    state = json.loads(path.read_text()) if path.exists() else {'version': 1, 'acknowledged': {}, 'pending': []}
    if not isinstance(state, dict) or set(state) != {'version', 'acknowledged', 'pending'} or type(state['version']) is not int or state['version'] != 1:
        raise ValueError('Invalid review state; refusing to discard acknowledgements')
    acknowledged = state['acknowledged']
    if not isinstance(acknowledged, dict):
        raise ValueError('Invalid acknowledged map')
    for locator, hashes in acknowledged.items():
        if not Path(locator).is_absolute() or not isinstance(hashes, list) or any(
                not isinstance(h, str) or not HASH.fullmatch(h) for h in hashes):
            raise ValueError('Invalid acknowledged entry')
    if not isinstance(state['pending'], list):
        raise ValueError('Invalid pending review list')
    identities = set()
    for row in state['pending']:
        if not isinstance(row, dict) or set(row) != {'source', 'locator', 'sha256', 'mtime_ns'}:
            raise ValueError('Invalid pending version')
        validate_batch([{k: row[k] for k in ('source', 'locator', 'sha256')}])
        key = (row['locator'], row['sha256'])
        if key in identities or type(row['mtime_ns']) is not int:
            raise ValueError('Duplicate or invalid pending version')
        identities.add(key)
    return state


def validate_batch(batch):
    if not isinstance(batch, list):
        raise ValueError('A batch must be a list of sessions')
    seen = set()
    for row in batch:
        if not isinstance(row, dict) or set(row) != {'source', 'locator', 'sha256'}:
            raise ValueError('Invalid batch entry')
        if row['source'] not in PROVIDERS or not isinstance(row['locator'], str) or not Path(row['locator']).is_absolute():
            raise ValueError('Invalid batch source or locator')
        if not isinstance(row['sha256'], str) or not HASH.fullmatch(row['sha256']) or row['locator'] in seen:
            raise ValueError('Invalid or duplicate batch hash/locator')
        seen.add(row['locator'])
    return batch


def acknowledge(out, batch_path, only):
    # Immutable, content-addressed manifests prevent a later scan from changing
    # the list that a reviewer is acknowledging. Arbitrary manifests are rejected.
    batch_path = batch_path.resolve()
    if batch_path.parent != (out / 'batches').resolve():
        raise ValueError('--ack must name an immutable sessions batch emitted by this catalog')
    text = batch_path.read_text()
    digest = hashlib.sha256(text.encode()).hexdigest()
    if batch_path.name != digest + '.json':
        raise ValueError('Batch content does not match its filename')
    batch = validate_batch(json.loads(text))
    selected = set(only) if only else {row['locator'] for row in batch}
    if not selected <= {row['locator'] for row in batch}:
        raise ValueError('--only must name a locator in the offered batch')
    state = read_state(out)
    added = 0
    for row in batch:
        if row['locator'] not in selected:
            continue
        hashes = state['acknowledged'].setdefault(row['locator'], [])
        if row['sha256'] not in hashes:
            hashes.append(row['sha256'])
            added += 1
    state['pending'] = [row for row in state['pending'] if row['sha256'] not in state['acknowledged'].get(row['locator'], [])]
    atomic_write(out / 'review-state.json', encoded(state))
    return {'acknowledged': len(selected), 'new_acknowledgements': added, 'batch': str(batch_path)}


def fingerprint(provider, path):
    def identity(stat):
        return stat.st_dev, stat.st_ino, stat.st_size, stat.st_mtime_ns, stat.st_ctime_ns
    with path.open('rb') as f:
        before = os.fstat(f.fileno())
        sha = hashlib.sha256()
        for block in iter(lambda: f.read(1024 * 1024), b''):
            sha.update(block)
        after = os.fstat(f.fileno())
    current = path.stat()
    return {'provider': provider, 'path': str(path), 'bytes': after.st_size, 'mtime_ns': after.st_mtime_ns,
            'sha256': sha.hexdigest(), 'stable_during_scan': identity(before) == identity(after) == identity(current)}


def catalog(home, out):
    state = read_state(out)
    previous_path = out / 'latest-catalog.json'
    previous = json.loads(previous_path.read_text()) if previous_path.exists() else {'files': []}
    old = {f['path']: f for f in previous['files']}
    result = {'created': dt.datetime.now(dt.timezone.utc).isoformat(), 'files': [], 'errors': [],
              'meaning': 'Inventory only. Only explicit batch acknowledgement records reviewed content.'}
    for provider, path in scan(home):
        try:
            row = fingerprint(provider, path)
            row['changed_since_previous_scan'] = old.get(str(path), {}).get('sha256') != row['sha256']
            row['pending_review'] = row['sha256'] not in state['acknowledged'].get(str(path), [])
            result['files'].append(row)
        except OSError as error:
            result['errors'].append({'path': str(path), 'error': str(error)})
    current = {row['path']: row for row in result['files']}
    versions = {(row['locator'], row['sha256']): row for row in state['pending']}
    # Preserve old discoveries on first upgrade as pending, never as acknowledgements.
    # Afterwards the durable queue also retains unavailable/replaced content versions.
    for row in [*previous['files'], *result['files']]:
        if row.get('stable_during_scan') and row['sha256'] not in state['acknowledged'].get(row['path'], []):
            key = (row['path'], row['sha256'])
            versions.setdefault(key, {'source': row['provider'], 'locator': row['path'],
                                      'sha256': row['sha256'], 'mtime_ns': row['mtime_ns']})
    state['pending'] = sorted(versions.values(), key=lambda row: (row['mtime_ns'], row['locator'], row['sha256']))
    available, unavailable = [], []
    for row in state['pending']:
        present = current.get(row['locator'])
        if present and present['stable_during_scan'] and present['sha256'] == row['sha256']:
            available.append(row)
        else:
            unavailable.append(row)
    result['missing_since_previous_scan'] = sorted(set(old) - set(current))
    result['unavailable_versions'] = unavailable
    # Oldest available content first; unavailable content remains in coverage,
    # but cannot starve readable work. Scans never clear the durable queue.
    sessions = [{k: row[k] for k in ('source', 'locator', 'sha256')} for row in available]
    atomic_write(out / 'review-state.json', encoded(state))
    text = encoded(sessions)
    batches = out / 'batches'
    batches.mkdir(mode=0o700, exist_ok=True)
    batch = batches / (hashlib.sha256(text.encode()).hexdigest() + '.json')
    if batch.exists():
        if batch.read_text() != text:
            raise ValueError('Existing immutable batch is corrupt')
    else:
        atomic_write(batch, text)
    atomic_write(previous_path, encoded(result))
    # Compatibility/debug view only; never use this mutable path for acknowledgement.
    atomic_write(out / 'changed-sessions.json', text)
    return {'files': len(result['files']), 'changed': sum(f['changed_since_previous_scan'] for f in result['files']),
            'pending': len(state['pending']), 'unavailable': len(unavailable),
            'unstable': sum(not f['stable_during_scan'] for f in result['files']), 'errors': len(result['errors']),
            'catalog': str(previous_path), 'sessions': str(batch), 'selected': len(sessions)}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--home', type=Path, default=Path.home())
    parser.add_argument('--root', type=Path, help='State directory; default $XDG_STATE_HOME/agent-memory')
    parser.add_argument('--ack', type=Path, help='Acknowledge an immutable batch only after successful review')
    parser.add_argument('--only', action='append', default=[], help='Reviewed locator within --ack batch; repeat for a subset')
    args = parser.parse_args()
    if args.only and not args.ack:
        parser.error('--only requires --ack')
    root = args.root or Path(os.environ.get('XDG_STATE_HOME') or args.home / '.local/state') / 'agent-memory'
    out = root.resolve() / 'sources'
    out.mkdir(parents=True, mode=0o700, exist_ok=True)
    # Serialize scanners and acknowledgements so concurrent updates cannot lose hashes.
    with os.fdopen(os.open(out / '.catalog.lock', os.O_CREAT | os.O_RDWR, 0o600), 'r+') as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        try:
            result = acknowledge(out, args.ack, args.only) if args.ack else catalog(args.home.resolve(), out)
        except (OSError, ValueError, KeyError, TypeError) as error:
            print(f'Error: {error}', file=sys.stderr)
            return 1
    print(json.dumps(result))
    return 0


if __name__ == '__main__':
    sys.exit(main())
