"""File-level deployment with durable backups, conflict detection and rollback.

All modifications stay below HOME. Directories/symlinks owned by another setup
are refused rather than followed. The manifest records every file, including
merged MIME/KDE/Qt settings, so restore never recursively deletes config dirs.
"""

from pathlib import Path as _Path
import sys as _sys
_sys.path.insert(0, str(_Path(__file__).resolve().parents[3] / "scripts"))
from source_layout import ROOT as REPOSITORY_ROOT, source_path, configure_imports
configure_imports()
from hyprixe_i18n import _
import argparse
import configparser
from datetime import datetime, timezone
import fcntl
from functools import partial
import json
import os
from pathlib import Path
import subprocess
import sys
import deployment
from deployment import atomic, digest, guard, locations, merge_ini, read_manifest
import dolphin_config
import interactive_shell
import shell_assets

REPO = REPOSITORY_ROOT


def waybar_payload(home, roots):
    cache = roots.get('cache', home / '.cache') / 'hyprixe/theme/current'
    result = {}
    # Explicit source list: missing active assets fail before any write;
    # caches and unrelated files can never enter the deployment.
    for name in ('configs/Frosted-Glass', 'style.css', 'style/Frosted-Glass.css', 'scripts/temperature.py'):
        source = source_path(REPO, '.config/hypr/waybar') / name
        data = source.read_bytes()
        if name.endswith('.css'):
            if (cache / 'waybar.css').is_file():
                data = data.replace(b'@HYPRIXE_THEME@', str(cache).encode())
            else:
                # Scoped repair on v1.1 keeps its own fixed colour fragment;
                # the full installation connects it to the dynamic engine.
                data = data.replace(b'@HYPRIXE_THEME@/waybar.css', b'../colors.css')
                sys.path.insert(0, str(REPO / 'common/theme'))
                from engine import render, defaults
                colours = render(REPO / 'common/theme', defaults(REPO / 'common/theme'))['waybar.css']
                result[roots['config'] / 'hypr/waybar/colors.css'] = (colours.encode(), 0o644)
        result[roots['config'] / 'hypr/waybar' / name] = (data, 0o644)
    for name in ('HyprixeDebian.ttf', 'LICENSE.txt', 'README.md'):
        source = source_path(REPO, '.local/share/fonts/hyprixe') / name
        result[roots['data'] / 'fonts/hyprixe' / name] = (source.read_bytes(), 0o644)
    for name in ('hyprixe-brightness-popup', 'hyprixe-network', 'hyprixe-bluetooth', 'hyprixe-audio', 'hyprixe-i18n'):
        helper = '.local/bin/' + name
        result[home / helper] = (source_path(REPO, helper).read_bytes(), 0o755)
    for folder in ('network', 'bluetooth', 'audio', 'panels'):
        resource = Path('hyprixe') / folder
        directory = source_path(REPO, '.local/share/' + resource.as_posix())
        for source in sorted(directory.glob('*.py')):
            result[roots['data'] / resource / source.name] = (source.read_bytes(), 0o644)
    result.update(deployment.locale_payload(roots['data'], REPO))
    relative, unit = deployment.waybar_service(home, roots['config'] / 'hypr', repo=REPO)
    result[roots['config'] / relative] = unit
    return result


def payload(roots, profile, runtime=None, dolphin_only=False, waybar_only=False, *, home):
    if waybar_only:
        return waybar_payload(home, roots)
    return deployment.payload(roots, profile, runtime, dolphin_only, home=home, repo=REPO, platform='debian')


def install(home, roots, profile, dry=False, runtime=None, dolphin_only=False,
            custom_files=None, view_xattr_after=None, scope=None, waybar_only=False):
    render = partial(payload, roots, profile, runtime, dolphin_only, waybar_only, home=home)
    scope = scope or ('waybar' if waybar_only else None)
    return deployment.install(home, roots, profile, dry, dolphin_only, custom_files,
                              view_xattr_after, scope, render_payload=render)


def restore(backup, home, dry=False, rollback=False, save_dolphin_changes=False):
    return deployment.restore(backup, home, dry, rollback, save_dolphin_changes,
                              shell_adapter=interactive_shell, system_theme=system_theme)


