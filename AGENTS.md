# Contributing to Hyprixe

These rules apply to all Hyprixe contributions.

## Contribution language

- Write all documentation in English.
- Write code comments in English.
- Name variables and functions in English.
- Write commit messages and pull request descriptions in English.

## Wiki maintenance

Whenever you add, remove or edit a Wiki page, check `docs/wiki/_Sidebar.md` and update it as needed in the same contribution. Keep the sidebar in English, group related pages, and link to each page exactly once. Verify the affected links and Markdown anchors.

## Required internationalization

- Localize every user-facing string you add or change, including labels, help text, tooltips, shortcut descriptions, notifications, errors, confirmations and counters.
- Support English (`en`), French (`fr`), Spanish (`es`) and German (`de`) in every user interface. Write source strings in English and use them as the fallback when a language or translation is unavailable. Provide all required translations in the same contribution as the user-facing change.
- Reuse GNU gettext, the existing catalogs and the adapters in `common/locale/`. Use the translation interface for the component you are changing. Preserve format placeholders and use the catalog's plural forms for quantities. Keep commands, technical identifiers, SSIDs and paths unchanged.
- Update `common/locale/hyprixe.pot` and the affected PO catalogs when messages change. Add the translations, compile the catalogs and run the project's checks for completeness, syntax and formatting.

```bash
python3 -B scripts/i18n.py extract
python3 -B scripts/i18n.py update
python3 -B scripts/i18n.py compile
python3 -B scripts/i18n.py check
python3 -B -m unittest discover -s tests -p test_i18n.py
```

Check each affected graphical interface in English, French, Spanish and German. Make sure labels remain readable and check long or dynamic strings for overflow, clipping and overlap with controls.

[Internationalization guide](docs/wiki/Internationalization.md)

## Core + Profiles architecture

- Keep shared logic and resources, including translations, in `common/`. Use `profiles/` for distribution-specific integration and reuse shared components in both profiles.
- Maintain compatibility with Debian and NixOS. Verify the feature and its deployment with the relevant checks for each profile.

[Hyprixe architecture](docs/wiki/Architecture.md)
