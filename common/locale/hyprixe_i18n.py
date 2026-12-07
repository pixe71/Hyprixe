"""Hyprixe's GNU gettext domain, shared by desktop processes and adapters."""

import gettext
from functools import lru_cache
from io import BytesIO
import os
from pathlib import Path
import re


ROOT = Path(__file__).resolve().parent
DOMAIN = 'hyprixe'
LOCALE_VARIABLES = ('LANGUAGE', 'LC_ALL', 'LC_MESSAGES', 'LANG')


def locale_candidates(env):
    base = next((env.get(key) for key in LOCALE_VARIABLES[1:] if env.get(key)), '')
    # GNU gettext disables translations for the C family, including C.UTF-8.
    if re.fullmatch(r'(?:C(?:\.UTF-?8)?|POSIX)', base, re.I):
        return ('en',)
    preferred = env.get('LANGUAGE') or base
    result = []
    for locale in preferred.split(':'):
        if not re.fullmatch(r'[A-Za-z]{2,3}(?:[_-][A-Za-z0-9]+)?(?:\.[A-Za-z0-9_-]+)?(?:@[A-Za-z0-9_-]+)?', locale):
            continue
        locale = locale.lower().split('.', 1)[0].split('@', 1)[0].replace('-', '_', 1)
        language, sep, region = locale.partition('_')
        locale = language + sep + region.upper()
        if language == 'en':
            break
        for candidate in (locale, language):
            if candidate not in result:
                result.append(candidate)
    return tuple(result)


@lru_cache(maxsize=32)
def catalog(languages, root=ROOT):
    result = gettext.NullTranslations()
    # The named regional catalog, when present, takes precedence over its base.
    for language in reversed(languages):
        path = root / language / 'LC_MESSAGES' / f'{DOMAIN}.mo'
        try:
            with path.open('rb') as stream:
                translated = gettext.GNUTranslations(stream)
        except (OSError, EOFError):
            # A source checkout can localize its installer before deployment.
            source = root / (language + '.po')
            if not source.is_file():
                continue
            from catalogs import mo_bytes, read_po
            translated = gettext.GNUTranslations(BytesIO(mo_bytes(read_po(source))))
        translated.add_fallback(result)
        result = translated
    return result


def _(message):
    return catalog(locale_candidates(os.environ)).gettext(message)


def ngettext(singular, plural, count):
    return catalog(locale_candidates(os.environ)).ngettext(singular, plural, count)