def system_theme(action, *arguments):
    command = [sys.executable, str(source_path(REPO, 'scripts/sddm_theme.py')), action, *arguments]
    # Preview/check never needs elevated privileges. Only system writes and
    # access to private root backups use sudo.
    if not (action in ('check', 'prerequisites') or
            (action == 'install' and '--dry-run' in arguments)) and os.geteuid() != 0:
        command.insert(0, 'sudo')
    result = subprocess.run(command, text=True, stdout=subprocess.PIPE, check=True)
    return result.stdout


def install_with_sddm(home, roots, profile, dry=False, runtime=None):
    if dry:
        install(home, roots, profile, dry=True, runtime=runtime)
        print(system_theme('install', '--dry-run'), end='')
        return
    system_theme('prerequisites')
    backup = install(home, roots, profile, runtime=runtime)
    system_backup = None
    try:
        system_backup = json.loads(system_theme('install'))['backup']
        if not system_backup:
            return backup
        if backup is None:
            # A system-only update still gets an ordinary user restore entry.
            identifier = datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%S.%fZ') + '-' + profile
            backup = roots['state'] / 'hyprixe/backups' / identifier
            backup.mkdir(parents=True, mode=0o700)
            manifest = {'format': 1, 'id': identifier, 'home': str(home),
                        'profile': profile, 'files': [], 'directories': []}
        else:
            manifest = read_manifest(backup)
        manifest['sddm_backup'] = system_backup
        atomic(backup / 'manifest.json', (json.dumps(manifest, indent=2) + '\n').encode())
        (backup / 'complete').touch()
        print(_('SDDM system backup linked to user transaction:'), backup)
        return backup
    except BaseException:
        if system_backup:
            system_theme('restore', '--backup', system_backup)
        if backup and (backup / 'manifest.json').is_file():
            restore(backup, home, rollback=True)
        raise


