# Fedora profile

The Fedora profile targets traditional Fedora Linux 45 on x86_64. It is
currently a preview. The [installation guide](../../docs/wiki/Fedora-Installation.md)
covers repository consent, deployment, recovery and hardware checks.

The profile selects Fedora RPMs, runs the shared runtime capability checks
and renders distribution-specific integration. It uses the file and SDDM
transaction engines in `common/` with Fedora ownership and SELinux checks. User changes and
unmanaged configuration require review before replacement. The shared
desktop, theme, panels and gettext catalogs come from `common/`.

## Dependency audit

Versions below are the x86_64 or noarch candidates inspected on 9 December
2026. **Fedora** means the official `fedora` and `updates` repositories. **COPR**
means the single optional `lionheartp/Hyprland` Fedora 45 x86_64 repository.
Versions record the audit. DNF resolves current signed RPMs and the
installer checks runtime capabilities.
[Fedora release metadata](https://download.fedoraproject.org/pub/fedora/linux/releases/45/Everything/x86_64/os/repodata/repomd.xml)
[Fedora updates metadata](https://download.fedoraproject.org/pub/fedora/linux/updates/45/Everything/x86_64/repodata/repomd.xml)
[COPR build results](https://download.copr.fedorainfracloud.org/results/lionheartp/Hyprland/fedora-45-x86_64/)

| Component | Fedora package or artifact | Audited version | Source and installation | Compatibility or limitation |
| --- | --- | --- | --- | --- |
| Hyprland | `hyprland`, `hyprland-uwsm` | 0.57.2-3.fc45 | COPR via DNF after consent | Eligible under the Hyprixe minimum of 0.55.2. The native Lua parser must accept the shared configuration. |
| Compositor dialogs | `hyprland-guiutils` | 0.2.2-4.fc45 | COPR via DNF | Supplies `hyprland-dialog` for native Hyprland prompts. |
| Session manager | `uwsm` | 0.27.2-1.fc45 | COPR via DNF | A visible UWSM-managed Hyprland session entry is required. |
| Lock and idle | `hyprlock`, `hypridle` | 0.9.8-1.fc45, 0.1.8-1.fc45 | COPR via DNF | Uses Fedora PAM and the UWSM session. |
| Desktop portals | `xdg-desktop-portal-hyprland`, `xdg-desktop-portal-gtk` | 1.5.0-3.fc45, 1.15.3-6.fc45 | COPR and Fedora respectively, via DNF | UWSM supplies the session environment. |
| Wallpaper daemon | `awww` | 0.12.1-1.fc45 | COPR via DNF; pinned upstream build available | Both `awww` and `awww-daemon` are required. |
| Palette generation | Wallust | 3.5.1 | Checksum-verified crates.io archive with locked dependencies | Reuses the existing Hyprixe build helper. |
| Status bar | `waybar` | 0.16.0-2.fc45 | Fedora via DNF; shared patched 0.12 build if needed | Required switches include Lua IPC, wlr/taskbar, the click drawer and the Hyprixe backlight behavior. |
| Launcher and projection | `rofi` | 2.1.2-1.fc45 | Fedora via DNF; shared patched 2.0.0 build if needed | Native Wayland, launcher actions, cover rendering and confirmation timer probes are required. |
| Calculator | `qalculate` | 5.11.0-3.fc45 | Fedora via DNF | Hyprixe's own Rofi script runs `qalc`. |
| Logout and notifications | `wlogout`, `SwayNotificationCenter` | 1.2.2-6.fc45, 0.12.6-1.fc45 | Fedora via DNF | Wlogout uses the existing SVG assets and GTK CSS. |
| Terminal and shell | `kitty`, `zsh` | 0.48.2-1.fc45, 5.9.2-3.fc45 | Fedora via DNF | The login shell remains under user control. |
| Zsh plugins | `zsh-autosuggestions`, `zsh-syntax-highlighting` | 0.7.1-5.fc45, 0.8.0-8.fc45 | Fedora via DNF | The profile renders Fedora plugin paths. |
| Prompt and symbols | Powerlevel10k and Nerd Fonts Symbols Only | v1.20.0, v3.4.0 | Existing pinned and checksum-verified assets | Prepared in the user staging directory. |
| File manager and previews | `dolphin`, `kio-extras`, `ffmpegthumbs`, `kdegraphics-thumbnailers`, `udisks2` | 26.08.3-1.fc45 for KDE components; 2.11.2-1.fc45 for UDisks | Fedora via DNF | Existing personal file manager settings take precedence. |
| Qt styling | `kvantum`, `qt6ct`, `qt6-qtwayland` | 1.1.6-2.fc45, 0.11-17.20250907git23a985f.fc45, 6.11.2-1.fc45 | Fedora via DNF | The Qt 6 plugin is checked under `/usr/lib64/qt6/plugins`. |
| Display manager | `sddm`, `sddm-x11`, `qt6-qtdeclarative`, `qt6-qtsvg`, `qt6-linguist` | 0.21.0-16.fc45 and Qt 6.11.2 | Optional Fedora RPMs via DNF | Existing greeters stay selectable. Dynamic synchronization needs session validation with SELinux enforcing. |
| GTK | `gtk3`, `gtk-layer-shell`, `librsvg2` | 3.24.52-7.fc45, 0.10.1-2.fc45, 2.63.4-1.fc45 | Fedora via DNF | Provides the GTK panels and SVG icon loader. |
| Python | `python3`, `python3-gobject`, `python3-pillow`, `python3-pulsectl` | 3.15.2-1.fc45, 3.58.1-6.fc45, 12.3.0-8.fc45, 24.12.0-8.fc45 | Fedora via DNF | The audio panel imports the native RPM's pulsectl from the system Python. |
| PulseAudio client library | `pulseaudio-libs` | 17.0-11.fc45 | Fedora via DNF | Provides libpulse and libpulse-simple for `hyprixe-audio`; the server is PipeWire. |
| Network | `NetworkManager`, `NetworkManager-libnm`, `NetworkManager-wifi`, `nm-connection-editor` | 1.58.1-3.fc45, editor 1.36.0-8.fc45 | Fedora via DNF | NetworkManager and Polkit retain their Fedora policies. |
| Bluetooth and audio | `bluez`, `pipewire`, `pipewire-pulseaudio`, `pipewire-alsa`, `wireplumber` | 5.88-1.fc45, 1.6.12-1.fc45, 0.5.19-1.fc45 | Fedora via DNF | Bluetooth hardware and profile changes require separate testing. |
| Session utilities | `dbus-tools`, `polkit`, `polkit-kde`, `libnotify`, `util-linux`, `xdg-user-dirs`, `xdg-utils` | D-Bus 1.16.4-2.fc45, Polkit 127-5.fc45, KDE agent 6.8.4-1.fc45, libnotify 0.8.9-1.fc45, util-linux 2.42.4-1.fc45 | Fedora via DNF | The agent uses Fedora's `/usr/libexec` path. |
| Shell verification | `util-linux-script` | 2.42.4-1.fc45 | Fedora via DNF | Runs the interactive Zsh and gitstatus check in a pseudo-terminal. |
| Clipboard and screenshots | `cliphist`, `wl-clipboard`, `grim`, `slurp` | 0.7.0-2.fc45, 2.3.0-2.fc45, 1.5.0-4.fc45, 1.5.0-7.fc45 | Fedora via DNF | Screen capture requires the Wayland protocols provided by the compositor. |
| Media keys | `playerctl`, `brightnessctl` | 2.4.1-13.fc45, 0.5.1-17.fc45 | Fedora via DNF | Hardware brightness controls depend on the target device. |
| Intl and text | `gettext`, `jetbrains-mono-fonts`, `fontawesome-7-free-fonts`, `fontconfig` | 1.0-5.fc45, 2.304-11.fc45, 7.3.1-1.fc45, 2.18.4-1.fc45 | Fedora via DNF | Gettext catalogs are compiled from the shared PO files. |
| Emoji glyphs | `google-noto-color-emoji-fonts` | 20260921-1.fc45 | Fedora via DNF | Covers existing Rofi prompt symbols on minimal systems. |
| SELinux tools | `libselinux-utils`, `policycoreutils` | 3.11-5.fc45, 3.11-2.fc45 | Fedora via DNF | Runtime enforcing check and optional SDDM file relabeling. |
| Desktop icons and cursor | `breeze-icon-theme`, `breeze-cursor-theme` | 6.32.0-1.fc45, 6.8.4-1.fc45 | Fedora via DNF | Uses the shared Breeze cursor configuration. |
| X11 applications | `xorg-x11-server-Xwayland` | 24.1.15-1.fc45 | Fedora via DNF | Also provides compatibility for legacy applications. |
| VMware guest | `open-vm-tools`, `open-vm-tools-desktop` | 13.1.10-2.fc45 | Optional Fedora RPMs via DNF | VMware mode uses the shared VMware settings. |

`packages/` contains the exact installer package sets, including small
general-purpose tools. The selected COPR serves one coherent Hyprland stack
and carries signed RPMs on both Fedora 44 and 45. The audit also found
Fedora 45 builds in `nett00n/hyprland` and `sdegler/hyprland`. Their package
selection and dependencies differ. Transactions use one compositor source
with the official Fedora repositories. Fedora 44 has metadata coverage
only and stays outside the installer target.

The audit verified the `hyprland` and `hyprland-uwsm` RPM signatures in an
isolated RPM database. The latter ships a launcher with
`Exec=uwsm start -e -D Hyprland hyprland.desktop`. The corresponding
upstream release is Hyprland `v0.57.2`, commit `11cbc6c`. A separate source
build would also need a compatible set of Hyprland libraries, the UWSM
session entry and the portal and lock components. The single RPM source
lets DNF resolve that stack as one package set. The profile leaves an
independently built stack under administrator control.
[Hyprland v0.57.2 release](https://github.com/hyprwm/Hyprland/releases/tag/v0.57.2)

## Validation scope

Fedora CI uses a container for RPM queries and source checks. The end-to-end
validation used a Fedora 45 Cloud QEMU/KVM guest with SELinux enforcing and
firewalld active. The guest enabled the reviewed COPR for the validation
and verified RPM signatures. SDDM authenticated a regular user and started
Hyprland under UWSM.

| Area | VM evidence |
| --- | --- |
| Session | Native Lua registry and shortcuts, Waybar, the Rofi launcher, window switcher, clipboard and calculator, screenshots, Wlogout and SwayNC. |
| Display and idle | Native mirror on two Hyprland outputs with 15-second rollback, Hyprlock PAM login, and Hypridle lock, DPMS off and resume. |
| Desktop and theming | Kitty, interactive Zsh, Dolphin with its loaded Kvantum style, Wallust colors, wallpaper application and an authorized SDDM palette and image snapshot. |
| Audio | Waybar click opens the native panel. The GTK meter visibly responds to a 440 Hz signal and releases its stream on close. The live PipeWire session applied HDA profile changes and rerouted a playback stream. |
| Network and Bluetooth | The native network panel used NetworkManager with the guest's Ethernet connection. The real Fedora BlueZ daemon discovered two kernel VHCI controllers and passed discovery ownership, adapter settings, trust and removal checks. |
| Internationalization | Native Rofi and audio surfaces rendered in English, French, Spanish and German inside the Hyprland session. |
| Maintenance | A signed DNF update and a managed Kitty file update passed. A reboot preserved the wallpaper and updated SDDM greeter. The desktop and theme were then restored to their pre-installation files. The restore check protected the Dolphin preferences written during testing, which were saved separately before restoring. |

Tested versions include Hyprland 0.57.2-3.fc45, UWSM 0.27.2-1.fc45,
Hyprlock 0.9.8-1.fc45, Hypridle 0.1.8-1.fc45, SDDM 0.21.0-16.fc45,
NetworkManager 1.58.1-3.fc45, BlueZ 5.88-1.fc45,
PipeWire 1.6.12-1.fc45, WirePlumber 0.5.19-1.fc45 and pulsectl
24.12.0-8.fc45. The installer used the shared patched Rofi and Waybar builds.

SELinux denied access to `/dev/vhci` when the disposable Bluetooth emulator
was started in the systemd manager's domain. The test then ran the emulator
as an administrator in the guest's interactive session, using the existing
SELinux policy. The installed Hyprixe and BlueZ services kept their normal
labels and permissions.

Physical checks remain for wireless networking, Bluetooth pairing and audio
codecs, microphone hardware, external displays, power management and
coexistence with an existing desktop login. See the [hardware validation
checklist](../../docs/wiki/Fedora-Installation.md#validation-and-hardware-checks).
