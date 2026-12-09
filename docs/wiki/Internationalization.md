# Internationalization

Hyprixe uses the session language on Debian, NixOS and the Fedora preview.
English (`en`) is the source and fallback language. French (`fr`), Spanish
(`es`) and German (`de`) use GNU gettext catalogs.

## Session language

`LC_ALL`, `LC_MESSAGES` and `LANG`, in that order, determine the message
locale. For a regular locale, `LANGUAGE` can set a preference list such as
`fr_CA:fr:en`. The explicit `C`, `C.UTF-8` and `POSIX` locales select
English. Hyprixe tries the exact regional variant followed by the base
language. For example, `fr_CA.UTF-8` and `fr_FR.UTF-8` use `fr` when they
have no regional catalog. A message falls back to English after the
preference list is exhausted.

Processes read their environment at launch. Sign out and sign back in to
apply a new language to the entire desktop. UWSM passes the session locale
variables to services including Waybar and the projection worker. Hyprixe
preserves the system's regional settings. The SDDM login screen follows the
Qt greeter locale available before the user signs in. Applications continue
to format dates according to their own locale settings.

## User-facing strings

| Surface | Integration |
| --- | --- |
| Network panel and IP editor | GTK labels, help text, states and errors use gettext. Counters use catalog plural forms. |
| Projection and Rofi confirmations | The worker translates modes, lists, questions and notifications. The patched Rofi receives the countdown labels and uses the existing monotonic deadline. |
| Launcher, window switcher, calculator and clipboard | A Rasi overlay supplies translated labels at launch. |
| Waybar and brightness | An adapter translates Hyprixe formats from JSON. Temperature tooltips and the brightness panel use gettext. |
| Lock screen, session menu and screenshots | Adapters render Hyprlock and Wlogout text under the XDG runtime directory. Scripts translate messages, notifications and screenshot countdowns. |
| Themes and wallpapers | Hyprixe tools use the shared catalog for visible actions, states, warnings and errors. |
| Hyprland shortcuts | Lua loads translated descriptions. Key chords and the prefixes used by diagnostics keep their stable form. |
| Installation and SDDM login | Installer messages use the shared catalog. The SDDM theme uses `qsTr` and Qt `QM` files generated from the same PO files. |

Program names, SSIDs, profile identifiers, paths and data returned by the
system retain their original values. Rofi, GTK, Waybar, NetworkManager,
Polkit and other dependencies handle their own text. Waybar can also load a
personal JSONC configuration or one with includes using its native parser.

## Catalogs and installation

`common/locale/hyprixe.pot` lists messages and their source references.
`fr.po`, `es.po` and `de.po` contain translations. English uses the source
text directly.

Debian and Fedora build MO catalogs from the PO files and install them with
the adapters under `${XDG_DATA_HOME:-$HOME/.local/share}/hyprixe/locale`.
Home Manager exposes the same resources from the Nix Store at the XDG
location. Configurations generated at launch live under `XDG_RUNTIME_DIR`.
Debian and Fedora can build the patched Rofi when the installed version
lacks localized countdown support.

## Contributing

1. Write the source message in English. Use `_()` in Python, `hx` in Bash
   and Lua, and `qsTr()` in QML. Register new static configuration keys in
   the corresponding adapter.
2. Keep named placeholders such as `{path}` inside the complete message.
   Preserve formats and component variables such as `$ATTEMPTS`. Use
   `ngettext()` or `hx_count` for quantities.
3. Extract the template, update the PO files and add translations. Use the
   source references to find the context of each message.
4. Check completeness, placeholders and syntax. The checker also uses GNU
   `msgfmt` to validate formats when available.

```bash
python3 -B scripts/i18n.py extract
python3 -B scripts/i18n.py update
python3 -B scripts/i18n.py compile
python3 -B scripts/i18n.py check
python3 -B -m unittest discover -s tests -p test_i18n.py
```

For example, to add Italian, create its PO file and fill in its translations.

```bash
python3 -B scripts/i18n.py add-language it --plural-forms 'nplurals=2; plural=(n != 1);'
```

Profiles discover new catalogs automatically. CI checks the catalogs and runs
the fallback tests. On NixOS, `nix build .#checks.x86_64-linux.localization`
also checks the packaged catalogs.

In a test Wayland session, open the GTK panel with a simulated backend to
inspect a translation without changing the host's network.

```bash
LANGUAGE=de_DE LANG=de_DE.UTF-8 python3 -B tests/network_gui_smoke.py
```
