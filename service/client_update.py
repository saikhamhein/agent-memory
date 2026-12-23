#!/usr/bin/env python3
"""Check for client releases; install only the exact release approved by the local user."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
import time
import urllib.parse
import urllib.request

try:
    import fcntl
except ImportError:  # Windows
    fcntl = None
    import msvcrt

# Windows users cannot create symlinks without Developer Mode or elevation, so there the managed
# paths are generated launchers and skill copies, and `current`/`previous` are pointer files.
WINDOWS = os.name == 'nt'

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
    if type(bundle['protocol']) is not int or bundle['protocol'] != 2:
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
    # newline='' keeps the exact release bytes; Windows cannot replace a file that is still open.
    with tempfile.NamedTemporaryFile('w', encoding='utf-8', newline='', dir=path.parent, delete=False) as out:
        temporary = Path(out.name)
        try:
            out.write(text)
            out.flush()
            os.fsync(out.fileno())
        except BaseException:
            out.close()
            temporary.unlink(missing_ok=True)
            raise
    try:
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


def request(config, origin, path, limit=MAX_BYTES):
    settings = json.loads(config.read_text())
    if trusted_url(settings['url']) != origin:
        raise ValueError('Server origin changed; explicit re-enrollment is required')
    outgoing = urllib.request.Request(origin + path,
        headers={'Authorization': 'Bearer ' + settings['token']})
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}), NoRedirect())
    with opener.open(outgoing, timeout=30) as response:
        data = response.read(limit + 1)
    if len(data) > limit:
        raise ValueError('Release response too large')
    return json.loads(data)


def fetch(config, origin):
    bundle = request(config, origin, '/v1/client-release')
    validate(bundle)
    return bundle


def locations(home):
    root = home / '.local/share/agent-memory-client'
    current = root / 'current'
    command = '.cmd' if WINDOWS else ''
    return root, {
        home / ('.local/bin/agent-memory-client' + command): current / 'service/client.py',
        home / ('.local/bin/agent-memory-update' + command): current / 'service/client_update.py',
        home / '.claude/hooks/agent-memory-recall.py': current / 'hooks/agent-memory-recall.py',
        home / '.claude/skills/dream-memory': current / 'skill/dream-memory',
        home / '.agents/skills/dream-memory': current / 'skill/dream-memory',
        home / '.gemini/config/hooks/agent-memory-recall.py': current / 'hooks/agent-memory-recall.py',
    }


def backfilled_links(home):
    """Managed links added after earlier enrollments; absent on old installs, never overwritten if modified."""
    return frozenset((home / '.gemini/config/hooks/agent-memory-recall.py',))


def read_pointer(root, name):
    path = root / name
    if WINDOWS:
        if not path.exists() and not path.is_symlink():
            return None
        if path.is_symlink() or not path.is_file():
            raise ValueError('Managed ' + name + ' path is not a pointer file')
        target = Path(path.read_text(encoding='utf-8').strip())
    else:
        if not path.is_symlink():
            if path.exists():
                raise ValueError('Managed ' + name + ' path is not a symlink')
            return None
        target = path.readlink()
    if target.parent != Path('releases') or not DIGEST.fullmatch(target.name):
        raise ValueError('Invalid ' + name + ' release link')
    return target.name


def set_pointer(root, name, release):
    if WINDOWS:
        atomic_file(root / name, 'releases/' + release, 0o644)  # No newline: cmd's `set /p` reads it whole.
    else:
        atomic_link(root / name, Path('releases') / release)


def installed(root):
    return read_pointer(root, 'current')


def generation(target):
    """Split a managed target `<root>/current/<file>` into (root, file)."""
    current = next(parent for parent in target.parents if parent.name == 'current')
    return current.parent, target.relative_to(current)


MANAGED = 'Managed by agent-memory-update'


def launcher(path, target):
    """The text of a Windows launcher; it follows `current` like the POSIX symlinks do.

    Launchers carry MANAGED rather than being compared byte for byte: each release writes its own
    template, and a later release must still recognize an earlier one's launchers."""
    root, relative = generation(target)
    if path.suffix == '.cmd':
        return (f'@echo off\r\nrem {MANAGED}: runs the current release.\r\nsetlocal\r\n'
                f'set /p AGENT_MEMORY_GENERATION=<"{root / "current"}"\r\n'
                f'python -I "{root}\\%AGENT_MEMORY_GENERATION%\\{relative}" %*\r\n'
                'exit /b %ERRORLEVEL%\r\n')
    return ('#!/usr/bin/env python3\n'
            f'"""{MANAGED}: runs the current release\'s copy of this file."""\n'
            'from pathlib import Path\nimport re\nimport runpy\nimport sys\n\n'
            f'root = Path({str(root)!r})\n'
            'try:\n'
            "    generation = (root / 'current').read_text(encoding='utf-8').strip()\n"
            'except OSError:\n'
            "    generation = ''\n"
            "if not re.fullmatch('releases/[0-9a-f]{64}', generation):\n"
            '    sys.exit(0)  # Like the hook itself, never fail the session.\n'
            f'sys.argv[0] = str(root / generation / {relative.as_posix()!r})\n'
            "runpy.run_path(sys.argv[0], run_name='__main__')\n")


