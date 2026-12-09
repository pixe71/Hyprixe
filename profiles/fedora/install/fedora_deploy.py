"""Deploy and restore Hyprixe on Fedora using the existing file transactions."""

import argparse
from contextlib import contextmanager, nullcontext
import fcntl
import hashlib
import json
import os
from pathlib import Path
import platform
import re
import shutil
import stat
import subprocess
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[3] / 'scripts'))
from source_layout import ROOT, configure_imports, detect_profile

configure_imports()
import deployment
import dolphin_config
from hyprixe_i18n import _


SCOPE = 'fedora'


def require_fedora():
    if detect_profile() != SCOPE or platform.machine() != 'x86_64' or not shutil.which('dnf'):
        raise ValueError(_('Fedora 45 x86_64 with DNF is required.'))


def keyboard_settings():
    values = {}
    if shutil.which('localectl'):
        try:
            result = subprocess.run(['localectl', 'status'], capture_output=True, text=True,
                                    env=dict(os.environ, LC_ALL='C'), timeout=5)
        except subprocess.TimeoutExpired:
            result = None
        if result and result.returncode == 0:
            values = dict(re.findall(r'^\s*X11 (Layout|Model|Variant|Options):\s*([^\n]*\S)\s*$', result.stdout, re.M))
    settings = {}
    for key in ('Layout', 'Model', 'Variant', 'Options'):
        value = os.environ.get('XKB_DEFAULT_' + key.upper()) or values.get(key, '')
        if value and value != '(unset)' and re.fullmatch(r'[A-Za-z0-9_,:()+.-]+', value):
            settings[key.lower()] = value
    return settings


def platform_payload(home, roots, mode, runtime=None):
    files = deployment.payload(roots, mode, runtime, home=home, platform=SCOPE, scheme=dolphin_config.SCHEME_ID)
    hypr = roots['config'] / 'hypr'
    waybar = hypr / 'waybar/configs/Frosted-Glass'
    bar = json.loads(files[waybar][0])
    bar['custom/distro'].update(format='\uf30a', **{'tooltip-format': 'Fedora'})
    files[waybar] = (json.dumps(bar, ensure_ascii=False, indent=2).encode() + b'\n', 0o644)
    css = hypr / 'waybar/style/Frosted-Glass.css'
    files[css] = (files[css][0].replace(b'Hyprixe Debian', b'Symbols Nerd Font Mono'), 0o644)
    settings = hypr / 'UserConfigs/user_settings.lua'
    keyboard = keyboard_settings()
    template = files[settings][0].decode()
    template = re.sub(r'^    kb_(layout|model|variant|options|rules) = "[^"]*",\n',
                      lambda match: f'    kb_{match[1]} = {json.dumps(keyboard[match[1]])},\n'
                      if match[1] in keyboard else '', template, flags=re.M)
    files[settings] = (template.encode(), 0o644)
    return files


def transactions(home, roots):
    base = roots['state'] / 'hyprixe/backups'
    deployment.guard(base / '.check', home)
    entries = []
    for backup in sorted(base.glob('*'), reverse=True):
        manifest_path = backup / 'manifest.json'
        if backup.is_symlink() or manifest_path.is_symlink() or not manifest_path.is_file():
            continue
        document = deployment.read_manifest(backup)
        if document.get('scope') == SCOPE and document.get('home') == str(home):
            entries.append((backup, document))
    return entries


