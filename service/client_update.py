#!/usr/bin/env python3
"""Enroll a Linux client once, then install complete releases from its memory server."""
import argparse
import fcntl
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile
import time
import urllib.parse
import urllib.request

FILES = frozenset(('service/client.py', 'service/client_update.py',
    'hooks/agent-memory-recall.py', 'skill/dream-memory/SKILL.md',
    'skill/dream-memory/scripts/catalog.py', 'ops/client-daily-reflection.md', 'README.md'))
MAX_BYTES = 2 * 1024 * 1024
DIGEST = re.compile(r'[0-9a-f]{64}\Z')


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def digest(data):
    return hashlib.sha256(data).hexdigest()


def validate(bundle):
    if not isinstance(bundle, dict) or set(bundle) != {'protocol', 'release', 'files'}:
        raise ValueError('Invalid release envelope')
    if type(bundle['protocol']) is not int or bundle['protocol'] != 1:
        raise ValueError('Unsupported update protocol')
    files = bundle['files']
    if not isinstance(files, dict) or set(files) != FILES:
        raise ValueError('Release must contain exactly the supported files')
    canonical, total = '', 0
    for name in sorted(FILES):
        entry = files[name]
        if not isinstance(entry, dict) or set(entry) != {'sha256', 'content'} or not isinstance(entry['content'], str):
            raise ValueError('Invalid release file')
        data = entry['content'].encode()
        total += len(data)
        if total > MAX_BYTES or digest(data) != entry['sha256']:
            raise ValueError('Release size or file digest mismatch')
        canonical += name + '\0' + entry['sha256'] + '\n'
        if name.endswith('.py'):
            compile(entry['content'], name, 'exec')
    if digest(canonical.encode()) != bundle['release']:
        raise ValueError('Release identity mismatch')
    return bundle['release']


def atomic_file(path, text, mode=0o600):
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile('w', encoding='utf-8', dir=path.parent, delete=False) as out:
        temporary = Path(out.name)
        try:
            out.write(text)
            out.flush()
            os.fsync(out.fileno())
            os.chmod(temporary, mode)
            temporary.replace(path)
        finally:
            temporary.unlink(missing_ok=True)


def atomic_link(path, target):
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix='.link-', dir=path.parent) as work:
        temporary = Path(work) / 'link'
        temporary.symlink_to(target)
        temporary.replace(path)


def trusted_url(url):
    parsed = urllib.parse.urlsplit(url)
    if (parsed.scheme not in ('https', 'http') or not parsed.hostname or parsed.username or
            parsed.password or parsed.query or parsed.fragment or parsed.path not in ('', '/')):
        raise ValueError('Updates require a plain HTTPS server origin')
    if parsed.scheme == 'http' and parsed.hostname not in ('127.0.0.1', '::1'):
        raise ValueError('HTTP updates are allowed only on literal loopback')
    _ = parsed.port  # Reject malformed ports before saving an enrollment.
    return url.rstrip('/')


def fetch(config, origin):
    settings = json.loads(config.read_text())
    if trusted_url(settings['url']) != origin:
        raise ValueError('Server origin changed; explicit re-enrollment is required')
    request = urllib.request.Request(origin + '/v1/client-release',
        headers={'Authorization': 'Bearer ' + settings['token']})
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}), NoRedirect())
    with opener.open(request, timeout=30) as response:
        data = response.read(MAX_BYTES + 1)
    if len(data) > MAX_BYTES:
        raise ValueError('Release response too large')
    bundle = json.loads(data)
    validate(bundle)
    return bundle


def locations(home):
    root = home / '.local/share/agent-memory-client'
    current = root / 'current'
    return root, {
        home / '.local/bin/agent-memory-client': current / 'service/client.py',
        home / '.local/bin/agent-memory-update': current / 'service/client_update.py',
        home / '.claude/hooks/agent-memory-recall.py': current / 'hooks/agent-memory-recall.py',
        home / '.claude/skills/dream-memory': current / 'skill/dream-memory',
        home / '.agents/skills/dream-memory': current / 'skill/dream-memory',
    }


def installed(root):
    current = root / 'current'
    if not current.is_symlink():
        if current.exists():
            raise ValueError('Managed current path is not a symlink')
        return None
    target = current.readlink()
    if target.parent != Path('releases') or not DIGEST.fullmatch(target.name):
        raise ValueError('Invalid current release link')
    return target.name


def check_links(links):
    for path, target in links.items():
        if not path.is_symlink() or path.readlink() != target:
            raise ValueError('Managed installation changed locally: ' + str(path))


def smoke(generation, config):
    # Fixed commands only. A release is executable software from the enrolled server.
    for script, args in (('service/client.py', ['--config', str(config), 'status']),
                         ('service/client_update.py', ['--help'])):
        result = subprocess.run([sys.executable, '-I', str(generation / script), *args],
            capture_output=True, text=True, timeout=40)
        if result.returncode:
            raise ValueError('Candidate smoke check failed: ' + script)


def stage(root, bundle, config):
    release = validate(bundle)
    releases = root / 'releases'
    if root.is_symlink() or releases.is_symlink():
        raise ValueError('Managed release directories must not be symlinks')
    releases.mkdir(parents=True, exist_ok=True)
    destination = releases / release
    if destination.exists() or destination.is_symlink():
        # A previous failed attempt may have left a complete generation; never trust its name alone.
        expected_dirs = {str(parent) for name in FILES for parent in Path(name).parents if str(parent) != '.'}
        if destination.is_symlink() or not destination.is_dir():
            raise ValueError('Invalid generation directory')
        for path in destination.rglob('*'):
            relative = str(path.relative_to(destination))
            if path.is_symlink() or (relative not in FILES and relative not in expected_dirs):
                raise ValueError('Unexpected generation entry')
        for name, entry in bundle['files'].items():
            path = destination / name
            if path.is_symlink() or not path.is_file() or digest(path.read_bytes()) != entry['sha256']:
                raise ValueError('Existing generation has local changes')
    else:
        with tempfile.TemporaryDirectory(prefix='.stage-', dir=releases) as work:
            tree = Path(work) / 'tree'
            tree.mkdir()
            for name, entry in bundle['files'].items():
                atomic_file(tree / name, entry['content'], 0o755 if name.endswith('.py') else 0o644)
            smoke(tree, config)
            tree.rename(destination)
        return release
    smoke(destination, config)
    return release


