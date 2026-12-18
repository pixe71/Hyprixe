"""Architecture invariants and frozen pre-refactor Debian deployment contract."""
import base64
import contextlib
import hashlib
import io
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

if __package__:
    from .support import ROOT, source_path, configure_imports, shell_bytes
else:
    from support import ROOT, source_path, configure_imports, shell_bytes
from source_layout import detect_profile, mapped_files, profile_metadata, shipping_wallpapers, WALLPAPER_MANIFEST
from profile_checks import check_sources, duplication_errors, registry
from run_tests import python_profile_groups, select
from waybar_checks import validate_backlight
import deploy
import sddm_theme
from catalogs import compiled

FIXTURES = ROOT / 'tests/fixtures'
PROJECTION_CONFIGS = (
    'hypr/lua/display.lua', 'hypr/rofi/config-display.rasi',
    *(f'hypr/rofi/display-icons/{mode}.svg' for mode in ('pc', 'duplicate', 'extend', 'second')),
)
PROJECTION_COMMAND = '.local/bin/hyprixe-display'
NETWORK_COMMAND = '.local/bin/hyprixe-network'
NETWORK_RESOURCES = ('backend.py', 'model.py', 'ui.py', 'ip_config.py', 'ip_editor.py', 'ip_transaction.py')
BLUETOOTH_COMMAND = '.local/bin/hyprixe-bluetooth'
AUDIO_COMMAND = '.local/bin/hyprixe-audio'
AUDIO_RESOURCES = ('audio_model.py', 'audio_backend.py', 'audio_streams.py', 'audio_ui.py')
POWER_COMMAND = '.local/bin/hyprixe-power'
POWER_RESOURCES = ('power_backend.py', 'power_model.py', 'power_ui.py')
CALENDAR_COMMAND = '.local/bin/hyprixe-calendar'
CALENDAR_RESOURCES = ('calendar_dates.py', 'calendar_grid.py', 'calendar_ui.py')
PANEL_RESOURCES = ('bluetooth/bt_agent.py', 'bluetooth/bt_backend.py', 'bluetooth/bt_model.py',
                   'bluetooth/bt_ui.py', 'panels/hyprixe_gtk.py', 'panels/hyprixe_panel.py')
LOCALE_COMMAND = '.local/bin/hyprixe-i18n'
LOCALE_MODULES = ('hyprixe_i18n.py', 'surfaces.py')
LOCALE_SCRIPT = 'hypr/scripts/i18n.sh'
WAYBAR_SERVICE = 'systemd/user/waybar.service.d/hyprixe.conf'


class ShippingWallpaperSourceTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory(prefix='hyprixe shipping images ')
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.images = self.root / 'common/wallpapers'
        self.images.mkdir(parents=True)
        shutil.copyfile(ROOT / 'common/wallpapers/min_forest.jpg', self.images / 'min_forest.jpg')
        self.write_manifest()

    def write_manifest(self, names=('min_forest.jpg',)):
        path = self.root / WALLPAPER_MANIFEST
        path.parent.mkdir(parents=True, exist_ok=True)
        data = {'format': 1, 'files': [{'file': name, 'sha256': hashlib.sha256(
            (self.images / name).read_bytes()).hexdigest()} for name in names]}
        path.write_text(json.dumps(data))
        return path

    def extra_image(self, name='declared.png'):
        # A deterministic one-pixel PNG; no large binary fixture is added.
        path = self.images / name
        path.write_bytes(base64.b64decode(
            'iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO+a1eUAAAAASUVORK5CYII='))
        return path

    def test_declared_product_image_maps_to_data_and_manifest_is_not_deployed(self):
        image = self.extra_image()
        self.write_manifest(('min_forest.jpg', image.name))
        entries = list(mapped_files(self.root))
        self.assertIn((image, 'data', Path('hyprixe/wallpapers/declared.png')), entries)
        self.assertEqual({source.name for source, _, _ in entries}, {'min_forest.jpg', 'declared.png'})

    def test_test_only_image_is_outside_every_production_mapping(self):
        image = self.root / 'tests/fixtures/wallpapers/test-only.png'
        image.parent.mkdir(parents=True)
        shutil.copyfile(self.images / 'min_forest.jpg', image)
        self.assertNotIn(image, {source for source, _, _ in mapped_files(self.root)})
        self.assertEqual([p.name for p in shipping_wallpapers(self.root)], ['min_forest.jpg'])

    def test_accidental_file_in_wallpaper_source_is_rejected_not_silently_shipped(self):
        for relative in ('accidental.png', 'nested/test-only.png', '.hidden-test.jpg'):
            with self.subTest(file=relative):
                path = self.images / relative
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_bytes(b'not declared')
                with self.assertRaisesRegex(ValueError, 'Undeclared wallpaper'):
                    list(mapped_files(self.root))
                path.unlink()

    def test_missing_manifest_has_no_recursive_copy_fallback(self):
        (self.root / WALLPAPER_MANIFEST).unlink()
        with self.assertRaises(FileNotFoundError):
            list(mapped_files(self.root))

    def test_declared_image_checksum_is_enforced(self):
        (self.images / 'min_forest.jpg').write_bytes(b'changed image')
        with self.assertRaisesRegex(ValueError, 'checksum mismatch'):
            shipping_wallpapers(self.root)

    def test_missing_declared_image_is_rejected(self):
        (self.images / 'min_forest.jpg').unlink()
        with self.assertRaisesRegex(ValueError, 'Missing/unsafe'):
            shipping_wallpapers(self.root)

    def test_duplicate_manifest_entries_are_rejected(self):
        self.write_manifest(('min_forest.jpg', 'min_forest.jpg'))
        with self.assertRaisesRegex(ValueError, 'Duplicate'):
            shipping_wallpapers(self.root)

    def test_manifest_cannot_escape_the_canonical_image_directory(self):
        for name in ('../outside.png', '/tmp/outside.png', 'sub/image.png', 'sub\\image.png', 'bad\nimage.png'):
            with self.subTest(name=name):
                path = self.root / WALLPAPER_MANIFEST
                path.write_text(json.dumps({'format': 1, 'files': [{'file': name, 'sha256': '0'*64}]}))
                with self.assertRaisesRegex(ValueError, 'Invalid shipping wallpaper name'):
                    shipping_wallpapers(self.root)

    def test_symlinked_declared_image_is_rejected(self):
        target = self.root / 'outside.jpg'
        shutil.copyfile(self.images / 'min_forest.jpg', target)
        (self.images / 'min_forest.jpg').unlink()
        (self.images / 'min_forest.jpg').symlink_to(target)
        with self.assertRaisesRegex(ValueError, 'Missing/unsafe'):
            shipping_wallpapers(self.root)

    def test_manifest_keeps_the_required_default_image(self):
        image = self.extra_image()
        self.write_manifest((image.name,))
        with self.assertRaisesRegex(ValueError, 'must include the default'):
            shipping_wallpapers(self.root)

    def test_invalid_manifest_schema_is_rejected(self):
        path = self.root / WALLPAPER_MANIFEST
        for data in ([], {'format': True, 'files': []}, {'format': 2, 'files': []},
                     {'format': 1, 'files': []}, {'format': 1, 'files': ['min_forest.jpg']},
                     {'format': 1, 'files': [{'file': 'min_forest.jpg', 'sha256': 'invalid'}]}):
            with self.subTest(data=data):
                path.write_text(json.dumps(data))
                with self.assertRaises(ValueError):
                    shipping_wallpapers(self.root)


