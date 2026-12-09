#!/usr/bin/env python3
"""Extract, update, check and compile the Hyprixe message catalogs."""

import argparse
import ast
from dataclasses import dataclass, field
import json
from pathlib import Path
import re
import shutil
import subprocess
import sys

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO / 'common/locale'))
from catalogs import PLURALS, ROOT, compile_greeter, compiled, fields, read_po, translated
from surfaces import WAYBAR_MESSAGES


@dataclass
class Message:
    plural: str | None = None
    references: list = field(default_factory=list)


def sources():
    for root in ('common', 'profiles/debian', 'profiles/fedora', 'scripts'):
        yield from (path for path in (REPO / root).rglob('*')
                    if path.is_file() and path.suffix in ('.py', '.sh', '.lua', '.qml'))
    yield from (REPO / 'common/local/bin').iterdir()


LITERAL = r"""("(?:[^"\\]|\\.)*"|'(?:[^'\\]|\\.)*')"""
SHELL_CALL = re.compile(r'\b(hx_count|hx)\s+' + LITERAL)
LUA_CALL = re.compile(r'\bhx\(' + LITERAL)
QML_CALL = re.compile(r'\bqsTr\(' + LITERAL)
GREETER = REPO / 'common/sddm/themes/hyprixe-frosted/Main.qml'


def extract():
    messages = {}

    def add(path, line, singular, plural=None):
        message = messages.setdefault(singular, Message())
        if plural:
            if message.plural and message.plural != plural:
                raise ValueError(f'Conflicting plurals for {singular!r}')
            message.plural = plural
        message.references.append(f'{path.relative_to(REPO).as_posix()}:{line}')

    for path in sorted(sources()):
        raw = path.read_text(encoding='utf-8')
        if path.suffix == '.py' or path.parent.name == 'bin' and raw.startswith('#!/usr/bin') and 'python' in raw.splitlines()[0]:
            for node in ast.walk(ast.parse(raw, filename=str(path))):
                if not isinstance(node, ast.Call) or not isinstance(node.func, ast.Name):
                    continue
                size = {'_': 1, 'ngettext': 2}.get(node.func.id)
                if size is not None and len(node.args) >= size:
                    values = node.args[:size]
                    if all(isinstance(value, ast.Constant) and isinstance(value.value, str) for value in values):
                        add(path, node.lineno, *(value.value for value in values))
        elif path.suffix in ('.sh', '.lua', '.qml'):
            for line, raw_line in enumerate(raw.splitlines(), 1):
                if path.suffix == '.sh':
                    for match in SHELL_CALL.finditer(raw_line):
                        plural = re.match(r'\s+' + LITERAL, raw_line[match.end():]) if match[1] == 'hx_count' else None
                        if match[2].startswith("'"):
                            add(path, line, ast.literal_eval(match[2]), ast.literal_eval(plural[1]) if plural else None)
                else:
                    for match in (LUA_CALL if path.suffix == '.lua' else QML_CALL).finditer(raw_line):
                        add(path, line, ast.literal_eval(match[1]))

    waybar = REPO / 'common/config/hypr/waybar/configs/Frosted-Glass'
    raw = waybar.read_text(encoding='utf-8')
    config = json.loads(raw)
    for module, keys in WAYBAR_MESSAGES.items():
        for key in keys:
            value = config[module][key]
            body = value.removeprefix(' ')
            add(waybar, next(i for i, line in enumerate(raw.splitlines(), 1)
                             if json.dumps(value, ensure_ascii=False) in line), body)
    lock = REPO / 'common/config/hypr/hyprlock.conf'
    for line, raw in enumerate(lock.read_text(encoding='utf-8').splitlines(), 1):
        match = re.match(r'\s*(?:placeholder_text|fail_text) = (.*)', raw)
        if match:
            add(lock, line, match[1])
    layout = REPO / 'common/config/wlogout/layout'
    for line, raw in enumerate(layout.read_text(encoding='utf-8').splitlines(), 1):
        match = re.search(r'"text":\s*' + LITERAL, raw)
        if match:
            add(layout, line, ast.literal_eval(match[1]))
    return dict(sorted(messages.items()))


def number_of_forms(rule):
    match = re.fullmatch(r'nplurals=([1-9]\d*);\s*plural=[^;]+;', rule)
    if not match:
        raise ValueError(f'Invalid plural rule: {rule}')
    return int(match[1])


def plural_rule(existing):
    header = existing.get('', {}).get('msgstr', '')
    return next((line.split(':', 1)[1].strip() for line in header.splitlines()
                 if line.startswith('Plural-Forms:')), '')