def units(home):
    # systemd quotes literal paths; never interpolate a shell command or use a release-provided unit.
    def quoted(path):
        text = str(path).replace('%', '%%').replace('$', '$$')
        if '\n' in text or '\r' in text:
            raise ValueError('Newlines are not supported in installation paths')
        return '"' + text.replace('\\', '\\\\').replace('"', '\\"') + '"'
    command = quoted(sys.executable) + ' ' + quoted(home / '.local/bin/agent-memory-update')
    return {
        'agent-memory-client-update.service': '[Unit]\nDescription=Update shared memory client and skill\n'
            '[Service]\nType=oneshot\nExecStart=' + command + ' run\nTimeoutStartSec=180\nUMask=0077\n',
        'agent-memory-client-update.timer': '[Unit]\nDescription=Check shared memory client releases\n'
            '[Timer]\nOnStartupSec=1min\nOnUnitActiveSec=5min\nRandomizedDelaySec=30s\n'
            '[Install]\nWantedBy=timers.target\n',
    }


def systemctl(*args):
    subprocess.run(['systemctl', '--user', *args], check=True, capture_output=True, text=True, timeout=30)


def enroll(home):
    if sys.version_info < (3, 11):
        raise ValueError('Client updates require Python 3.11 or newer')
    if (home / '.config/agent-memory/server.toml').exists():
        raise ValueError('This is a server host; use update-local.sh there')
    root, links = locations(home)
    enrollment = root / 'enrollment.json'
    config = home / '.config/agent-memory/client.json'
    origin = trusted_url(json.loads(config.read_text())['url'])
    if enrollment.exists():
        existing = json.loads(enrollment.read_text())
        if existing != {'protocol': 1, 'origin': origin}:
            raise ValueError('Existing enrollment differs; inspect it before changing trust')
        check_links(links)
    systemctl('show-environment')  # A usable user manager is required, before modifying installation.
    bundle = fetch(config, origin)
    release = stage(root, bundle, config)
    if not enrollment.exists():
        backup = root / 'bootstrap-backup'
        if backup.exists():
            raise ValueError('Incomplete enrollment; inspect bootstrap-backup before retrying')
        backup.mkdir()
        changed = []
        previous = installed(root)
        try:
            for index, (path, target) in enumerate(links.items()):
                saved = backup / str(index)
                path.parent.mkdir(parents=True, exist_ok=True)
                if path.exists() or path.is_symlink():
                    path.rename(saved)
                changed.append((path, saved))
                atomic_link(path, target)
            atomic_link(root / 'current', Path('releases') / release)
            atomic_file(enrollment, json.dumps({'protocol': 1, 'origin': origin}) + '\n')
        except Exception:
            for path, saved in reversed(changed):
                path.unlink(missing_ok=True)
                if saved.exists() or saved.is_symlink():
                    saved.rename(path)
            if previous:
                atomic_link(root / 'current', Path('releases') / previous)
            else:
                (root / 'current').unlink(missing_ok=True)
            backup.rmdir()
            raise
    for name, content in units(home).items():
        atomic_file(home / '.config/systemd/user' / name, content)
    systemctl('daemon-reload')
    systemctl('enable', '--now', 'agent-memory-client-update.timer')
    return update(home)


def update(home):
    root, links = locations(home)
    enrollment = json.loads((root / 'enrollment.json').read_text())
    if enrollment.get('protocol') != 1:
        raise ValueError('Unsupported enrollment protocol')
    check_links(links)
    config = home / '.config/agent-memory/client.json'
    bundle = fetch(config, enrollment['origin'])
    before = installed(root)
    release = stage(root, bundle, config)
    if release != before:
        if before:
            atomic_link(root / 'previous', Path('releases') / before)
        atomic_link(root / 'current', Path('releases') / release)
    receipt = {'installed': release, 'previous': before if before != release else previous_release(root),
               'checked_at': int(time.time()), 'error': None}
    atomic_file(root / 'status.json', json.dumps(receipt) + '\n')
    return receipt


def previous_release(root):
    path = root / 'previous'
    return path.readlink().name if path.is_symlink() else None


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('command', choices=('enroll', 'run', 'status'))
    args = parser.parse_args()
    home = Path.home()
    root, _ = locations(home)
    if args.command == 'status':
        receipt = json.loads((root / 'status.json').read_text()) if (root / 'status.json').exists() else {}
        print(json.dumps({'enrolled': (root / 'enrollment.json').exists(), **receipt}))
        return
    root.mkdir(parents=True, exist_ok=True, mode=0o700)
    with (root / 'update.lock').open('a') as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        try:
            result = enroll(home) if args.command == 'enroll' else update(home)
        except Exception as error:
            # Record the error class, not exception text which could include a URL credential.
            atomic_file(root / 'status.json', json.dumps({'installed': installed(root),
                'checked_at': int(time.time()), 'error': type(error).__name__}) + '\n')
            print('Update failed: ' + str(error), file=sys.stderr)
            raise SystemExit(1) from None
        print(json.dumps(result))


if __name__ == '__main__':
    main()