def planned_files(home, roots, mode, runtime, reinstall):
    # Refuse symlinked destination roots before reading the shared payload.
    for name in ('config', 'data', 'state'):
        deployment.guard(roots[name] / '.check', home)
    owned = {}
    for _backup, manifest in transactions(home, roots):
        if manifest.get('restored'):
            continue
        for item in manifest['files']:
            owned.setdefault(Path(item['target']), item['after'])

    config = roots['config']
    preserve = {home / '.zshrc', home / '.p10k.zsh', config / 'mimeapps.list',
                config / 'hyprland-mimeapps.list', config / 'kdeglobals',
                config / 'dolphinrc', config / 'qt6ct/qt6ct.conf'}
    changes, conflicts = {}, []
    for path, (content, mode_bits) in platform_payload(home, roots, mode, runtime).items():
        deployment.guard(path, home)
        current = deployment.digest(path)
        wanted = hashlib.sha256(content).hexdigest() if content is not None else None
        # A Fedora upgrade keeps the keyboard and other local overrides as
        # initialized by the user or by the first installation.
        local_settings = path.is_relative_to(config / 'hypr/UserConfigs')
        if path in owned:
            if (current == owned[path] and not local_settings) or (current is None and reinstall):
                if current is not None and content is not None and not reinstall:
                    mode_bits = stat.S_IMODE(path.stat().st_mode)
                changes[path] = (content, mode_bits)
        elif current is None:
            changes[path] = (content, mode_bits)
        elif current != wanted and path not in preserve and not local_settings:
            conflicts.append(str(path))
    if conflicts:
        raise ValueError(_('Existing unmanaged files need to be moved before installation:\n{paths}').format(
            paths='\n'.join(conflicts)))
    return changes


@contextmanager
def locked(home, roots):
    path = roots['state'] / 'hyprixe/deployment.lock'
    deployment.guard(path, home)
    path.parent.mkdir(parents=True, exist_ok=True)
    descriptor = os.open(path, os.O_CREAT | os.O_RDWR | os.O_NOFOLLOW, 0o600)
    with os.fdopen(descriptor, 'r+') as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        yield


def restore(home, roots, args):
    entries = transactions(home, roots)
    if args.list:
        for path, manifest in entries:
            print(path.name, _('restored') if manifest.get('restored') else _('available'))
        return
    active = [(path, manifest) for path, manifest in entries if not manifest.get('restored')]
    if args.backup:
        active = [(path, manifest) for path, manifest in active if path.name == args.backup]
    if not active:
        raise ValueError(_('No unrestored backup found'))
    for path, _manifest in active if args.all else active[:1]:
        deployment.restore(path, home, dry=args.dry_run)


def main():
    parser = argparse.ArgumentParser(description=_('Install or restore the Hyprixe Fedora profile.'))
    commands = parser.add_subparsers(dest='action', required=True)
    commands.add_parser('platform')
    install = commands.add_parser('install')
    install.add_argument('--mode', choices=('native', 'vmware'), default='native')
    install.add_argument('--dry-run', action='store_true')
    install.add_argument('--preflight', action='store_true')
    install.add_argument('--reinstall', action='store_true')
    install.add_argument('--runtime', type=Path)
    remove = commands.add_parser('restore')
    remove.add_argument('--dry-run', action='store_true')
    options = remove.add_mutually_exclusive_group()
    options.add_argument('--backup')
    options.add_argument('--list', action='store_true')
    options.add_argument('--all', action='store_true')
    args = parser.parse_args()
    require_fedora()
    if args.action == 'platform':
        return
    preview = args.dry_run or getattr(args, 'preflight', False) or getattr(args, 'list', False)
    if not preview and os.geteuid() == 0:
        raise ValueError(_('Run the Fedora installer as your desktop user. DNF and the optional SDDM theme use sudo separately.'))
    home, roots = deployment.locations()
    with nullcontext() if preview else locked(home, roots):
        if args.action == 'restore':
            restore(home, roots, args)
            return
        if not preview:
            dolphin_config.ensure_closed()
        files = planned_files(home, roots, args.mode, args.runtime, args.reinstall)
        if not args.preflight:
            deployment.install(home, roots, args.mode, args.dry_run, custom_files=files, scope=SCOPE)


if __name__ == '__main__':
    try:
        main()
    except (OSError, ValueError, KeyError) as error:
        print(_('ERROR:'), error, file=sys.stderr)
        sys.exit(1)
