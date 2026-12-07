"""Adapters for applications whose configuration formats cannot call gettext."""

import json
import os
from pathlib import Path
import re

from hyprixe_i18n import _


WAYBAR_MESSAGES = {
    'idle_inhibitor': ('tooltip-format-activated', 'tooltip-format-deactivated'),
    'network': ('tooltip-format-disconnected',),
    'bluetooth': ('tooltip-format', 'tooltip-format-disabled', 'tooltip-format-off', 'tooltip-format-on',
                  'tooltip-format-no-controller', 'tooltip-format-connected'),
    'pulseaudio': ('format-muted',),
    'custom/power': ('tooltip-format',),
    'custom/traylauncher': ('tooltip-format',),
    'backlight': ('tooltip-format',),
    'battery': ('tooltip-format', 'tooltip-format-charging'),
}


def rofi_theme(surface):
    search = {
        'launcher': _('Search…'),
        'windows': _('Search windows…'),
        'clipboard': ' 📋 ' + _('Search clipboard'),
        'calc': ' 🧮 ' + _('Calculate'),
    }

    def quote(value):
        # Rofi decodes C escapes with g_strcompress and expects UTF-8 text.
        value = value.replace('\\', '\\\\').replace('"', '\\"').replace('\0', '\ufffd')
        value = re.sub(r'[\x01-\x1f\x7f]', lambda char: f'\\{ord(char[0]):03o}', value)
        return f'"{value}"'

    # Rofi 2.0's lexer can consume everything between the first and last
    # quotes on one line as a single string.
    rules = ['entry {', f'    placeholder: {quote(search[surface])};', '}']
    if surface in ('launcher', 'windows'):
        labels = {
            'display-drun': '  ' + _('apps'),
            'display-run': '  ' + _('term'),
            'display-filebrowser': '  ' + _('files'),
            'display-window': '  ' + _('windows'),
        }
        rules.append('configuration {')
        rules.extend(f'    {name}: {quote(label)};' for name, label in labels.items())
        rules.append('}')
    return '\n'.join(rules)


def translate_waybar(config):
    for module, keys in WAYBAR_MESSAGES.items():
        settings = config.get(module, {})
        for key in keys:
            if key in settings:
                # Keep icon glyphs out of the catalogs and preserve fmt fields.
                value = settings[key]
                icon, sep, body = value.partition(' ') if value.startswith(' ') else ('', '', value)
                settings[key] = icon + sep + _(body)
    return config


def translate_lock(text):
    return re.sub(r'(?m)^(\s*)(placeholder_text|fail_text)( = )(.*)$',
                  lambda match: ''.join(match.groups()[:3]) + _(match[4]), text)


def wlogout_layout(text):
    # Wlogout reads a sequence of JSON objects rather than a JSON array.
    decoder = json.JSONDecoder()
    while text.strip():
        block, end = decoder.raw_decode(text.lstrip())
        block['text'] = _(block['text'])
        yield json.dumps(block, ensure_ascii=False)
        text = text.lstrip()[end:]


def stable_config(settings):
    """Keep process-readable generated file paths stable within the session."""
    root = Path(os.environ['XDG_RUNTIME_DIR']) / 'hyprixe-i18n'
    root.mkdir(exist_ok=True, mode=0o700)
    data = settings.encode()
    from hashlib import sha256
    import tempfile
    target = root / sha256(data).hexdigest()
    if not target.is_file():
        with tempfile.NamedTemporaryFile(dir=root, delete=False) as stream:
            stream.write(data)
        temporary = Path(stream.name)
        try:
            temporary.replace(target)
        finally:
            temporary.unlink(missing_ok=True)
    return str(target)


def keybind_strings(text):
    return (json.loads(value) for value in re.findall(r'\bhx\(("(?:[^"\\]|\\.)*")\)', text))


def keybind_table():
    root = Path(os.environ.get('XDG_CONFIG_HOME') or Path.home() / '.config')
    for key in keybind_strings((root / 'hypr/lua/keybinds.lua').read_text(encoding='utf-8')):
        value = _(key)
        if '\n' not in value and '\t' not in value:
            print(f'{key}\t{value}')
