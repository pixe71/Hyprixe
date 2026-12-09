import argparse
import contextlib
import io
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'profiles/fedora/install'))
from fedora_deploy import SCOPE, keyboard_settings, planned_files, restore, transactions
from fedora_verify import selinux_enforcing, uwsm_session
from profile_checks import duplication_errors, registry
from source_layout import detect_profile
import deployment


class FedoraProfileTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.home = Path(temporary.name).resolve()
        self.roots = {name: self.home / name for name in ('config', 'data', 'cache', 'state')}

    def plan(self, mode='native', reinstall=False):
        with patch('fedora_deploy.keyboard_settings', return_value={'layout': 'de', 'variant': 'nodeadkeys'}):
            return planned_files(self.home, self.roots, mode, None, reinstall)

    def install(self, mode='native', dry=False, reinstall=False):
        with contextlib.redirect_stdout(io.StringIO()):
            return deployment.install(self.home, self.roots, mode, dry, custom_files=self.plan(mode, reinstall), scope=SCOPE)

    def test_backend_deploys_and_restores_without_other_profiles(self):
        repository = self.home / 'source'
        for directory in ('common', 'scripts', 'profiles/fedora'):
            shutil.copytree(ROOT / directory, repository / directory, ignore=shutil.ignore_patterns('__pycache__'))
        probe = """
import argparse
from pathlib import Path
import sys

sys.path.insert(0, str(Path.cwd() / 'profiles/fedora/install'))
from fedora_deploy import SCOPE, deployment, planned_files, restore
from fedora_sddm import FedoraTheme

home = Path(sys.argv[1])
home.mkdir()
roots = {name: home / name for name in ('config', 'data', 'cache', 'state')}
files = planned_files(home, roots, 'native', None, False)
deployment.install(home, roots, 'native', custom_files=files, scope=SCOPE)
assert (roots['config'] / 'hypr/hyprland.lua').is_file()
restore(home, roots, argparse.Namespace(list=False, backup=None, all=False, dry_run=False))
assert not (roots['config'] / 'hypr/hyprland.lua').exists()

system = Path(sys.argv[2])
system.mkdir()
theme = FedoraTheme(root=system)
identifier = theme.install()
_, manifest = theme.read(identifier)
assert manifest['format'] == 1
assert theme.effective_theme()[0] == 'hyprixe-frosted'
theme.restore(identifier)
assert not theme.effective_theme()[0]
assert all('/profiles/debian' not in path for path in sys.path)
"""
        result = subprocess.run([sys.executable, '-I', '-B', '-c', probe, str(self.home / 'desktop'),
                                 str(self.home / 'system')], cwd=repository, capture_output=True, text=True, timeout=30)
        self.assertEqual(result.returncode, 0, result.stderr)

    def test_detects_only_traditional_fedora_45(self):
        path, marker = self.home / 'os-release', self.home / 'ostree-booted'
        for contents, expected in (
            ('ID=fedora\nVERSION_ID="45"\nVARIANT_ID=workstation\n', 'fedora'),
            ('ID=fedora\nVERSION_ID=45\nVARIANT_ID=cloud\n', 'fedora'),
            ('ID=fedora\nVERSION_ID=44\n', None),
            ('ID=fedora\nVERSION_ID=45\nVARIANT_ID=rawhide\n', None),
            ('ID=fedora\nVERSION_ID=45\nRELEASE_TYPE=development\n', None),
            ('ID=fedora\nVERSION_ID=45\nVARIANT_ID=silverblue\n', None),
            ('ID=fedora\nVERSION_ID=45\nVARIANT_ID=kinoite\n', None),
            ('ID=fedora\nVERSION_ID=rawhide\n', None),
            ('ID=nobara\nID_LIKE=fedora\nVERSION_ID=45\n', None),
        ):
            with self.subTest(contents=contents):
                path.write_text(contents)
                self.assertEqual(detect_profile(path, marker), expected)
        path.write_text('ID=fedora\nVERSION_ID=45\n')
        marker.touch()
        self.assertIsNone(detect_profile(path, marker))

    def test_registry_and_no_duplicate_core(self):
        entry = registry(ROOT)['fedora']
        self.assertEqual(entry['common_source'], 'common')
        self.assertEqual(entry['architecture'], 'x86_64-linux')
        self.assertEqual(entry['release'], '45')
        self.assertFalse(duplication_errors(ROOT))

    def test_dry_run_writes_nothing(self):
        self.install(mode='vmware', dry=True)
        self.assertEqual(list(self.home.iterdir()), [])

    def test_payload_deploys_shared_files_and_catalogs(self):
        self.assertIsNotNone(self.install())
        config, data = self.roots['config'], self.roots['data']
        script = self.home / '.local/bin/hyprixe-display'
        self.assertEqual(script.read_bytes(), (ROOT / 'common/local/bin/hyprixe-display').read_bytes())
        self.assertTrue(os.access(script, os.X_OK))
        audio = self.home / '.local/bin/hyprixe-audio'
        self.assertTrue(os.access(audio, os.X_OK))
        self.assertEqual(audio.read_bytes(), (ROOT / 'common/local/bin/hyprixe-audio').read_bytes())
        self.assertEqual((data / 'hyprixe/audio/audio_streams.py').read_bytes(),
                         (ROOT / 'common/local/share/hyprixe/audio/audio_streams.py').read_bytes())
        self.assertEqual((config / 'hypr/hyprland.lua').read_bytes(),
                         (ROOT / 'common/config/hypr/hyprland.lua').read_bytes())
        settings = (config / 'hypr/UserConfigs/user_settings.lua').read_text()
        self.assertIn('kb_layout = "de"', settings)
        self.assertIn('kb_variant = "nodeadkeys"', settings)
        for language in ('de', 'es', 'fr'):
            catalog = data / 'hyprixe/locale' / language / 'LC_MESSAGES/hyprixe.mo'
            self.assertTrue(catalog.is_file())
        bar = (config / 'hypr/waybar/configs/Frosted-Glass').read_text()
        self.assertIn('"tooltip-format": "Fedora"', bar)
        self.assertIn('hyprixe-audio', bar)
        self.assertIn('ColorScheme=HyprixeFrostedDolphin', (config / 'dolphinrc').read_text())
        self.assertIsNone(self.install())
        self.assertEqual(len(transactions(self.home, self.roots)), 1)

    def test_hardware_update_and_restore_preserve_other_files(self):
        config = self.roots['config']
        config.mkdir()
        existing = config / 'mimeapps.list'
        existing.write_text('[Default Applications]\ninode/directory=personal.desktop;\n')
        existing.chmod(0o640)
        self.install()
        profile = config / 'hypr/profile.lua'
        native = profile.read_bytes()
        self.assertIsNotNone(self.install(mode='vmware'))
        self.assertIn(b'LIBGL_ALWAYS_SOFTWARE', profile.read_bytes())
        with contextlib.redirect_stdout(io.StringIO()):
            restore(self.home, self.roots, argparse.Namespace(list=False, backup=None, all=False, dry_run=False))
            self.assertEqual(profile.read_bytes(), native)
            restore(self.home, self.roots, argparse.Namespace(list=False, backup=None, all=True, dry_run=False))
        self.assertFalse(profile.exists())
        self.assertIn('personal.desktop', existing.read_text())
        self.assertEqual(existing.stat().st_mode & 0o777, 0o640)

    def test_existing_unmanaged_hyprland_config_blocks_install(self):
        path = self.roots['config'] / 'hypr/hyprland.conf'
        path.parent.mkdir(parents=True)
        path.write_text('personal configuration')
        with self.assertRaisesRegex(ValueError, 'unmanaged files'):
            self.install()
        self.assertEqual(path.read_text(), 'personal configuration')
        self.assertFalse(self.roots['state'].exists())

    def test_unmanaged_symlink_is_preserved(self):
        folder = self.roots['config'] / 'hypr'
        folder.mkdir(parents=True)
        original = folder / 'personal.lua'
        original.write_text('personal configuration')
        path = folder / 'hyprland.lua'
        path.symlink_to(original.name)
        with self.assertRaisesRegex(ValueError, 'unmanaged files'):
            self.install()
        self.assertEqual(path.readlink(), Path(original.name))
        self.assertEqual(original.read_text(), 'personal configuration')

    def test_preserves_personal_edits_and_reinstalls_a_missing_managed_file(self):
        self.install()
        config = self.roots['config']
        personal = config / 'hypr/UserConfigs/user_settings.lua'
        personal.write_text('personal configuration')
        program = self.home / '.local/bin/hyprixe-network'
        program.unlink()
        self.assertIsNone(self.install())
        self.assertFalse(program.exists())
        self.assertIsNotNone(self.install(reinstall=True))
        self.assertEqual(personal.read_text(), 'personal configuration')
        self.assertTrue(program.is_file())

    def test_update_preserves_changed_permissions(self):
        self.install()
        profile = self.roots['config'] / 'hypr/profile.lua'
        profile.chmod(0o600)
        self.assertIsNotNone(self.install(mode='vmware'))
        self.assertEqual(profile.stat().st_mode & 0o777, 0o600)

    def test_keyboard_preference_from_environment(self):
        with patch.dict(os.environ, {'XKB_DEFAULT_LAYOUT': 'us,fr', 'XKB_DEFAULT_OPTIONS': 'grp:alt_shift_toggle'}):
            with patch('fedora_deploy.shutil.which', return_value=None):
                self.assertEqual(keyboard_settings(), {'layout': 'us,fr', 'options': 'grp:alt_shift_toggle'})

    def test_uwsm_entry_requires_a_visible_hyprland_launcher(self):
        path = self.home / 'hyprland-uwsm.desktop'
        path.write_text('[Desktop Entry]\nExec=Hyprland\n')
        self.assertIsNone(uwsm_session(self.home))
        path.write_text('[Desktop Entry]\nExec=/usr/bin/uwsm start -- hyprland.desktop\nHidden=true\n')
        self.assertIsNone(uwsm_session(self.home))
        path.write_text('[Desktop Entry]\nExec=/usr/bin/uwsm start -- hyprland.desktop\nHidden=false\n')
        self.assertEqual(uwsm_session(self.home), path)

    def test_selinux_requires_enforcing(self):
        with patch('fedora_verify.shutil.which', return_value='/usr/sbin/getenforce'), \
                patch('fedora_verify.subprocess.run') as run:
            for mode in ('Disabled', 'Permissive', 'Enforcing'):
                run.return_value.stdout = mode + '\n'
                self.assertEqual(selinux_enforcing(), mode == 'Enforcing')
