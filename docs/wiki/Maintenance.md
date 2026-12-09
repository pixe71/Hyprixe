# Update, verify and restore

Use the procedures for your installed profile. Run verification from the
Hyprixe checkout as the desktop user. On NixOS, run deployment commands
from the host's Flake directory.

## Update

### Update on Debian

Preserve local edits before updating the checkout. Close Dolphin and finish
any file transfers before running the installer.

```bash
git status --short
git pull --ff-only
./install.sh native
```

Use `vmware` on the VMware profile. `--no-packages` reuses prepared binaries,
dependencies and assets. Use a normal install when any are missing. Re-running
the installer backs up changed managed files and skips identical files. Debian
package upgrades are a separate operation. [Debian installation](Debian-Installation.md#install)

### Update on Fedora

Save your local changes, close Dolphin, and update your checkout. Preview
the managed-file changes before applying them.

```bash
./install.sh native --update --dry-run --with-copr --build-runtime
./install.sh native --update --with-copr --build-runtime
```

Use the same hardware mode and repository choice as the original
installation. `--update` limits DNF upgrades to the selected package sets
and their dependencies. `--no-packages` reapplies the managed desktop using
the installed runtime. [Fedora package and restore guide](Fedora-Installation.md#update-and-restore)

### Update on NixOS

Save the host configuration and `flake.lock` together before updating. For a
pinned tag or revision, change the input reference to the version you want.
From the host's Flake directory, replace `desktop` with the host's key under
`nixosConfigurations` and use the actual Hyprixe input name if it differs.
Refresh the input.

```bash
target=desktop
nix flake update hyprixe --flake "path:$PWD"
```

Review the changes to `flake.lock`, then build the new generation.

```bash
nix build --no-link "path:$PWD#nixosConfigurations.$target.config.system.build.toplevel"
```

Save your work, then test the generation from a working text console. Set
`target` again if you changed shells. The test activates the configuration
for the running system and keeps the existing boot default.

```bash
sudo nixos-rebuild test --flake "path:$PWD#$target"
```

Verify login through **Hyprland (uwsm-managed)** and check the desktop changes.
Then make the generation persistent with
`sudo nixos-rebuild switch --flake "path:$PWD#$target"`.
See the [NixOS update and rollback procedure](NixOS-Installation.md#update-roll-back-and-uninstall)
for local inputs and pinned revisions.

## Activate changes

These steps apply after deploying on Debian or activating the host generation
on NixOS.

| Change | Activation after deployment |
| --- | --- |
| Lua settings/bindings | `hyprctl reload`, then `hyprctl configerrors` |
| Rofi / Wlogout | Reopen the menu |
| Waybar | Run `systemctl --user restart waybar.service` |
| Kitty / Zsh / prompt | Open a new terminal; reconnect after account-shell changes |
| Dolphin paint | Close, deploy, reopen |
| Hypridle config | Restart `hypridle.service` |
| Session environment / user units | Full logout/login |
| SDDM / greeter settings | Save work before deployment. On Debian, reboot after applying the change. On NixOS, log out or reboot if SDDM still uses the previous greeter configuration. |

Dynamic wallpaper commands already orchestrate their own colour reloads.

## Component updates

### Component updates on Debian

Use the scoped installer for Waybar and Dolphin. Close Dolphin before updating
its configuration.

```bash
./install.sh native --waybar-only --no-packages
systemctl --user restart waybar.service
./verify.sh --waybar --session

./install.sh native --dolphin-only
./verify.sh --dolphin
```

Use the legacy interface-restoration flags only when restoring a compatible
Dolphin backup.

### Component updates on NixOS

Apply Waybar or Dolphin package and managed configuration changes through the
[host generation](#update-on-nixos). Restart Waybar with
`systemctl --user restart waybar.service` once the generation is active, or
log in again if the session environment changed. For Dolphin, close open
windows before activation, then reopen it with **SUPER + E**. Home Manager
seeds missing Dolphin and Kvantum settings and keeps existing files. Review
writable [Dolphin settings](../../profiles/nixos/README.md#personal-settings)
if a local setting takes precedence.

## Verify

### Verify on Debian

```bash
./verify.sh                              # sources and isolated regressions
./verify.sh --dependencies               # also require the deployed runtime
./verify.sh --dependencies --session     # inside the Hyprland/UWSM desktop
```

A clean run ends with `RESULT: 0 failed check(s)`. `SKIPPED` means a check did
not run; it is not proof of visual or hardware success. Missing required runtime
under `--dependencies` is a failure. Source tests isolate HOME/XDG and test
configuration, deployment, theme generation, rollback, locking and restore.

Additional options include `--sddm`, `--waybar`, `--dolphin`, `--session --diagnostics` and
`--profile debian`. Use `./verify.sh --help` to check which options can be
combined, and run the full suite after a scoped check for wider coverage.

### Verify on Fedora

```bash
./verify.sh --profile fedora
./verify.sh --profile fedora --dependencies --session
```

Use the session command inside UWSM. Add `--sddm` if you installed the
optional greeter theme. [Fedora validation guide](Fedora-Installation.md#validation-and-hardware-checks)

### Verify on NixOS

From the Hyprixe checkout, run the Core suite and the module integration checks.

```bash
nix develop -c ./verify.sh --profile nixos
nix flake check
```

Inside the installed Hyprixe session, check the compositor, wallpaper state
and user services directly.

```bash
hyprctl configerrors -j
hyprixe-theme status
systemctl --user --failed
journalctl --user -b -u hyprixe-wallpaper.service -u waybar.service --no-pager
```

See the [NixOS profile checks](../../profiles/nixos/README.md#checks)
for integration test and session diagnostics details.

**Both profiles** — On hardware, test menus, real shortcuts, PAM unlock, audio,
idle and resume, monitor changes, logout and reboot. Inspect the visual result
during those tests.

## Restore

### Restore on Debian

Use the backup created by the Debian installer. List the recorded backups and
preview the selected restore before applying it.

```bash
./uninstall.sh --list
./uninstall.sh --backup=BACKUP_ID --dry-run
./uninstall.sh --backup=BACKUP_ID
```

Backups are under `${XDG_STATE_HOME:-$HOME/.local/state}/hyprixe/backups/`.
Without an ID, the latest unrestored transaction is selected. Restore replaces
recorded managed files, removes newly introduced ones and preserves unrelated
files. Later edits or corrupt backups block restoration; preserve edits and
resolve conflicts rather than forcing an overwrite. Restore transactions in
reverse order. Linked SDDM and account-shell changes are included where recorded.

Packages/backports are not uninstalled. Mutable theme cache/preferences and
inert SDDM snapshots are retained; global XDG directories are never erased.
Reconnect/reboot after restoring session, shell or greeter settings.

From a working TTY, a separate greeter restore is available:

```bash
./uninstall.sh --sddm-only --list
./uninstall.sh --sddm-only --backup=SYSTEM_BACKUP_ID --dry-run
./uninstall.sh --sddm-only --backup=SYSTEM_BACKUP_ID
```

System backup IDs under `/var/lib/hyprixe/sddm/backups/` differ from user IDs.
Review linked transactions before mixing SDDM-only and full restores.

For legacy Dolphin backups only, `--save-dolphin-changes` preserves changed
Dolphin files before restoring their originals. A separate one-time interface
rollback uses `--dolphin-only --restore-dolphin-interface --interface-backup=ID`.
Preview and inspect the chosen backup first; neither option permits overwriting
unrelated edited applications.

### Restore on Fedora

```bash
./uninstall.sh --list
./uninstall.sh --backup BACKUP_ID --dry-run
./uninstall.sh --backup BACKUP_ID
```

Use `--all` to restore completed Fedora transactions from newest to oldest.
Save any edits reported as conflicts before restoring. The optional greeter
uses the separate `--sddm-only` backup list. [Fedora recovery guide](Fedora-Installation.md#update-and-restore)

### Restore on NixOS

If a temporary test fails, reboot into the last known-good boot generation.
For a persistent activation, select a known-good generation from the boot
menu or run the following from a working console if the previous generation
is the one you want.

```bash
sudo nixos-rebuild switch --rollback
```

The rollback restores the system configuration and its Home Manager generation.
Restore the matching host sources and `flake.lock` before rebuilding. Recover
personal files and writable theme preferences from their own backups.

To undo only greeter changes, restore the host's SDDM settings and the Hyprixe
SDDM or sync options you previously used, then rebuild and activate the
corrected configuration. If the greeter blocks login, use a text console
or boot a working generation first. [NixOS rollback guide](NixOS-Installation.md#update-roll-back-and-uninstall)