class CoreProfileTests(unittest.TestCase):
    def test_supported_debian_and_nixos_with_no_duplicated_sources(self):
        results = []
        profiles = check_sources(lambda ok, message: results.append((ok, message)), ROOT)
        self.assertTrue(all(ok for ok, _ in results), results)
        self.assertEqual(profiles['debian']['status'], 'supported')
        nixos = profiles['nixos']
        self.assertEqual(nixos['status'], 'supported')
        self.assertEqual(nixos['release'], '26.05')
        self.assertEqual(nixos['architecture'], 'x86_64-linux')
        self.assertEqual(nixos['home_manager_release'], 'release-26.05')
        self.assertNotIn('backend', nixos)
        for old in ('.config', '.local', 'wallpapers', 'sddm', '.zshrc', '.p10k.zsh', 'profiles/vmware'):
            self.assertFalse((ROOT / old).exists(), old)
        # Git does not track empty directories left by a local move.
        self.assertFalse(any(p.is_file() for p in (ROOT / 'profiles/native').rglob('*')))

    def test_accidental_copies_are_detected_even_under_another_name(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            original = root / 'common/config/hypr/rofi/config.rasi'
            original.parent.mkdir(parents=True)
            original.write_text('canonical rofi fixture')
            for name in ('debian', 'nixos'):
                duplicate = root / 'profiles' / name / 'rofi/copied.json'
                duplicate.parent.mkdir(parents=True)
                shutil.copyfile(original, duplicate)
            self.assertEqual(len(duplication_errors(root)), 2)

    def test_unknown_metadata_and_undeclared_overrides_fail(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            shutil.copytree(ROOT / 'profiles', root / 'profiles')
            shutil.copyfile(ROOT / 'flake.nix', root / 'flake.nix')
            shutil.copyfile(ROOT / 'flake.lock', root / 'flake.lock')
            (root / 'tests').mkdir()
            for module in profile_metadata('debian')['tests']:
                (root / 'tests' / (module + '.py')).write_text('# metadata fixture\n')
            path = root / 'profiles/nixos/profile.json'
            data = json.loads(path.read_text())
            path.write_text(json.dumps({**data, 'status': 'unknown'}))
            with self.assertRaisesRegex(ValueError, 'Invalid platform metadata'):
                registry(root)
            path.write_text(json.dumps(data))
            checks = root / data['flake']['checks']
            contents = checks.read_bytes()
            checks.unlink()
            with self.assertRaisesRegex(ValueError, 'Supported Flake profile needs a locked entrypoint'):
                registry(root)
            checks.write_bytes(contents)
            # Debian's backend exists in this fixture. A divergent shadow still
            # requires a declared override, even though its hash differs.
            path = root / 'common/config/hypr/scripts/Polkit.sh'
            path.parent.mkdir(parents=True)
            path.write_text('different core content')
            results = []
            check_sources(lambda ok, message: results.append((ok, message)), root)
            self.assertFalse(results[0][0], results)
            self.assertIn('Undeclared common override', results[0][1])
            module = profile_metadata('debian')['tests'][0]
            (root / 'tests' / (module + '.py')).unlink()
            with self.assertRaisesRegex(ValueError, 'test module missing'):
                registry(root)

    def test_detection_does_not_confuse_hardware_and_platform_profiles(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / 'os-release'
            for text, expected in (('ID=debian\nVERSION_ID="13"\n', 'debian'),
                                   ('ID=nixos\n', 'nixos'), ('ID=debian\nVERSION_ID="12"\n', None)):
                path.write_text(text)
                self.assertEqual(detect_profile(path), expected)
        with self.assertRaises(ValueError):
            profile_metadata('native')

    def test_python_test_groups_are_disjoint_and_flake_checks_are_separate(self):
        import unittest as loader
        from run_tests import flatten
        tests = list(flatten(loader.defaultTestLoader.discover(str(ROOT / 'tests'))))
        profiles = registry(ROOT)
        common = {t.id() for t in select(tests, profiles, 'common')}
        debian = {t.id() for t in select(tests, profiles, 'debian')}
        self.assertFalse(common & debian)
        self.assertEqual(common | debian, {t.id() for t in tests})
        self.assertFalse(list(select(tests, profiles, 'nixos')))
        self.assertEqual(python_profile_groups(profiles), ['debian'])
        self.assertEqual(python_profile_groups(profiles, 'debian'), ['debian'])
        self.assertEqual(python_profile_groups(profiles, 'nixos'), [])
        # A failure in any required group is propagated by the runner/verifier.
        self.assertIn('test_deploy.DeploymentTests.test_native_install_and_noop_repeat', debian)


class DebianEquivalenceTests(unittest.TestCase):
    PLATFORM = 'debian'

    def roots(self, home, custom=False):
        return {key: home / value for key, value in zip(('config', 'data', 'state'),
                ('settings with spaces', 'data with spaces', 'state with spaces') if custom else
                ('.config', '.local/share', '.local/state'))}

    def assert_payload_contract(self, actual, expected, *, custom, scope):
        # Frozen history stays immutable. Only these reviewed v1.2 bridge
        # contents may differ; historical destinations and modes must survive.
        changed = ('hypr/UserConfigs/user_decorations.lua', 'hypr/hyprlock.conf',
                   'hypr/rofi/themes/Frosted-Glass-Common.rasi',
                   'hypr/rofi/themes/Frosted-Glass-Launcher.rasi',
                   'hypr/rofi/themes/Frosted-Glass.rasi', 'hypr/rofi/wallust/colors-rofi.rasi',
                   'hypr/scripts/Wallpaper.sh', 'hypr/waybar/style/Frosted-Glass.css',
                   'kitty/kitty.conf', 'wlogout/style.css',
                   'systemd/user/hyprixe-wallpaper.service', WAYBAR_SERVICE,
                   'hypr/scripts/RofiLauncher.sh', 'hypr/scripts/WindowSwitcher.sh',
                   'hypr/scripts/WaybarStartup.sh', 'hypr/scripts/SessionStartup.sh',
                   'hypr/scripts/ClipManager.sh', 'hypr/scripts/ClipboardWatcher.sh',
                   'hypr/scripts/LockScreen.sh', 'hypr/scripts/ScreenShot.sh',
                   'hypr/scripts/Polkit.sh', 'hypr/UserScripts/RofiCalc.sh',
                   'hypr/rofi/config-windows.rasi', 'hypr/rofi/config-clipboard.rasi',
                   'hypr/waybar/scripts/temperature.py')
        config_prefix = 'settings with spaces/' if custom else '.config/'
        allowed = {'.local/bin/hyprixe-session', *(config_prefix + name for name in changed)}
        self.assertFalse(set(expected) - set(actual), 'Missing historical destination')
        for name, record in expected.items():
            self.assertEqual(actual[name]['mode'], record['mode'], name)
        self.assertEqual({k: v for k, v in actual.items() if k in expected and k not in allowed},
                         {k: v for k, v in expected.items() if k not in allowed})
        data_prefix = 'data with spaces/' if custom else '.local/share/'
        wallpapers = {data_prefix + 'hyprixe/wallpapers/' + path.name:
                      {'sha256': hashlib.sha256(path.read_bytes()).hexdigest(), 'mode': 0o644}
                      for path in shipping_wallpapers(ROOT)} if scope in ('full', 'runtime') else {}
        for name, record in wallpapers.items():
            self.assertIn(name, actual, 'Missing declared shipping wallpaper')
            self.assertEqual(actual[name], record, name)
        popup = {'.local/bin/hyprixe-brightness-popup'} if scope in ('full', 'runtime', 'waybar') else set()
        network = {NETWORK_COMMAND, *(data_prefix + 'hyprixe/network/' + name for name in NETWORK_RESOURCES)} \
            if scope in ('full', 'runtime', 'waybar') else set()
        bluetooth = {BLUETOOTH_COMMAND, *(data_prefix + 'hyprixe/' + name for name in PANEL_RESOURCES)} \
            if scope in ('full', 'runtime', 'waybar') else set()
        audio = {AUDIO_COMMAND, *(data_prefix + 'hyprixe/audio/' + name for name in AUDIO_RESOURCES)} \
            if scope in ('full', 'runtime', 'waybar') else set()
        power = {POWER_COMMAND, *(data_prefix + 'hyprixe/power/' + name for name in POWER_RESOURCES)} \
            if scope in ('full', 'runtime', 'waybar') else set()
        calendar = {CALENDAR_COMMAND, *(data_prefix + 'hyprixe/calendar/' + name for name in CALENDAR_RESOURCES)} \
            if scope in ('full', 'runtime', 'waybar') else set()
        projection = {PROJECTION_COMMAND, *(config_prefix + name for name in PROJECTION_CONFIGS)} \
            if scope in ('full', 'runtime') else set()
        localization = ({LOCALE_COMMAND, config_prefix + WAYBAR_SERVICE,
                         *(data_prefix + 'hyprixe/locale/' + name for name in LOCALE_MODULES),
                         *(data_prefix + 'hyprixe/locale/' + path.as_posix() for path, _data in compiled())}
                        if scope in ('full', 'runtime', 'waybar') else set())
        if scope in ('full', 'runtime'):
            localization.add(config_prefix + LOCALE_SCRIPT)
        for name in set(actual) - set(expected):
            self.assertTrue(name in localization or name in projection or name in popup or name in network or
                            name in bluetooth or name in audio or name in power or name in calendar or name in wallpapers or
                            name.startswith(data_prefix + 'hyprixe/theme/') or
                            name in ('.local/bin/hyprixe-theme', '.local/bin/hyprixe-login-theme-sync',
                                     config_prefix + 'swaync/style.css', config_prefix + 'hypr/waybar/colors.css'),
                            'Unexpected runtime destination: ' + name)

    def test_all_sixteen_frozen_payloads_have_identical_targets_hashes_and_modes(self):
        fixture = json.loads((FIXTURES / 'debian-v1-payload.json').read_text())
        self.assertEqual(len(fixture['cases']), 16)
        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp) / 'home with spaces'
            home.mkdir()
            stage = Path(tmp) / 'runtime'
            stage.mkdir()
            # The frozen payload hashes include these stub bytes. They are never executed.
            for name in ('rofi', 'waybar', 'awww', 'awww-daemon'):
                (stage / name).write_bytes(b'#!/bin/sh\nexit 0\n')
            for name, expected in fixture['cases'].items():
                xdg, hardware, scope = name.split('/')
                with self.subTest(case=name), patch.dict(os.environ, HOME=str(home)), patch.object(deploy.shutil, 'which', side_effect=lambda name: '/usr/bin/' + name):
                    roots = self.roots(home, xdg == 'custom')
                    payload = deploy.payload(roots, hardware, home=home,
                            runtime=stage if scope == 'runtime' else None,
                            waybar_only=scope == 'waybar', dolphin_only=scope == 'dolphin')
                    popup = '.local/bin/hyprixe-brightness-popup'
                    if scope in ('full', 'runtime', 'waybar'):
                        self.assertEqual(payload.get(home / popup), (source_path(ROOT, popup).read_bytes(), 0o755))
                    else:
                        self.assertNotIn(home / popup, payload)
                    network = [(home / NETWORK_COMMAND, NETWORK_COMMAND, 0o755)]
                    network += [(roots['data'] / 'hyprixe/network' / name, '.local/share/hyprixe/network/' + name, 0o644)
                                for name in NETWORK_RESOURCES]
                    network.append((home / BLUETOOTH_COMMAND, BLUETOOTH_COMMAND, 0o755))
                    network.extend((roots['data'] / 'hyprixe' / name, '.local/share/hyprixe/' + name, 0o644)
                                   for name in PANEL_RESOURCES)
                    network.append((home / AUDIO_COMMAND, AUDIO_COMMAND, 0o755))
                    network.extend((roots['data'] / 'hyprixe/audio' / name, '.local/share/hyprixe/audio/' + name, 0o644)
                                   for name in AUDIO_RESOURCES)
                    network.append((home / POWER_COMMAND, POWER_COMMAND, 0o755))
                    network.extend((roots['data'] / 'hyprixe/power' / name, '.local/share/hyprixe/power/' + name, 0o644)
                                   for name in POWER_RESOURCES)
                    network.append((home / CALENDAR_COMMAND, CALENDAR_COMMAND, 0o755))
                    network.extend((roots['data'] / 'hyprixe/calendar' / name,
                                    '.local/share/hyprixe/calendar/' + name, 0o644) for name in CALENDAR_RESOURCES)
                    for target, source, mode in network:
                        if scope in ('full', 'runtime', 'waybar'):
                            self.assertEqual(payload.get(target), (source_path(ROOT, source).read_bytes(), mode), target)
                        else:
                            self.assertNotIn(target, payload)
                    projection = [(home / PROJECTION_COMMAND, source_path(ROOT, PROJECTION_COMMAND), 0o755)]
                    projection += [(roots['config'] / name, source_path(ROOT, '.config/' + name), 0o644)
                                   for name in PROJECTION_CONFIGS]
                    for target, source, mode in projection:
                        if scope in ('full', 'runtime'):
                            self.assertEqual(payload.get(target), (source.read_bytes(), mode), target)
                        else:
                            self.assertNotIn(target, payload)
                    for relative, content in compiled():
                        target = roots['data'] / 'hyprixe/locale' / relative
                        if scope in ('full', 'runtime', 'waybar'):
                            self.assertEqual(payload.get(target), (content, 0o644))
                        else:
                            self.assertNotIn(target, payload)
                    actual = {}
                    for target, (data, mode) in payload.items():
                        if target == home / '.p10k.zsh':
                            # Compare the rest of the prompt against the frozen design.
                            native_icon = b'  unset POWERLEVEL9K_OS_ICON_CONTENT_EXPANSION\n'
                            self.assertEqual(data.count(native_icon), 1)
                            data = data.replace(native_icon, "  typeset -g POWERLEVEL9K_OS_ICON_CONTENT_EXPANSION=''\n".encode())
                        if target == roots['config'] / 'hypr/hyprland.lua':
                            module = b'"lua/display.lua", '
                            self.assertEqual(data.count(module), 1)
                            data = data.replace(module, b'')
                        if target == roots['config'] / 'hypr/lua/keybinds.lua':
                            end = b'-- hyprctl\'s JSON'
                            self.assertIn(b'local translations = {}\n', data)
                            data = re.sub(rb'local translations = \{\}\n.*?(?=' + re.escape(end) + b')', b'',
                                          data, count=1, flags=re.S)
                            data = re.sub(rb'description = hx\(("[^"]+")\)', rb'description = \1', data)
                            bindings = (b'bind("SUPER + P", d.exec_cmd("hyprixe-display"), { description = "Display projection" })\n'
                                        b'bind("SUPER + SHIFT + P", w.pseudo(), { description = "Toggle pseudotiling" })')
                            network_binding = b'bind("SUPER + N", d.exec_cmd("hyprixe-network"), { description = "Network menu" })\n'
                            self.assertEqual(data.count(network_binding), 1)
                            data = data.replace(network_binding, b'')
                            bluetooth_binding = b'bind("SUPER + B", d.exec_cmd("hyprixe-bluetooth"), { description = "Bluetooth menu" })\n'
                            self.assertEqual(data.count(bluetooth_binding), 1)
                            data = data.replace(bluetooth_binding, b'')
                            audio_binding = b'bind("SUPER + A", d.exec_cmd("hyprixe-audio"), { description = "Audio menu" })\n'
                            self.assertEqual(data.count(audio_binding), 1)
                            data = data.replace(audio_binding, b'')
                            power_binding = b'bind("SUPER + Y", d.exec_cmd("hyprixe-power"), { description = "Power menu" })\n'
                            self.assertEqual(data.count(power_binding), 1)
                            data = data.replace(power_binding, b'')
                            for action, old in (
                                (b'raise', b'wpctl set-volume -l 1 @DEFAULT_AUDIO_SINK@ 5%+'),
                                (b'lower', b'wpctl set-volume @DEFAULT_AUDIO_SINK@ 5%-'),
                                (b'mute', b'wpctl set-mute @DEFAULT_AUDIO_SINK@ toggle'),
                                (b'mic-mute', b'wpctl set-mute @DEFAULT_AUDIO_SOURCE@ toggle'),
                            ):
                                command = b'"hyprixe-audio --media-action ' + action + b'"'
                                self.assertEqual(data.count(command), 1)
                                data = data.replace(command, b'"' + old + b'"')
                            self.assertEqual(data.count(bindings), 1)
                            self.assertIn(b'HYPRIXE_KEYBINDS_REVISION = 5', data)
                            data = data.replace(bindings, b'bind("SUPER + P", w.pseudo())')
                            data = data.replace(b'HYPRIXE_KEYBINDS_REVISION = 5', b'HYPRIXE_KEYBINDS_REVISION = 2')
                        if target == roots['config'] / 'hypr/waybar/configs/Frosted-Glass':
                            # Check the new module separately and compare all remaining
                            # config to the immutable pre-refactor Waybar fingerprint.
                            bar = json.loads(data)
                            validate_backlight(bar)
                            self.assertEqual(bar['battery'].pop('on-click'), '"$HOME/.local/bin/hyprixe-power"')
                            date = bar['clock#date']
                            self.assertEqual(date['on-click'], '"$HOME/.local/bin/hyprixe-calendar"')
                            self.assertIs(date['tooltip'], False)
                            self.assertFalse({'calendar', 'actions', 'tooltip-format'} & date.keys())
                            bar['clock#date'] = {
                                'format': date['format'], 'tooltip-format': '{calendar}',
                                'max-length': date['max-length'], 'align': date['align'],
                                'calendar': {'mode': 'month', 'format': {'today': '<b><u>{}</u></b>'}},
                                'actions': {'on-click': 'mode'},
                            }
                            self.assertEqual(bar['network']['on-click'], '"$HOME/.local/bin/hyprixe-network"')
                            bar['network']['on-click'] = 'nm-connection-editor'
                            self.assertEqual(bar['bluetooth']['on-click'], '"$HOME/.local/bin/hyprixe-bluetooth"')
                            self.assertEqual(bar['bluetooth']['format-no-controller'], bar['bluetooth']['format-disabled'])
                            bar['bluetooth']['on-click'] = 'blueman-manager'
                            bar['bluetooth']['tooltip-format'] = 'Bluetooth: {status}'
                            for key in ('format-no-controller', 'tooltip-format-no-controller', 'tooltip-format-on',
                                        'tooltip-format-off', 'tooltip-format-disabled'):
                                del bar['bluetooth'][key]
                            del bar['backlight']
                            bar['modules-right'].remove('backlight')
                            bar['idle_inhibitor']['tooltip-format-activated'] = 'Presentation mode — verrouillage / veille automatiques inhibés'
                            bar['idle_inhibitor']['tooltip-format-deactivated'] = 'Idle enabled — verrouillage / veille automatiques actifs'
                            bar['network']['tooltip-format-disconnected'] = 'Réseau hors ligne'
                            bar['bluetooth']['tooltip-format-connected'] = 'Bluetooth: {num_connections} connecté(s)\n{device_enumerate}'
                            bar['pulseaudio']['format-muted'] = ' Muet'
                            self.assertEqual(bar['pulseaudio']['on-click'], '"$HOME/.local/bin/hyprixe-audio"')
                            self.assertEqual(bar['pulseaudio']['on-click-right'],
                                             '"$HOME/.local/bin/hyprixe-audio" --media-action mute')
                            bar['pulseaudio']['on-click'] = 'pavucontrol'
                            bar['pulseaudio']['on-click-right'] = 'wpctl set-mute @DEFAULT_AUDIO_SINK@ toggle'
                            bar['custom/traylauncher']['tooltip-format'] = 'Afficher / masquer le tray'
                            bar['battery']['tooltip-format'] = 'Batterie: {capacity}% · {time}'
                            bar['battery']['tooltip-format-charging'] = 'Charge: {capacity}% · {time}'
                            data = (json.dumps(bar, indent=2, ensure_ascii=False) + '\n').encode()
                        if target == roots['config'] / 'hypr/lua/rules.lua':
                            popup_rule = (b'hl.layer_rule({ name = "frosted-brightness-popup", match = { '
                                          b'namespace = "^hyprixe-brightness-popup$" }, blur = true, ignore_alpha = 0 })\n')
                            network_rule = (b'hl.layer_rule({ name = "frosted-network", match = { '
                                            b'namespace = "^hyprixe-network$" }, blur = true, ignore_alpha = 0 })\n')
                            bluetooth_rule = (b'hl.layer_rule({ name = "frosted-bluetooth", match = { '
                                              b'namespace = "^hyprixe-bluetooth$" }, blur = true, ignore_alpha = 0 })\n')
                            audio_rule = (b'hl.layer_rule({ name = "frosted-audio", match = { '
                                          b'namespace = "^hyprixe-audio$" }, blur = true, ignore_alpha = 0 })\n')
                            power_rule = (b'hl.layer_rule({ name = "frosted-power", match = { '
                                          b'namespace = "^hyprixe-power$" }, blur = true, ignore_alpha = 0 })\n')
                            calendar_rule = (b'hl.layer_rule({ name = "frosted-calendar", match = { '
                                             b'namespace = "^hyprixe-calendar$" }, blur = true, ignore_alpha = 0 })\n')
                            self.assertTrue(data.endswith(calendar_rule), 'Expected the scoped calendar blur rule')
                            data = data.removesuffix(calendar_rule)
                            self.assertTrue(data.endswith(power_rule), 'Expected the scoped power blur rule')
                            data = data.removesuffix(power_rule)
                            self.assertTrue(data.endswith(audio_rule), 'Expected the scoped audio blur rule')
                            data = data.removesuffix(audio_rule)
                            self.assertTrue(data.endswith(bluetooth_rule), 'Expected the scoped Bluetooth blur rule')
                            data = data.removesuffix(bluetooth_rule)
                            self.assertTrue(data.endswith(network_rule), 'Expected the scoped network blur rule')
                            data = data.removesuffix(network_rule)
                            self.assertTrue(data.endswith(popup_rule), 'Expected the scoped popup blur rule')
                            data = data.removesuffix(popup_rule)
                        if data is not None:
                            try:
                                data = data.decode().replace(str(home), '@HOME@').encode()
                            except UnicodeDecodeError:
                                pass
                        actual[target.relative_to(home).as_posix()] = {
                            'sha256': hashlib.sha256(data).hexdigest() if data is not None else None, 'mode': mode}
                    self.assert_payload_contract(actual, expected, custom=xdg == 'custom', scope=scope)
        sddm = sddm_theme.source_payload()
        changed_sddm = {sddm_theme.THEME_DIR + '/' + name for name in
                        ('Main.qml', 'theme.conf', 'metadata.desktop', 'components/GlassPane.qml',
                         'components/GlassButton.qml', 'components/GlassComboBox.qml')}
        # Dynamic colours/image are intentional; all other v1.1 assets stay exact.
        self.assertEqual({name: hashlib.sha256(sddm[name]).hexdigest() for name in fixture['sddm'] if name not in changed_sddm},
                         {name: digest for name, digest in fixture['sddm'].items() if name not in changed_sddm})
        self.assertFalse(set(fixture['sddm']) - set(sddm))

    def test_mapping_covers_all_shared_sources_without_changed_destinations(self):
        entries = list(mapped_files())
        sources = {source for source, _, _ in entries}
        for prefix in ('common/config', 'common/local', 'common/shell', 'common/wallpapers'):
            self.assertEqual({p for p in (ROOT / prefix).rglob('*') if p.is_file()} - sources, set())
        destinations = [(namespace, relative) for _, namespace, relative in entries]
        self.assertEqual(len(destinations), len(set(destinations)))
        for logical, installed in (('.config/kitty/kitty.conf', ('config', Path('kitty/kitty.conf'))),
                                   ('.config/hypr/rofi/config.rasi', ('config', Path('hypr/rofi/config.rasi'))),
                                   ('.config/hypr/waybar/style.css', ('config', Path('hypr/waybar/style.css')))):
            self.assertIn((source_path(ROOT, logical), *installed), entries)

    def test_declared_wallpapers_ship_and_test_fixtures_never_enter_payloads(self):
        with tempfile.TemporaryDirectory() as folder:
            home = Path(folder)
            generated = home / 'fixtures'
            subprocess.run([sys.executable, str(FIXTURES / 'wallpapers/generate.py'), str(generated)], check=True)
            self.assertEqual({p.name for p in generated.iterdir()}, {'photo-a.jpg', 'photo-b.png'})
            fixture_bytes = {p.read_bytes() for p in generated.iterdir()}
            for custom in (False, True):
                for profile in ('native', 'vmware'):
                    for scope in ('full', 'waybar', 'dolphin'):
                        with self.subTest(custom=custom, profile=profile, scope=scope):
                            roots = self.roots(home, custom)
                            payload = deploy.payload(roots, profile, home=home,
                                                     waybar_only=scope == 'waybar', dolphin_only=scope == 'dolphin')
                            for source in shipping_wallpapers(ROOT):
                                target = roots['data'] / 'hyprixe/wallpapers' / source.name
                                if scope == 'full':
                                    self.assertEqual(payload[target], (source.read_bytes(), 0o644))
                                else:
                                    self.assertNotIn(target, payload)
                            self.assertTrue(all(data not in fixture_bytes for data, _ in payload.values()))
                            self.assertNotIn(roots['data'] / 'hyprixe/wallpapers/wallpapers.json', payload)

    def test_frozen_contract_still_rejects_lost_changed_or_unexpected_runtime_files(self):
        data_prefix = '.local/share/hyprixe/wallpapers/'
        expected = {'.config/historical.conf': {'sha256': '0'*64, 'mode': 0o644},
                    '.config/kitty/kitty.conf': {'sha256': '1'*64, 'mode': 0o644}}
        actual = {**expected, **{data_prefix + p.name:
                  {'sha256': hashlib.sha256(p.read_bytes()).hexdigest(), 'mode': 0o644}
                  for p in shipping_wallpapers(ROOT)}}
        self.assert_payload_contract(actual, expected, custom=False, scope='full')
        mutations = []
        missing = dict(actual); missing.pop('.config/historical.conf'); mutations.append(missing)
        renamed = dict(actual); renamed['.config/renamed.conf'] = renamed.pop('.config/historical.conf'); mutations.append(renamed)
        mutations.append(dict(actual, **{'.config/historical.conf': {'sha256': '2'*64, 'mode': 0o644}}))
        # Even reviewed v1.2 content changes may not silently change permissions.
        mutations.append(dict(actual, **{'.config/kitty/kitty.conf': {'sha256': '1'*64, 'mode': 0o755}}))
        mutations.append(dict(actual, **{'.config/accidental.conf': {'sha256': '2'*64, 'mode': 0o644}}))
        mutations.append(dict(actual, **{data_prefix + 'accidental.png': {'sha256': '2'*64, 'mode': 0o644}}))
        image = data_prefix + shipping_wallpapers(ROOT)[0].name
        lost = dict(actual); lost.pop(image); mutations.append(lost)
        mutations.append(dict(actual, **{image: {'sha256': '2'*64, 'mode': 0o644}}))
        mutations.append(dict(actual, **{image: {'sha256': actual[image]['sha256'], 'mode': 0o755}}))
        for index, mutated in enumerate(mutations):
            with self.subTest(mutation=index), self.assertRaises(AssertionError):
                self.assert_payload_contract(mutated, expected, custom=False, scope='full')

    def test_pre_refactor_format_one_backup_restores_original_files_and_modes(self):
        fixture = json.loads((FIXTURES / 'debian-v1-backup.json').read_text())
        with tempfile.TemporaryDirectory() as tmp, contextlib.redirect_stdout(io.StringIO()):
            home = Path(tmp) / 'home'
            home.mkdir()
            manifest = json.loads(json.dumps(fixture['manifest']).replace('@HOME@', str(home)))
            self.assertEqual(manifest['format'], 1)
            originals = {}
            for entry in manifest['files']:
                if entry['backup'] is not None:
                    path = Path(entry['target'])
                    data = base64.b64decode(fixture['files'][entry['backup']])
                    path.parent.mkdir(parents=True, exist_ok=True)
                    path.write_bytes(data)
                    path.chmod(entry['mode'])
                    originals[path] = (data, entry['mode'])
            with patch.dict(os.environ, HOME=str(home)):
                content = deploy.payload(self.roots(home), 'native', home=home)
            # Rebase only the transient HOME-dependent installed hashes. The
            # independent golden test above prevents content drift being hidden.
            for entry in manifest['files']:
                path = Path(entry['target'])
                data, mode = content[path]
                if data is not None:
                    path.parent.mkdir(parents=True, exist_ok=True)
                    path.write_bytes(data)
                    path.chmod(mode)
                entry['after'] = deploy.digest(path)
            backup = home / '.local/state/hyprixe/backups' / manifest['id']
            (backup / 'files').mkdir(parents=True)
            for name, data in fixture['files'].items():
                (backup / 'files' / name).write_bytes(base64.b64decode(data))
            (backup / 'manifest.json').write_text(json.dumps(manifest))
            personal = home / '.config/personal-notes'
            personal.write_text('preserve')
            before = {path: (path.read_bytes(), path.stat().st_mode & 0o777)
                      for path in content if path.is_file()}
            with patch.dict(os.environ, HOME=str(home)):
                # v1.2 adds the common engine to this v1-format installation;
                # its separate transaction must also remain reversible.
                migration = deploy.install(home, self.roots(home), 'native')
                self.assertIsNotNone(migration)
                self.assertIsNone(deploy.install(home, self.roots(home), 'native'))
            self.assertEqual({path: (path.read_bytes(), path.stat().st_mode & 0o777)
                              for path in before}, before)
            self.assertEqual({p.name for p in backup.parent.iterdir()}, {manifest['id'], migration.name})
            deploy.restore(migration, home)
            deploy.restore(backup, home)
            for path, (data, mode) in originals.items():
                self.assertEqual(path.read_bytes(), data)
                self.assertEqual(path.stat().st_mode & 0o777, mode)
            self.assertFalse((home / '.config/wlogout/layout').exists())
            self.assertEqual(personal.read_text(), 'preserve')

    def test_moved_privileged_helper_starts_with_a_clean_python_environment(self):
        env = {k: v for k, v in os.environ.items() if k not in ('PYTHONPATH', 'PYTHONHOME')}
        result = subprocess.run(['python3', '-I', str(source_path(ROOT, 'scripts/sddm_theme.py')), '--help'],
                                env=env, text=True, capture_output=True)
        self.assertEqual(result.returncode, 0, result.stderr)
