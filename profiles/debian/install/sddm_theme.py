"""Install and restore Hyprixe's SDDM theme on Debian."""

import argparse
import configparser
import fcntl
import json
import os
from pathlib import Path
import shlex
import shutil
import subprocess
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[3] / 'scripts'))
from source_layout import ROOT as REPO, configure_imports

configure_imports()
from hyprixe_i18n import _
import sddm_deployment
from sddm_deployment import BACKUPS, CONFIG, FILES, SYNC_FILES, SYNC_PALETTE, SYNC_USERS, THEME, THEME_DIR
from sddm_deployment import virtual_keyboard_sources

SESSION = '/usr/share/wayland-sessions/hyprland-uwsm.desktop'
QML_PACKAGES = ('qml6-module-qtquick', 'qml6-module-qtquick-window',
                'qml6-module-qtquick-controls', 'qml6-module-qtquick-templates',
                'qml6-module-qtquick-layouts', 'qml6-module-qtquick-effects',
                'qml6-module-qtqml-workerscript', 'libqt6svg6')


def qt_lrelease():
    system_tool = Path('/usr/lib/qt6/bin/lrelease')
    return str(system_tool) if system_tool.is_file() else shutil.which('lrelease6')


def source_payload(repo=REPO, lrelease=None):
    return sddm_deployment.source_payload(repo, lrelease or qt_lrelease())


def session_error(path):
    try:
        parser = configparser.ConfigParser(interpolation=None)
        parser.optionxform = str
        parser.read_string(path.read_text())
        entry = parser['Desktop Entry']
        if (entry.get('Name') != 'Hyprland (uwsm-managed)' or
                shlex.split(entry.get('Exec', '')) != ['uwsm', 'start', '-e', '-D', 'Hyprland', 'hyprland.desktop'] or
                entry.get('Hidden', 'false').lower() == 'true'):
            return 'Hyprland (uwsm-managed) desktop entry is hidden or has unexpected Name/Exec values'
    except (OSError, KeyError, ValueError, configparser.Error) as exc:
        return f'Hyprland (uwsm-managed) session entry is missing/invalid: {exc}'
    return None


def prerequisites():
    if not shutil.which('sddm') or not shutil.which('sddm-greeter-qt6'):
        raise ValueError(_('SDDM with its Qt 6 greeter must already be installed. This installer does not replace your display manager.'))
    if not qt_lrelease():
        raise ValueError(_('Install qt6-l10n-tools to build the Hyprixe SDDM translations.'))
    problem = session_error(Path(SESSION))
    if problem:
        raise ValueError(problem)
    missing = []
    for package in QML_PACKAGES:
        result = subprocess.run(['dpkg-query', '-W', '-f=${db:Status-Status}', package], capture_output=True, text=True)
        if result.returncode or result.stdout.strip() != 'installed':
            missing.append(package)
    if missing:
        raise ValueError(_('Missing SDDM Qt 6 dependencies: ') + ', '.join(missing))


class SystemTheme(sddm_deployment.SystemTheme):
    def theme_sources(self):
        return source_payload(self.repo)

    def session_problem(self):
        return session_error(self.path(SESSION))

    def session_directory_error(self):
        return _('SDDM [Wayland] SessionDir excludes the Debian UWSM session directory. Keep /usr/share/wayland-sessions available.')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('action', choices=('install', 'restore', 'check', 'prerequisites'))
    parser.add_argument('--backup')
    parser.add_argument('--list', action='store_true')
    parser.add_argument('--dry-run', action='store_true')
    args = parser.parse_args()
    if args.action == 'prerequisites':
        prerequisites()
        return
    theme = SystemTheme(actor_uid=int(os.environ.get('SUDO_UID', os.getuid())))
    if args.action == 'check':
        failures = theme.check_installed()
        for failure in failures:
            print(_('FAIL:'), failure)
        if failures:
            raise ValueError(_('SDDM installation validation failed'))
        print(_('PASS: installed SDDM theme, exact wallpaper, disabled InputMethod and UWSM session entry'))
        return
    if args.action == 'install' and args.dry_run:
        theme.install(dry=True)
        return
    if os.geteuid() != 0:
        raise ValueError(_('Only SDDM system installation/restoration requires sudo'))
    state = theme.path('/var/lib/hyprixe/sddm')
    theme.guard_state(state / 'deployment.lock')
    theme.mkdir_state(state)
    state.chmod(0o700)
    with (state / 'deployment.lock').open('a') as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        if args.action == 'install':
            prerequisites()
            theme.ensure_receiver_account()
            print(json.dumps({'backup': theme.install()}))
        else:
            available = theme.list_backups()
            if args.list:
                for identifier, restored in available:
                    print(identifier, 'restored' if restored else 'available')
                return
            identifier = args.backup or next((name for name, restored in available if not restored), None)
            if not identifier:
                raise ValueError(_('No unrestored SDDM backup found'))
            theme.restore(identifier, dry=args.dry_run)


if __name__ == '__main__':
    try:
        main()
    except (ValueError, OSError, KeyError, configparser.Error) as exc:
        print(_('ERROR:'), exc, file=sys.stderr)
        sys.exit(1)
