# Troubleshooting

Use the shared checks below from a terminal inside the Hyprixe session as the
desktop user. For a login failure, use a text console and go to
[SDDM or restore failures](#sddm-or-restore-failures).

| Profile | Verification from the Hyprixe checkout |
| --- | --- |
| **Debian** | Run `./verify.sh --dependencies --session` inside Hyprixe to check the installed desktop and the running session. |
| **Fedora** | Run `./verify.sh --profile fedora --dependencies --session` inside Hyprixe. Check `getenforce` when troubleshooting permissions. |
| **NixOS** | Run `nix develop -c ./verify.sh --profile nixos` for the shared source and regression tests. Run `nix flake check` for module integration and use the shared commands below for the running session. |

Start with the first relevant failure. Save your work before logging out,
rebooting or applying display-manager changes.

## Session or missing Waybar

```bash
uwsm check is-active -v compositor-only
systemctl --user is-active graphical-session.target hyprixe-session.target
systemctl --user --failed
systemctl --user status waybar.service --no-pager
journalctl --user -b -u waybar.service --no-pager
```

If the graphical target is inactive, reconnect through **Hyprland (uwsm-managed)**.
UWSM starts the graphical target and its services. After fixing the problem with
the bar, restart the existing unit with `systemctl --user restart waybar.service`.

- **Debian** — Run `./verify.sh --waybar --session` to check the deployed
  configuration and running bar.
- **Fedora** — Confirm that the installed Waybar and Rofi pass the required
  capability checks, and that your compositor packages use a single source.
  [Fedora package setup](Fedora-Installation.md#review-the-package-sources)
- **NixOS** — Check the unit and journal above for configuration or startup
  errors. Apply fixes to the host or Home Manager configuration through the
  normal [NixOS activation](NixOS-Installation.md#build-activate-and-log-in).
  See the [installed-session diagnostics](../../profiles/nixos/README.md#installed-session-diagnostics).

## Configuration and shortcuts

```bash
hyprctl version
hyprctl configerrors
hyprctl -j binds
```

Empty or whitespace-only `configerrors` output indicates a clean parse. On
**Debian**, deploy changes from the checkout using the
[Debian installation procedure](Debian-Installation.md#install). On **NixOS**,
update Home Manager settings or the relevant local override using the
[profile's personal settings](../../profiles/nixos/README.md#personal-settings).
After deploying a Lua configuration change, run `hyprctl reload` and check for
errors again. Workspace shortcuts use physical number-row positions on AZERTY.
See [Keybindings](Keybindings) and the [version policy](Architecture#compatibility).

## Dynamic Theming

```bash
hyprixe-theme status
hyprixe-theme refresh
hyprixe-theme status
```

| Problem | Recovery |
| --- | --- |
| Cache missing/invalid/stale | `refresh` rebuilds it from persistent state |
| Image missing | Restore the source file or `apply` a valid image |
| Wallust missing/incompatible | **Debian** — Run a normal `./install.sh native`. **NixOS** — Rebuild and activate the host configuration with the packaged Hyprixe theme tools. |
| Uniform/pale image uses default colours | Extraction can lack enough colours; fallback is intentional |
| SDDM shows older colours/image | If greeter sync is enabled, retry `refresh` and inspect the next greeter launch. See [SDDM or restore failures](#sddm-or-restore-failures). |
| Persistent JSON corrupt | Preserve the file and error message for diagnosis before changing preferences. |

`refresh` preserves both the image selection and enabled preference. Use
`enable` only to request dynamic colours. Invalid requested images keep the old
theme; extraction failure uses Frosted Glass colours. See [Dynamic Theming](Dynamic-Theming).

## Wallpaper or login transition

```bash
systemctl --user status hyprixe-awww.service hyprixe-wallpaper.service --no-pager
journalctl --user -b -u hyprixe-awww.service -u hyprixe-wallpaper.service --no-pager
```

- **Debian** — Run `./verify.sh --session --diagnostics` for service timing and
  login diagnostics.
- **NixOS** — Check `hyprixe-theme status` and the user-unit journals above.
  For greeter events, check the system journal as described below.

Check the selected wallpaper, the theme state and the order of service events.
If you need to reapply the wallpaper, run
`systemctl --user restart hyprixe-wallpaper.service`. Review logs for personal
details before sharing them.

## Terminal, menus and Dolphin

| Symptom | Check |
| --- | --- |
| Kitty still opens Bash | Compare `getent passwd "$(id -un)"`, `$SHELL` and `ps -p $$ -o comm=`; reconnect after an account-shell change |
| Prompt/glyph errors | Check `zsh --version`, quiet startup, `fc-match 'Symbols Nerd Font Mono'` and installed assets |
| Rofi sidebar or clipboard fails | Check `command -v rofi`, its Wayland capabilities, and `hyprixe-clipboard.service` logs |
| Wlogout service absent | The transient `hyprixe-wlogout.service` exists only while its menu runs |
| Dolphin paint or blur is wrong | Open Dolphin with **SUPER + E** and use `type -a dolphin` to check which executable takes precedence. Close Dolphin before redeploying and reconnect after Qt environment changes. |

- **Debian** — Run `./verify.sh --dolphin --session` to check the installed
  Kvantum setup. Use the normal installer when packages or plugins are missing.
- **NixOS** — Check that the session uses the profile's wrapped Dolphin, which
  loads Kvantum and the packaged Qt plugins. Check for an existing user
  configuration taking precedence over the seeded settings and reactivate the
  Home Manager configuration when package changes are needed.
  See the [NixOS application settings](../../profiles/nixos/README.md#personal-settings).

See [Desktop](Desktop) for the shared layout and expected application behaviour.

## SDDM or restore failures

On Fedora, the optional theme and its sync receiver have separate
system backups. If SDDM already had administrator overrides, review the
effective configuration before deploying the theme. Use
`journalctl -b -u display-manager.service` for the greeter and
`journalctl -b -u hyprixe-sddm-sync.service` for the receiver. Check SELinux
denials with `sudo ausearch -m AVC,USER_AVC -ts recent` when audit tools
are available. Keep enforcing mode active. [Fedora recovery](Fedora-Installation.md#optional-sddm-theme)

If login fails, switch to a working text console.

| Profile | Diagnose an SDDM failure | Recover |
| --- | --- | --- |
| **Debian** | Run `sudo journalctl -b -u sddm --no-pager` and `./verify.sh --sddm`. For the managed greeter, check that the effective theme is `hyprixe-frosted`, the theme directory is `/usr/share/sddm/themes` and `[General] InputMethod=` is empty. Higher-priority local settings can override the installer snippets. | Use the [SDDM-only restore](Maintenance#restore) for a greeter failure or the full backup restore for a failed desktop deployment. If later edits block a restore, preserve them and inspect the chosen backup. |
| **NixOS** | On an SDDM host, run `sudo journalctl -b -u display-manager.service --no-pager`. Check the [host login method](NixOS-Installation.md#choose-the-login-method) and the optional Hyprixe greeter settings. If greeter sync is enabled, check `systemctl status hyprixe-sddm-sync.socket` and `sudo journalctl -b -u hyprixe-sddm-sync.service`. | Boot a known-good generation or use the [NixOS rollback procedure](NixOS-Installation.md#update-roll-back-and-uninstall) after a failed activation. The rollback covers the declarative configuration. User files and writable theme state are separate. |

For **Debian** package conflicts, check that runtime and development packages
come from compatible stable or backports versions. For **NixOS** activation
conflicts, inspect the host or Home Manager error and follow the
[file collision troubleshooting](NixOS-Installation.md#troubleshooting).
