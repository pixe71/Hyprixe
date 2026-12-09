"""Verify Fedora's installed audio, desktop and compositor capabilities."""

import argparse
import configparser
import gettext
import os
from pathlib import Path
import shlex
import shutil
import subprocess
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[3] / 'scripts'))
from source_layout import ROOT, configure_imports

configure_imports()
from fedora_deploy import require_fedora
from hyprixe_i18n import _
from hyprland_version import assess
from keybind_checks import check_native_config
from rofi_compat import has_wayland_support
from rofi_launcher import has_display_countdown, has_launcher_actions, has_launcher_cover
from wallust import compatible as wallust_compatible
from waybar_compat import has_click_drawer, has_lua_workspace_ipc, has_safe_backlight, has_wlr_taskbar
from wlogout_checks import runtime_errors as wlogout_runtime_errors


COMMANDS = ('Hyprland', 'hyprctl', 'hyprland-dialog', 'uwsm', 'hypridle', 'hyprlock', 'waybar', 'rofi',
            'awww', 'awww-daemon', 'kitty', 'zsh', 'swaync', 'dolphin',
            'qalc', 'nmcli', 'wpctl', 'wl-copy', 'wl-paste', 'cliphist', 'grim', 'slurp',
            'playerctl', 'brightnessctl', 'jq', 'flock', 'notify-send', 'xdg-user-dir',
            'dbus-update-activation-environment', 'fc-cache')


def uwsm_session(directory=Path('/usr/share/wayland-sessions')):
    for path in sorted(directory.glob('*.desktop')):
        parser = configparser.ConfigParser(interpolation=None)
        try:
            parser.read_string(path.read_text(encoding='utf-8'))
            entry = parser['Desktop Entry']
            command = shlex.split(entry.get('Exec', ''))
        except (OSError, ValueError, configparser.Error, KeyError):
            continue
        if (len(command) > 2 and Path(command[0]).name == 'uwsm' and command[1] == 'start'
                and any(Path(arg).name.lower() in ('hyprland', 'hyprland.desktop') for arg in command[2:])
                and entry.get('Hidden', '').casefold() not in ('true', 'yes', 'on', '1')):
            return path
    return None


def selinux_enforcing():
    tool = shutil.which('getenforce')
    return bool(tool and subprocess.run([tool], check=False, capture_output=True, text=True,
                                       timeout=5).stdout.strip() == 'Enforcing')


def runtime_errors():
    errors = [_('Missing required dependency: {command}').format(command=command)
              for command in COMMANDS if not shutil.which(command)]
    errors.extend(wlogout_runtime_errors('fedora'))
    if not selinux_enforcing():
        errors.append(_('SELinux must be enforcing on the Fedora target.'))
    if not uwsm_session():
        errors.append(_('No visible UWSM-managed Hyprland session entry was found.'))
    if shutil.which('Hyprland'):
        process = subprocess.run(['Hyprland', '--version'], capture_output=True, text=True, timeout=15)
        version = assess(process.stdout + process.stderr, process.returncode)
        if not version.allowed:
            errors.append(_('Hyprland 0.55.2 or newer with the Lua API is required.'))
        else:
            check_native_config(lambda ok, _detail: errors.extend(
                [] if ok else [_('Hyprland rejected the shared Lua configuration.')]), ROOT)
    if not wallust_compatible():
        errors.append(_('Wallust 3.5.1 is required. Install a compatible build or use --build-runtime.'))
    if not all(probe() for probe in (has_lua_workspace_ipc, has_wlr_taskbar, has_click_drawer, has_safe_backlight)):
        errors.append(_('Waybar lacks required Hyprixe capabilities. Use --build-runtime.'))
    rofi = shutil.which('rofi')
    if not rofi or not all(probe(rofi) for probe in (has_wayland_support, has_launcher_actions,
                                                    has_launcher_cover, has_display_countdown)):
        errors.append(_('Rofi lacks required Hyprixe capabilities. Use --build-runtime.'))
    try:
        import gi
        from PIL import Image

        for namespace, version in (('Gtk', '3.0'), ('GtkLayerShell', '0.1'), ('NM', '1.0')):
            gi.require_version(namespace, version)
        from gi.repository import Gtk, GtkLayerShell, NM
        import pulsectl
    except (ImportError, OSError, ValueError):
        errors.append(_('Fedora Python or GTK runtime dependencies are missing.'))
    plugin = Path('/usr/lib64/qt6/plugins/styles/libkvantum.so')
    if not plugin.is_file():
        errors.append(_('Missing required dependency: {command}').format(command='kvantum'))
    agent = Path('/usr/libexec/kf6/polkit-kde-authentication-agent-1')
    if not os.access(agent, os.X_OK):
        errors.append(_('Missing required dependency: {command}').format(command='polkit-kde'))
    return errors


def installed_errors():
    home = Path.home()
    config = Path(os.environ.get('XDG_CONFIG_HOME') or home / '.config')
    locale = Path(os.environ.get('XDG_DATA_HOME') or home / '.local/share') / 'hyprixe/locale'
    errors = []
    if not (config / 'hypr/hyprland.lua').is_file():
        errors.append(_('Required Hyprland configuration missing.'))
    if not os.access(home / '.local/bin/hyprixe-audio', os.X_OK):
        errors.append(_('Missing required dependency: {command}').format(command='hyprixe-audio'))
    for lang in ('fr', 'es', 'de'):
        try:
            gettext.translation('hyprixe', str(locale), languages=[lang])
        except (OSError, ValueError):
            errors.append(_('Missing deployed translation catalog: {language}').format(language=lang))
    return errors


def main():
    parser = argparse.ArgumentParser(description=_('Verify the Hyprixe Fedora profile.'))
    parser.add_argument('--runtime', action='store_true')
    parser.add_argument('--installed', action='store_true')
    args = parser.parse_args()
    require_fedora()
    errors = runtime_errors() if args.runtime else []
    if args.installed:
        errors.extend(installed_errors())
    for error in errors:
        print(_('ERROR:'), error, file=sys.stderr)
    return bool(errors)


if __name__ == '__main__':
    try:
        sys.exit(main())
    except (OSError, ValueError, subprocess.SubprocessError) as error:
        print(_('ERROR:'), error, file=sys.stderr)
        sys.exit(1)