def files_of(path):
    """A directory's files and bytes, ignoring caches Python may write when a skill script runs."""
    return {str(file.relative_to(path)): file.read_bytes() for file in path.rglob('*')
            if file.is_file() and '__pycache__' not in file.parts}


def place(path, target, release=None):
    """Point a managed path at its target: a symlink, or on Windows a launcher or a skill copy.

    A copy comes from `release`, by default the installed one."""
    if not WINDOWS:
        atomic_link(path, target)
        return
    path.parent.mkdir(parents=True, exist_ok=True)
    if path.suffix in ('.cmd', '.py'):
        atomic_file(path, launcher(path, target), 0o755)
        return
    root, relative = generation(target)
    staged = path.with_name('.' + path.name + '.new')
    retired = path.with_name('.' + path.name + '.old')
    for leftover in (staged, retired):
        shutil.rmtree(leftover, ignore_errors=True)
    shutil.copytree(root / 'releases' / (release or installed(root)) / relative, staged)
    if path.exists():
        path.rename(retired)
    staged.rename(path)
    shutil.rmtree(retired, ignore_errors=True)


def refresh_copies(links, release):
    for path, target in links.items():
        if path.suffix not in ('.cmd', '.py'):
            place(path, target, release)


def smoke_launchers(links, config):
    """Run the installed Windows launchers: they use `python` from PATH, not this interpreter."""
    for path in links:
        if path.suffix == '.cmd':
            command = ['--config', str(config), 'status'] if path.stem == 'agent-memory-client' else ['--help']
            result = subprocess.run(['cmd', '/c', str(path), *command], capture_output=True, timeout=40)
            if result.returncode:
                raise ValueError('Launcher failed; is Python 3.11+ on PATH as `python`? ' + str(path))


def remove(path):
    if path.is_dir() and not path.is_symlink():
        shutil.rmtree(path)
    else:
        path.unlink(missing_ok=True)


def check_links(links, allow_missing=()):
    for path, target in links.items():
        if path in allow_missing and not path.exists() and not path.is_symlink():
            continue
        if WINDOWS:
            if path.is_symlink():
                unchanged = False
            elif path.suffix in ('.cmd', '.py'):
                unchanged = path.is_file() and MANAGED in path.read_bytes().decode(errors='replace')
            else:
                root, relative = generation(target)
                release = installed(root)
                unchanged = (release is not None and path.is_dir() and
                             files_of(path) == files_of(root / 'releases' / release / relative))
        else:
            unchanged = path.is_symlink() and path.readlink() == target
        if not unchanged:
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


def systemctl(*args):
    subprocess.run(['systemctl', '--user', *args], check=True, capture_output=True, text=True, timeout=30)


def stop_legacy_timer(home):
    if (home / '.config/systemd/user/agent-memory-client-update.timer').exists():
        systemctl('disable', '--now', 'agent-memory-client-update.timer')


def approved_bundle(config, origin, approved_release):
    if not isinstance(approved_release, str) or not DIGEST.fullmatch(approved_release):
        raise ValueError('Ask the local user first; --approved-release must name their accepted release')
    bundle = fetch(config, origin)
    if bundle['release'] != approved_release:
        raise ValueError('The offered release changed; ask the local user about the new release')
    return bundle


def receipt(root, release, before):
    result = {'installed': release, 'previous': before if before != release else previous_release(root),
              'checked_at': int(time.time()), 'error': None}
    atomic_file(root / 'status.json', json.dumps(result) + '\n')
    return result


def enroll(home, approved_release=None):
    if sys.version_info < (3, 11):
        raise ValueError('Client updates require Python 3.11 or newer')
    root, links = locations(home)
    enrollment = root / 'enrollment.json'
    config = home / '.config/agent-memory/client.json'
    origin = trusted_url(json.loads(config.read_text())['url'])
    if enrollment.exists():
        existing = json.loads(enrollment.read_text())
        if existing.get('protocol') not in (1, 2) or existing.get('origin') != origin:
            raise ValueError('Existing enrollment differs; inspect it before changing trust')
        check_links(links, allow_missing=backfilled_links(home))
    bundle = approved_bundle(config, origin, approved_release)
    release = stage(root, bundle, config)
    stop_legacy_timer(home)
    if not enrollment.exists():
        backup = root / 'bootstrap-backup'
        if backup.exists():
            raise ValueError('Incomplete enrollment; inspect bootstrap-backup before retrying')
        backup.mkdir()
        changed = []
        previous = installed(root)
        try:
            set_pointer(root, 'current', release)  # Before placing: Windows copies the skill from it.
            for index, (path, target) in enumerate(links.items()):
                saved = backup / str(index)
                path.parent.mkdir(parents=True, exist_ok=True)
                if path.exists() or path.is_symlink():
                    path.rename(saved)
                changed.append((path, saved))
                place(path, target)
            if WINDOWS:
                smoke_launchers(links, config)
            atomic_file(enrollment, json.dumps({'protocol': 2, 'origin': origin}) + '\n')
        except Exception:
            for path, saved in reversed(changed):
                remove(path)
                if saved.exists() or saved.is_symlink():
                    saved.rename(path)
            if previous:
                set_pointer(root, 'current', previous)
            else:
                (root / 'current').unlink(missing_ok=True)
            backup.rmdir()
            raise
        return receipt(root, release, None)
    return update(home, approved_release)


