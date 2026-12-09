"""Fedora's optional Qt 6 greeter integration and file restoration."""

import argparse
import fcntl
import os
from pathlib import Path
import shutil
import subprocess
import sys

from fedora_deploy import require_fedora
from fedora_verify import selinux_enforcing, uwsm_session
from hyprixe_i18n import _
from sddm_deployment import CONFIG, SystemTheme, source_payload


class FedoraTheme(SystemTheme):
    def theme_sources(self):
        lrelease = self.path('/usr/lib64/qt6/bin/lrelease')
        return source_payload(self.repo, str(lrelease) if lrelease.is_file() else None)

    def session_problem(self):
        if not uwsm_session(self.path('/usr/share/wayland-sessions')):
            return _('No visible UWSM-managed Hyprland session entry was found.')
        return None

    def payload(self):
        content = super().payload()
        if any(path.parent == self.path('/etc/sddm.conf.d') and path != self.path(CONFIG) or
               path == self.path('/etc/sddm.conf') for path in content):
            raise ValueError(_('Existing SDDM settings override the Hyprixe theme. Review the administrator configuration first.'))
        return content

    def relabel(self, paths):
        if self.root == Path('/') and paths:
            subprocess.run(['restorecon', *map(str, paths)], check=True)


def main():
    parser = argparse.ArgumentParser(description=_('Install or restore the Hyprixe Fedora SDDM theme.'))
    parser.add_argument('action', choices=('install', 'restore', 'check'))
    parser.add_argument('--list', action='store_true')
    parser.add_argument('--dry-run', action='store_true')
    parser.add_argument('--backup')
    args = parser.parse_args()
    require_fedora()
    theme = FedoraTheme(actor_uid=int(os.environ.get('SUDO_UID', '0')))
    if args.action == 'check':
        errors = theme.check_installed() + theme.dynamic_errors()
        for error in errors:
            print(error, file=sys.stderr)
        return bool(errors)
    if os.geteuid() != 0:
        raise ValueError(_('SDDM theme changes require sudo.'))
    if not selinux_enforcing():
        raise ValueError(_('SELinux must be enforcing on the Fedora target.'))
    if args.action == 'install':
        if not shutil.which('sddm-greeter-qt6') or not Path('/usr/lib64/qt6/bin/lrelease').is_file():
            raise ValueError(_('Missing Fedora SDDM Qt 6 greeter or translation tools.'))
        if problem := theme.session_problem():
            raise ValueError(problem)
    state = theme.path('/var/lib/hyprixe/sddm')
    if args.dry_run or args.list:
        if args.action == 'install':
            theme.install(dry=True)
            return
        if args.list:
            for name, restored in theme.list_backups():
                print(name, _('restored') if restored else _('available'))
            return
        restore(theme, args)
        return
    theme.mkdir_state(state)
    lock = state / 'deployment.lock'
    theme.guard_state(lock)
    with os.fdopen(os.open(lock, os.O_CREAT | os.O_RDWR | os.O_NOFOLLOW, 0o600), 'r+') as handle:
        fcntl.flock(handle, fcntl.LOCK_EX)
        if args.action == 'install':
            theme.ensure_receiver_account()
            theme.socket_command('reset-failed', 'hyprixe-sddm-sync.service',
                                 'hyprixe-sddm-sync.socket', check=False)
            theme.install()
        else:
            restore(theme, args)


def restore(theme, args):
    backup = args.backup or next((name for name, restored in theme.list_backups() if not restored), None)
    if not backup:
        raise ValueError(_('No unrestored backup found'))
    theme.restore(backup, args.dry_run)


if __name__ == '__main__':
    try:
        sys.exit(main())
    except (OSError, ValueError, subprocess.SubprocessError) as error:
        print(_('ERROR:'), error, file=sys.stderr)
        sys.exit(1)
