"""Verify catalog coverage, native MO loading and the desktop adapters."""

import gettext
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch


ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'common/locale'))
sys.path.insert(0, str(ROOT / 'scripts'))
import i18n
from catalogs import compiled, fields, mo_bytes
from hyprixe_i18n import catalog, locale_candidates, ngettext
from surfaces import keybind_strings, rofi_theme, translate_lock, translate_waybar, wlogout_layout


class Internationalization(unittest.TestCase):
    def test_templates_and_catalogs_are_current_and_complete(self):
        self.assertEqual(i18n.check(i18n.extract()), [])

    def test_session_variable_priority_and_regional_fallback(self):
        self.assertEqual(locale_candidates({'LANG': 'fr_CA.UTF-8'}), ('fr_CA', 'fr'))
        self.assertEqual(locale_candidates({'LC_ALL': 'de_DE.UTF-8', 'LC_MESSAGES': 'es_MX', 'LANG': 'fr'}),
                         ('de_DE', 'de'))
        self.assertEqual(locale_candidates({'LC_MESSAGES': 'es_MX.UTF-8', 'LANG': 'fr'}), ('es_MX', 'es'))
        self.assertEqual(locale_candidates({'LANGUAGE': 'xx:fr_CA:de', 'LC_ALL': 'es_ES.UTF-8'}),
                         ('xx', 'fr_CA', 'fr', 'de'))
        self.assertEqual(locale_candidates({'LANGUAGE': 'en_GB:fr_CA', 'LANG': 'fr'}), ())
        self.assertEqual(locale_candidates({'LANGUAGE': 'fr', 'LC_ALL': 'C'}), ('en',))
        self.assertEqual(locale_candidates({'LANGUAGE': 'fr', 'LC_ALL': 'C.UTF-8'}), ('en',))
        self.assertEqual(locale_candidates({'LANGUAGE': '../../fr:es'}), ('es',))

    def test_compiled_files_load_and_english_fallback(self):
        with tempfile.TemporaryDirectory() as work:
            root = Path(work)
            for path, data in compiled():
                target = root / path
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_bytes(data)
                with target.open('rb') as stream:
                    self.assertIsInstance(gettext.GNUTranslations(stream), gettext.GNUTranslations)
            # A deliberately incomplete regional catalog inherits the base language.
            target = root / 'fr_CA/LC_MESSAGES/hyprixe.mo'
            target.parent.mkdir(parents=True)
            target.write_bytes(mo_bytes({'': {'msgstr': 'Content-Type: text/plain; charset=UTF-8\n'},
                                         'Details': {'msgstr': 'Renseignements'}}))
            tr = catalog(('fr_CA', 'fr'), root)
            self.assertEqual((tr.gettext('Details'), tr.gettext('Network')), ('Renseignements', 'Réseau'))
            for requested, title in [('en_US', 'Network'), ('en_GB', 'Network'), ('fr_CA', 'Réseau'),
                                     ('es_MX', 'Red'), ('de_DE', 'Netzwerk'), ('ja_JP', 'Network')]:
                with self.subTest(locale=requested):
                    tr = catalog(locale_candidates({'LANG': requested + '.UTF-8'}), root)
                    self.assertEqual(tr.gettext('Network'), title)
                    self.assertEqual(tr.gettext('An untranslated message from a newer release.'),
                                     'An untranslated message from a newer release.')

    def test_plural_rules_keep_a_numeric_field(self):
        singular, plural = '{seconds} second', '{seconds} seconds'
        for language, words in {
            'en': ('seconds', 'second', 'seconds'), 'fr': ('seconde', 'seconde', 'secondes'),
            'es': ('segundos', 'segundo', 'segundos'), 'de': ('Sekunden', 'Sekunde', 'Sekunden'),
        }.items():
            with self.subTest(language=language), patch.dict(os.environ, {'LANG': language}, clear=True):
                result = [ngettext(singular, plural, n).format(seconds=n) for n in range(3)]
                self.assertEqual(result, [f'{n} {word}' for n, word in enumerate(words)])

    def test_adapters_keep_commands_markup_and_variables(self):
        config = json.loads((ROOT / 'common/config/hypr/waybar/configs/Frosted-Glass').read_text(encoding='utf-8'))
        original_action = config['network']['on-click']
        with patch.dict(os.environ, {'LANG': 'de_DE.UTF-8'}, clear=True):
            settings = translate_waybar(config)
            self.assertEqual(settings['network']['on-click'], original_action)
            self.assertEqual(settings['network']['tooltip-format-disconnected'], 'Netzwerk offline')
            self.assertEqual(fields(settings['battery']['tooltip-format']), fields('Battery: {capacity}% · {time}'))
            layout = json.loads(next(wlogout_layout('{"text":"Lock","action":"hyprixe-session lock"}')))
            self.assertEqual(layout, {'text': 'Sperren', 'action': 'hyprixe-session lock'})
            self.assertIn('$ATTEMPTS', translate_lock('    fail_text = Failed ($ATTEMPTS)'))
            self.assertIn('Fenster suchen…', rofi_theme('windows'))
        binds = (ROOT / 'common/config/hypr/lua/keybinds.lua').read_text(encoding='utf-8')
        self.assertIn('Display projection', set(keybind_strings(binds)))

    def test_process_uses_inherited_locale(self):
        helper = ROOT / 'common/local/bin/hyprixe-i18n'
        for preference, expected in [('fr_CA', 'Réseau'), ('es_MX', 'Red'), ('de_DE', 'Netzwerk'), ('it_IT', 'Network')]:
            env = dict(os.environ, LANGUAGE=preference, LANG='en_US.UTF-8', LC_ALL='en_US.UTF-8')
            result = subprocess.run([sys.executable, helper, 'text', 'Network'], env=env,
                                    check=True, capture_output=True, encoding='utf-8')
            self.assertEqual(result.stdout.strip(), expected)