def write_catalog(path, messages, existing=None, rule=None):
    existing = existing or {}
    language = path.stem if path.suffix == '.po' else ''
    lines = ['msgid ""', 'msgstr ""']
    quote = lambda value: json.dumps(value, ensure_ascii=False)
    header = ('Project-Id-Version: Hyprixe\n'
              'MIME-Version: 1.0\nContent-Type: text/plain; charset=UTF-8\n'
              'Content-Transfer-Encoding: 8bit\n')
    if language:
        rule = rule or plural_rule(existing) or PLURALS[language]
        header += f'Language: {language}\nPlural-Forms: {rule}\n'
    lines.extend(quote(line) for line in header.splitlines(keepends=True))
    for key, message in messages.items():
        old = existing.get(key, {})
        lines += ['', *[comment for comment in old.get('comments', ()) if not comment.startswith('#:')]]
        lines += ['#: ' + ' '.join(sorted(set(message.references)))]
        flags = set(old.get('flags', ()))
        if 'msgid_plural' in old and old['msgid_plural'] != message.plural:
            flags.add('fuzzy')
        if fields(key):
            flags.add('python-brace-format')
        if flags:
            lines += ['#, ' + ', '.join(sorted(flags))]
        lines += ['msgid ' + quote(key)]
        if message.plural:
            lines += ['msgid_plural ' + quote(message.plural)]
            for i in range(number_of_forms(rule) if language else 2):
                name = f'msgstr[{i}]'
                lines += [name + ' ' + quote(old.get(name, ''))]
        else:
            lines += ['msgstr ' + quote(old.get('msgstr', ''))]
    path.write_text('\n'.join(lines) + '\n', encoding='utf-8', newline='\n')


def check(messages):
    failures = []
    template = read_po(ROOT / 'hyprixe.pot')
    expected = {key: value.plural for key, value in messages.items()}
    if {key: value.get('msgid_plural') for key, value in template.items() if key} != expected:
        failures.append('hyprixe.pot is stale. Run scripts/i18n.py extract.')
    for language in PLURALS:
        if not (ROOT / f'{language}.po').is_file():
            failures.append(f'Missing supported language: {language}')
    for key, plural in expected.items():
        if plural and fields(key) != fields(plural):
            failures.append(f'Inconsistent variables in the plural forms of {key!r}')
    tokens = re.compile(r'\$[A-Z_]+|</?i>')
    for path in sorted(ROOT.glob('*.po')):
        entries = read_po(path)
        rule = number_of_forms(plural_rule(entries))
        for key, message in messages.items():
            entry = entries.get(key, {})
            values = translated(entry, rule)
            if entry.get('msgid_plural') != message.plural or not values or not all(values):
                failures.append(f'{path.name}: missing or fuzzy translation for {key!r}')
            elif any(fields(value) != fields(key) or '\x1f' in value
                     or sorted(tokens.findall(value)) != sorted(tokens.findall(key)) for value in values):
                failures.append(f'{path.name}: invalid format in translation for {key!r}')
            elif any(key.count('\n') != value.count('\n') for value in values):
                failures.append(f'{path.name}: wrong line count in translation for {key!r}')
        for key in entries.keys() - messages.keys() - {''}:
            failures.append(f'{path.name}: obsolete key {key!r}')
        if shutil.which('msgfmt'):
            result = subprocess.run(['msgfmt', '--check-format', '-o', '/dev/null', path],
                                    capture_output=True, text=True, check=False)
            if result.returncode:
                failures.append(result.stderr.strip())
    return failures


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('action', choices=('extract', 'update', 'check', 'compile', 'add-language', 'sddm'))
    parser.add_argument('target', nargs='?')
    parser.add_argument('--plural-forms')
    parser.add_argument('--lrelease', default='lrelease')
    args = parser.parse_args(argv)
    if args.action == 'sddm':
        compile_greeter(GREETER, Path(args.target), args.lrelease)
        return 0
    if args.action == 'compile':
        output = Path(args.target) if args.target else ROOT
        for relative, data in compiled():
            target = output / relative
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(data)
        return 0
    messages = extract()
    if args.action == 'check':
        failures = check(messages)
        print('\n'.join(failures) if failures else f'{len(messages)} messages checked.')
        return bool(failures)
    if args.action in ('extract', 'update'):
        write_catalog(ROOT / 'hyprixe.pot', messages)
    if args.action == 'update':
        for path in ROOT.glob('*.po'):
            write_catalog(path, messages, read_po(path))
    if args.action == 'add-language':
        if not args.target or not re.fullmatch(r'[a-z]{2,3}(?:_[A-Za-z0-9]{2,3})?', args.target):
            parser.error('Specify a language code such as it or pt_BR.')
        language, sep, region = args.target.partition('_')
        if language == 'en':
            parser.error('English is the source language.')
        path = ROOT / (language + sep + region.upper() + '.po')
        if path.exists() or not (args.plural_forms or args.target in PLURALS):
            parser.error('Specify a new language and its --plural-forms.')
        write_catalog(path, messages, rule=args.plural_forms)
    return 0


if __name__ == '__main__':
    sys.exit(main())
