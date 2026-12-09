# Install on Fedora Linux

The preview targets **Fedora Linux 45 x86_64** with a traditional DNF/RPM
installation. Use a standard Fedora installation on real hardware or in a
VM. Fedora 44 was reviewed at repository metadata level. Atomic editions,
Rawhide and Fedora derivatives are outside the installer target.

## Requirements

- Fedora 45 with DNF, Python 3, sudo access for RPMs, and SELinux in enforcing
  mode. Run Hyprixe as your regular desktop user.
- A working Wayland graphics stack and a login method that can start the
  UWSM-managed Hyprland session.
- A compatible single-source Hyprland stack and compatible Waybar, Rofi and
  Wallust runtimes. See the [dependency audit](../../profiles/fedora/README.md#dependency-audit).

## Review the package sources

Fedora's official repositories supply most of the desktop. The Hyprland
Wiki lists the community COPR **lionheartp/Hyprland**. The audited Fedora 45
x86_64 chroot contains Hyprland and UWSM, Hyprlock, Hypridle, the Hyprland
portal and awww. The COPR signing key observed in the audit was
`97E2 3476 C896 3513 5407 C7D5 E9BA 4134 2C4B 2995`. Review the project,
its dependencies and the key DNF presents before granting consent.
[Hyprland installation sources](https://wiki.hypr.land/getting-started/installation/)
[COPR project](https://copr.fedorainfracloud.org/coprs/lionheartp/Hyprland/)
[COPR build results](https://download.copr.fedorainfracloud.org/results/lionheartp/Hyprland/fedora-45-x86_64/)

If you approve that source, enable it explicitly.

```bash
sudo dnf copr enable lionheartp/Hyprland fedora-45-x86_64
```

On minimal installations, install the official `dnf5-plugins` package if
the `copr` command is unavailable.

RPM signature checks remain enabled. With `--with-copr`, Hyprixe resolves
packages against the official Fedora repositories and this one COPR. If
another compositor stack is already installed, review its installed
packages and provenance before choosing a source. The root entrypoint
never enables a COPR itself.

The local build option uses the same pinned runtime sources and patches as
the Debian installer. It stages the output under your account. Waybar and
Rofi must pass feature probes even if their version numbers look suitable.
Use a reviewed, independently installed compositor with `--no-packages` if
you manage your own RPM sources.

## Install

From the Hyprixe checkout, preview the package and home-file changes,
then choose the appropriate invocation.

```bash
./install.sh native --dry-run --with-copr --build-runtime
./install.sh native --with-copr --build-runtime
./install.sh vmware --with-copr --build-runtime
```

`native` also applies to QEMU and other VMs without VMware-specific
rendering settings. `--build-runtime` builds missing Wallust, Rofi, Waybar
or awww capabilities. If compatible binaries are already installed, reuse
them by omitting the build flag. The installer uses DNF package
transactions for dependencies and leaves the rest of the system upgrade
schedule to Fedora.

The installer checks existing paths before deployment and reports
conflicting unmanaged files. Copy them to a safe location before retrying,
or use a fresh desktop account. Existing personal Zsh, MIME, Qt and
Hyprland user settings take precedence over the supplied defaults. The
installer initializes a fresh Hyprland keyboard configuration from
`XKB_DEFAULT_*` or the host's X11 keyboard settings when available.

Choose **Hyprland (uwsm-managed)** at login. With a console login and an
installed compositor entry, start via `uwsm start -- hyprland.desktop`.
UWSM establishes the session user services and environment, including
the existing session locale. Zsh and the prepared prompt are available
with `zsh` from the terminal. Use Fedora's normal account settings if you
want Zsh as your login shell.

## Optional SDDM theme

Fedora supplies SDDM with a Qt 6 greeter and an X11 greeter option. Pass
`--sddm` to install the Frosted Glass theme and the authorized socket for
wallpaper and palette synchronization. The theme can also be added to a
working profile with `./install.sh native --no-packages --sddm` after the
SDDM RPMs are installed.

The option changes the theme for SDDM and leaves your chosen display
manager in place. Keep working login entries for GNOME, Plasma and other
desktops. If you choose to switch display managers, do so through Fedora's
systemd configuration from a console after saving your work. For recovery,
use a text VT, restore the SDDM backup if needed, and reselect your
previous display manager. Fedora's normal SELinux and firewalld settings
continue to apply.

The home and SDDM deployments are separate transactions. If the optional
system theme step fails, the home deployment remains available and can be
restored separately.

## Update and restore

```bash
./install.sh native --update --with-copr --build-runtime
./install.sh native --reinstall --no-packages
./uninstall.sh --list
./uninstall.sh --backup BACKUP_ID --dry-run
./uninstall.sh --backup BACKUP_ID
./uninstall.sh --all
./uninstall.sh --sddm-only --list
./uninstall.sh --sddm-only --backup SDDM_BACKUP_ID
```

`--update` upgrades the explicitly selected RPMs and updates unchanged
managed files. `--reinstall` can also repopulate missing managed files.
Add `--build-runtime` with package installation enabled to rebuild a
missing patched runtime, for example after removing the user-installed
Rofi binary.
The deployment uses `$XDG_STATE_HOME/hyprixe/backups` or
`~/.local/state/hyprixe/backups`. Restoration checks file digests and keeps
original modes. Review and save your edits if it reports a conflict.
`--all` rolls back Fedora transactions in reverse order. RPMs, existing
desktop environments and writable wallpaper/theme state stay installed.
The SDDM transaction uses separate root-owned backups.

## Validation and hardware checks

```bash
./verify.sh --profile fedora
./verify.sh --profile fedora --dependencies
./verify.sh --profile fedora --dependencies --session
./verify.sh --profile fedora --sddm
```

The [Fedora profile audit](../../profiles/fedora/README.md#validation-scope)
records the tested versions and checks from a real Hyprland session started
by SDDM in the Fedora 45 QEMU/KVM guest.

### Fedora screenshots

The captures show the installed Hyprixe session and greeter in that VM.

- [Hyprland desktop](../screenshots/fedora-hyprixe-desktop.png)
- [SDDM Frosted Glass greeter](../screenshots/fedora-hyprixe-sddm.png)
- [SDDM with the synchronized wallpaper and palette after reboot](../screenshots/fedora-hyprixe-sddm-dynamic.png)
- [Audio meter with a test tone](../screenshots/fedora-hyprixe-audio-meter.png)
- [Display projection confirmation](../screenshots/fedora-hyprixe-projection.png)

For a physical test, install from a fresh Fedora 45 account first. Check
that the original login sessions still work. In the UWSM session, exercise
Waybar, launcher search, clipboard, calculator and projection. Test an
external output and rollback for an unconfirmed display change. Test
Wi-Fi and profile edits with NetworkManager, Bluetooth discovery and
pairing, and the shared audio controls. Verify microphone
metering with other recording apps closed. Change the wallpaper, check
the palette and notifications, lock and unlock, then sign in again after
a reboot. Repeat the principal UI checks in English, French, Spanish and
German. Finally, preview and restore an update. Use `getenforce` and the
system and user journals to check permission failures with enforcing
mode active.