def install_with_shell(home, roots, profile, runtime=None, sddm=True):
    account = interactive_shell.plan(home)
    print(_('Planned interactive shell for {account_username}: {account_before} -> {account_after}. Bash scripts remain Bash.').format(account_username=account["username"], account_before=account["before"], account_after=account["after"]))
    # All desktop/system installation and startup validation precede chsh.
    backup = (install_with_sddm if sddm else install)(home, roots, profile, runtime=runtime)
    try:
        theme_env = dict(os.environ, HOME=str(home), XDG_CACHE_HOME=str(roots.get('cache', home / '.cache')),
                         **{'XDG_' + key.upper() + '_HOME': str(roots[key]) for key in ('config', 'data', 'state')})
        subprocess.run([sys.executable, str(roots['data'] / 'hyprixe/theme/engine.py'), 'init'], check=True, env=theme_env)
        shell_assets.validate(roots['data'] / 'hyprixe/powerlevel10k')
        shell_assets.check_daemon(roots['data'] / 'hyprixe/powerlevel10k')
        subprocess.run(['fc-cache', '-f', str(roots['data'] / 'fonts/hyprixe-symbols')], check=True)
        interactive_shell.font_ready()
        interactive_shell.startup(home, roots)
        if account['before'] != account['after']:
            if backup is None:
                identifier = datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%S.%fZ') + '-' + profile + '-shell'
                backup = roots['state'] / 'hyprixe/backups' / identifier
                backup.mkdir(parents=True, mode=0o700)
                manifest = {'format': 1, 'id': identifier, 'home': str(home), 'profile': profile,
                            'scope': 'full', 'files': [], 'directories': []}
            else:
                manifest = read_manifest(backup)
            manifest['login_shell'] = account
            atomic(backup / 'manifest.json', (json.dumps(manifest, indent=2) + '\n').encode())
            interactive_shell.change(account, home)
            (backup / 'complete').touch()
        print(_('Zsh + Powerlevel10k validated. Reconnect your desktop session to refresh SHELL before opening Kitty.'))
        return backup
    except BaseException:
        if backup:
            restore(backup, home, rollback=True)
        raise


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest='action', required=True)
    ins = sub.add_parser('install')
    ins.add_argument('--profile', choices=['native', 'vmware'], default='native')
    ins.add_argument('--dry-run', action='store_true')
    ins.add_argument('--runtime', help=_('Internal: directory containing staged runtime binaries'))
    ins.add_argument('--sddm', action='store_true', help=_('Also deploy the system SDDM theme through sudo'))
    ins.add_argument('--interactive-shell', action='store_true', help=_('Internal: validate staged Zsh setup and migrate the invoking login shell last'))
    ins.add_argument('--dolphin-only', action='store_true', help=_('Only deploy Dolphin-specific Kvantum paint, association and KDE color selection'))
    ins.add_argument('--waybar-only', action='store_true', help=_('Only deploy Waybar configuration, helper and Debian logo glyph'))
    interface = sub.add_parser('restore-dolphin-interface', help=_('Restore only interface changes introduced by 9259fa5 from an existing backup'))
    interface.add_argument('--backup')
    interface.add_argument('--dry-run', action='store_true')
    res = sub.add_parser('restore')
    res.add_argument('--backup', help=_('Backup ID (default: most recent unrestored transaction)'))
    res.add_argument('--list', action='store_true')
    res.add_argument('--dry-run', action='store_true')
    res.add_argument('--save-dolphin-changes', action='store_true', help=_('Preserve changed Dolphin files/view metadata before restoring their originals'))
    args = parser.parse_args()
    if args.action == 'install' and sum((args.dolphin_only, args.waybar_only, args.sddm)) > 1:
        raise ValueError(_('Component-only installation cannot deploy another component or SDDM'))
    if args.action == 'install' and args.interactive_shell and (args.dolphin_only or args.waybar_only):
        raise ValueError(_('Component-only installation must not change the login shell'))
    home, roots = locations()
    state = roots['state'] / 'hyprixe'
    guard(state / 'deployment.lock', home)
    if args.action == 'restore-dolphin-interface':
        import dolphin_interface
        if not args.dry_run:
            dolphin_config.ensure_closed()
        if args.dry_run:
            files, attribute = dolphin_interface.plan(REPO, roots, home, read_manifest, digest, guard, args.backup)
            install(home, roots, 'native', dry=True, custom_files=files, view_xattr_after=attribute, scope='dolphin-interface')
        else:
            state.mkdir(parents=True, exist_ok=True)
            with (state / 'deployment.lock').open('a') as lock:
                fcntl.flock(lock, fcntl.LOCK_EX)
                files, attribute = dolphin_interface.plan(REPO, roots, home, read_manifest, digest, guard, args.backup)
                install(home, roots, 'native', custom_files=files, view_xattr_after=attribute, scope='dolphin-interface')
        return
    if args.action == 'install' and args.dry_run:
        function = install_with_sddm if args.sddm else install
        options = {'dolphin_only': True} if args.dolphin_only else {'waybar_only': True} if args.waybar_only else {}
        function(home, roots, args.profile, dry=True, runtime=args.runtime, **options)
        return
    if args.action == 'install' and not args.waybar_only:
        dolphin_config.ensure_closed()
    state.mkdir(parents=True, exist_ok=True)
    with (state / 'deployment.lock').open('a') as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        if args.action == 'install':
            function = install_with_shell if args.interactive_shell else install_with_sddm if args.sddm else install
            options = ({'sddm': args.sddm} if args.interactive_shell else
                       {'dolphin_only': True} if args.dolphin_only else {'waybar_only': True} if args.waybar_only else {})
            function(home, roots, args.profile, runtime=args.runtime, **options)
        else:
            backups = sorted((state / 'backups').glob('*'), reverse=True)
            backups = [p for p in backups if (p / 'manifest.json').is_file()]
            for p in backups:
                guard(p / 'manifest.json', home)
            if args.list:
                for p in backups:
                    m = read_manifest(p)
                    print(p.name, 'restored' if m.get('restored') else 'available')
                return
            available = [p for p in backups if not read_manifest(p).get('restored')]
            if args.backup:
                if Path(args.backup).name != args.backup or args.backup in ('.', '..'):
                    raise ValueError(_('Use a backup ID from --list'))
                backup = state / 'backups' / args.backup
            elif available:
                backup = available[0]
            else:
                raise ValueError(_('No unrestored backup found'))
            if not args.dry_run and any(Path(e['target']).name in ('dolphinrc', 'dolphinstaterc') for e in read_manifest(backup)['files']):
                dolphin_config.ensure_closed()
            restore(backup, home, dry=args.dry_run, save_dolphin_changes=args.save_dolphin_changes)


if __name__ == '__main__':
    try:
        main()
    except (ValueError, OSError, KeyError, configparser.Error, subprocess.CalledProcessError) as exc:
        print(_('ERROR:'), exc, file=sys.stderr)
        sys.exit(1)
