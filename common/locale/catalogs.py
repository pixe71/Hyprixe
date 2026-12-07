"""Read PO catalogs and build deterministic GNU MO files."""

import ast
from pathlib import Path
import re
import struct
from string import Formatter
import subprocess
import tempfile
import xml.etree.ElementTree as ET


ROOT = Path(__file__).resolve().parent
PLURALS = {
    'fr': 'nplurals=2; plural=(n > 1);',
    'es': 'nplurals=2; plural=(n != 1);',
    'de': 'nplurals=2; plural=(n != 1);',
}
QML_CALL = re.compile(r'\bqsTr\(("(?:[^"\\]|\\.)*")')


def read_po(path):
    entries = {}
    entry, field = {}, None
    for line in [*path.read_text(encoding='utf-8').splitlines(), '']:
        if not line:
            if 'msgid' in entry:
                key = entry['msgid']
                if key in entries:
                    raise ValueError(f'{path}: duplicate msgid {key!r}')
                entries[key] = entry
            entry, field = {}, None
        elif line.startswith('#,'):
            entry['flags'] = line[2:].replace(',', ' ').split()
        elif line.startswith('#'):
            entry.setdefault('comments', []).append(line)
        elif line.startswith('"') and field:
            entry[field] += ast.literal_eval(line)
        else:
            match = re.fullmatch(r'(msgid|msgid_plural|msgstr(?:\[\d+\])?) (".*")', line)
            if not match:
                raise ValueError(f'{path}: invalid PO line {line!r}')
            field, text = match.groups()
            entry[field] = ast.literal_eval(text)
    return entries


def fields(message):
    return sorted((key, spec, conversion or '') for _, key, spec, conversion
                  in Formatter().parse(message) if key is not None)


def translated(entry, count=None):
    if 'fuzzy' in entry.get('flags', ()):
        return ()
    if 'msgid_plural' not in entry:
        return (entry.get('msgstr', ''),)
    if count is None:
        return tuple(entry[key] for key in sorted(entry) if key.startswith('msgstr['))
    return tuple(entry.get(f'msgstr[{index}]', '') for index in range(count))


def mo_bytes(entries):
    table = {}
    for key, entry in entries.items():
        values = translated(entry)
        if values and all(values):
            orig = key + ('\0' + entry['msgid_plural'] if 'msgid_plural' in entry else '')
            table[orig.encode()] = '\0'.join(values).encode()
    ordered = sorted(table)
    offset = 28 + 16 * len(ordered)
    offsets, strings = bytearray(), bytearray()
    for column in (ordered, [table[key] for key in ordered]):
        for value in column:
            offsets += struct.pack('<2I', len(value), offset + len(strings))
            strings += value + b'\0'
    return struct.pack('<7I', 0x950412de, 0, len(ordered), 28, 28 + 8 * len(ordered), 0, 0) + offsets + strings


def compiled():
    for path in sorted(ROOT.glob('*.po')):
        yield Path(path.stem, 'LC_MESSAGES', 'hyprixe.mo'), mo_bytes(read_po(path))


def compile_greeter(qml, output, lrelease):
    """Derive SDDM's native Qt catalogs from the same PO files as the desktop."""
    messages = [ast.literal_eval(match[1]) for match in QML_CALL.finditer(qml.read_text(encoding='utf-8'))]
    output.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory() as work:
        for catalog in sorted(ROOT.glob('*.po')):
            entries = read_po(catalog)
            language = catalog.stem
            ts = ET.Element('TS', version='2.1', language=language)
            context = ET.SubElement(ts, 'context')
            ET.SubElement(context, 'name').text = qml.stem
            for key in messages:
                values = translated(entries.get(key, {}))
                if values and values[0]:
                    message = ET.SubElement(context, 'message')
                    ET.SubElement(message, 'source').text = key
                    ET.SubElement(message, 'translation').text = values[0]
            source = Path(work) / f'{language}.ts'
            ET.ElementTree(ts).write(source, encoding='utf-8', xml_declaration=True)
            subprocess.run([lrelease, '-silent', source, '-qm', output / f'{language}.qm'], check=True)