def update(home, approved_release=None):
    root, links = locations(home)
    backfilled = backfilled_links(home)
    enrollment = json.loads((root / 'enrollment.json').read_text())
    if enrollment.get('protocol') not in (1, 2):
        raise ValueError('Unsupported enrollment protocol')
    check_links(links, allow_missing=backfilled)
    config = home / '.config/agent-memory/client.json'
    bundle = approved_bundle(config, enrollment['origin'], approved_release)
    before = installed(root)
    release = stage(root, bundle, config)
    stop_legacy_timer(home)
    if release != before:
        if WINDOWS:  # Copies do not follow `current` by themselves; launchers do.
            try:
                refresh_copies(links, release)
            except Exception:
                refresh_copies(links, before)  # Keep copies matching `current`, or check_links fails later.
                raise
        if before:
            set_pointer(root, 'previous', before)
        set_pointer(root, 'current', release)
    if WINDOWS:  # Rewrite launchers from this updater's template; they need not match the earlier one.
        for path, target in links.items():
            if path.suffix in ('.cmd', '.py'):
                place(path, target)
    else:
        for path, target in links.items():
            if path in backfilled and not path.exists() and not path.is_symlink():
                place(path, target)
    atomic_file(root / 'enrollment.json', json.dumps({'protocol': 2, 'origin': enrollment['origin']}) + '\n')
    return receipt(root, release, before)


def check(home):
    root, _ = locations(home)
    config = home / '.config/agent-memory/client.json'
    origin = trusted_url(json.loads(config.read_text())['url'])
    if (root / 'enrollment.json').exists():
        origin = json.loads((root / 'enrollment.json').read_text())['origin']
    status = request(config, origin, '/v1/status', 65536)
    release = status.get('client_release')
    if not isinstance(release, str) or not DIGEST.fullmatch(release):
        raise ValueError('Server did not offer a valid release')
    return {'installed': installed(root), 'available_release': release,
            'update_available': installed(root) != release, 'approval_required': True}


def later(home, release):
    if not isinstance(release, str) or not DIGEST.fullmatch(release):
        raise ValueError('Specify the release the local user deferred')
    config = home / '.config/agent-memory/client.json'
    deferred = {'release': release, 'origin': trusted_url(json.loads(config.read_text())['url']),
                'until': int(time.time()) + 12 * 60 * 60}
    root, _ = locations(home)
    atomic_file(root / 'deferred.json', json.dumps(deferred) + '\n')
    return deferred


def previous_release(root):
    return read_pointer(root, 'previous')


def lock(handle):
    if fcntl:
        fcntl.flock(handle, fcntl.LOCK_EX)
        return
    handle.seek(0)
    while True:
        try:
            msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
            return
        except OSError:
            time.sleep(0.2)


def unlock(handle):
    if fcntl:
        return  # Closing the file releases a flock.
    handle.seek(0)
    msvcrt.locking(handle.fileno(), msvcrt.LK_UNLCK, 1)  # The CRT requires unlocking before close.


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('command', choices=('enroll', 'apply', 'check', 'run', 'later', 'status'))
    parser.add_argument('--approved-release', help='Exact release explicitly accepted by the local user')
    parser.add_argument('--release', help='Release the user chose to defer for 12 hours')
    args = parser.parse_args()
    if args.command in ('enroll', 'apply') and not args.approved_release:
        parser.error('Ask the local user to approve a release, then pass --approved-release')
    if args.command == 'later' and not args.release:
        parser.error('later requires --release')
    home = Path.home()
    root, _ = locations(home)
    if args.command == 'status':
        receipt = json.loads((root / 'status.json').read_text()) if (root / 'status.json').exists() else {}
        print(json.dumps({'enrolled': (root / 'enrollment.json').exists(), **receipt}))
        return
    root.mkdir(parents=True, exist_ok=True, mode=0o700)
    with (root / 'update.lock').open('a') as handle:
        lock(handle)
        try:
            try:
                if args.command == 'enroll':
                    result = enroll(home, args.approved_release)
                elif args.command == 'apply':
                    result = update(home, args.approved_release)
                elif args.command == 'later':
                    result = later(home, args.release)
                else:
                    result = check(home)  # Legacy timer's run command is now strictly check-only.
            except Exception as error:
                # Record the error class, not exception text which could include a URL credential.
                atomic_file(root / 'status.json', json.dumps({'installed': installed(root),
                    'checked_at': int(time.time()), 'error': type(error).__name__}) + '\n')
                print('Update failed: ' + str(error), file=sys.stderr)
                raise SystemExit(1) from None
            print(json.dumps(result))
        finally:
            unlock(handle)


if __name__ == '__main__':
    main()
