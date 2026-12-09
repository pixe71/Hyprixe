# Install Hyprixe on NixOS

Hyprixe brings its Frosted Glass desktop to an existing NixOS installation.
The supported configuration is NixOS **26.05** with Home Manager
**release-26.05**, integrated into NixOS on **`x86_64-linux`**. The desktop uses
Hyprland under UWSM. SDDM is optional. Its **X11 greeter** is the validated
graphical login configuration.

The default wallpaper's redistribution terms are still unresolved. Follow
the [asset release checklist](Assets.md#evidence-and-release-checklist)
before public redistribution.

Use an existing local account and a working NixOS generation. Keep access to
a text console and the earlier generation. If Flake commands are unavailable,
enable them through your host's normal configuration workflow with
`nix.settings.experimental-features = [ "nix-command" "flakes" ];`, keeping
any other features your configuration already needs.
Keep the host's hardware modules, boot settings, account, shell and
`system.stateVersion`. Preserve any existing `home.stateVersion`.

## With an existing Flake

Once the v1.3.0 tag is available on GitHub, add this input in the host's
`flake.nix`.

```nix
inputs.hyprixe.url = "github:pixe71/Hyprixe?ref=v1.3.0";
```

To use an unpublished revision, point the input at a complete local copy
including `flake.nix`, `flake.lock`, `profiles/nixos/` and `common/`. Replace
the example with the absolute Linux path. An explicit `path:` includes files
that Git-based Flake references can exclude.

```nix
inputs.hyprixe.url = "path:/absolute/path/to/Hyprixe";
```

The examples use the dependency pair from Hyprixe's lock. The
[update guide](#update-roll-back-and-uninstall) explains how to change the
input reference.

Open the host's existing `nixpkgs.lib.nixosSystem` definition. Add `hyprixe`
to its `outputs` arguments if necessary. Add these module entries to its
existing `modules` list. Replace `alex` with a real account already declared
by the host. Retain any existing Home Manager imports for the account.

```nix
hyprixe.nixosModules.default
{
  programs.hyprixe.enable = true;

  home-manager.users.alex = {
    imports = [ hyprixe.homeManagerModules.default ];
    programs.hyprixe.enable = true;
  };
}
```

If the host lacks integrated Home Manager, add the input and import
`home-manager.nixosModules.home-manager` once in the same list. Specify
`home.stateVersion = "26.05";` for the new Home Manager configuration.
With existing Home Manager, keep its import and state version. Use a single
Nixpkgs and Home Manager release pair. The tested pairing is reproduced by
making the host inputs follow `hyprixe/nixpkgs` and `hyprixe/home-manager`,
as shown below. Replace existing input URL definitions if you switch to
`follows`, and review the effect on the rest of your host first. A host that
keeps its own pins should use the compatible 26.05 releases and validate its
build before activation. [Home Manager Flake integration](https://nix-community.github.io/home-manager/nix-flakes.html)

## With a traditional `configuration.nix`

Add a small `flake.nix` next to your existing `configuration.nix`. This wraps
your existing modules with pinned inputs. It works with the host's existing
`hardware-configuration.nix` import and does not rebuild the directory
layout. The first build uses the Flake's pinned Nixpkgs rather than the
system channel. Review that change before activating. Keep the original
configuration and a bootable generation available as a recovery path.

In this complete example, change the source path and account. `desktop` is
the key used to select the NixOS configuration. Keep the host's platform
definition in its existing modules. Use your existing Home Manager state
version if the account already has one.

```nix
{
  inputs = {
    hyprixe.url = "path:/absolute/path/to/Hyprixe";
    nixpkgs.follows = "hyprixe/nixpkgs";
    home-manager.follows = "hyprixe/home-manager";
  };

  outputs = { nixpkgs, home-manager, hyprixe, ... }: {
    nixosConfigurations.desktop = nixpkgs.lib.nixosSystem {
      modules = [
        ./configuration.nix
        home-manager.nixosModules.home-manager
        hyprixe.nixosModules.default
        {
          home-manager.useGlobalPkgs = true;
          programs.hyprixe.enable = true;
          home-manager.users.alex = {
            imports = [ hyprixe.homeManagerModules.default ];
            home.stateVersion = "26.05";
            programs.hyprixe.enable = true;
          };
        }
      ];
    };
  };
}
```

Move any channel-based Home Manager `<home-manager/nixos>` import out of the
trial configuration so only the pinned module is imported. Other legacy
`<...>` channel imports and absolute paths outside the Flake tree must be
adapted to explicit inputs or paths available during pure evaluation. Leave
hardware and boot declarations with the host. This procedure uses Flakes
for evaluation and rebuild. The validation fixture starts from a plain
[`configuration.nix`](../../profiles/nixos/tests/external/configuration.nix)
and adds the public modules in an external wrapper. [NixOS rebuild locations](https://wiki.nixos.org/wiki/Nixos-rebuild)

## Choose the login method

Enabling the Hyprixe desktop supplies Hyprland and UWSM. The host selects the
login method. In a display manager that offers the Wayland session, choose
**Hyprland (uwsm-managed)**. From a local text-console login, UWSM can start
the same compositor with `uwsm start -e -D Hyprland hyprland.desktop`.
Use this command as the account that will run the desktop.
[UWSM launch reference](https://github.com/Vladimir-csp/uwsm#usage)

See [validation and limitations](#validation-and-limitations) for the scope
of testing with and without SDDM.

If you choose the tested SDDM setup, add this system module entry. Merge it
with the host's existing display-manager configuration.

```nix
{
  services.xserver.enable = true;
  services.displayManager.sddm.enable = true;
  services.displayManager.sddm.wayland.enable = false;
  services.displayManager.defaultSession = "hyprland-uwsm";
  programs.hyprixe.sddm.enable = true;
  programs.hyprixe.sddm.sync.enable = false;
}
```

The greeter starts with the packaged wallpaper and palette. To share the
desktop wallpaper and colors with SDDM, set the following system options
after the static greeter is working. Replace `alex` with a declared local
normal account that is authorized to publish.

```nix
programs.hyprixe.sddm.sync = {
  enable = true;
  users = [ "alex" ];
};
```

Changes take effect the next time the greeter starts. The last valid snapshot
from an authorized account is shared by the greeter. It includes a QML
fragment generated by the receiver. Review the
[greeter trust boundary](../../profiles/nixos/README.md#publishing-the-shared-greeter-snapshot)
before enrolling accounts.

## Build, activate and log in

Review existing files in your home directory before activating. Home Manager
reports collisions with files already owned by you or another configuration.
Read the error, save your originals and decide which module should own each
file before retrying. See the [GTK file recovery steps](#home-manager-gtk-file-collisions).
The [profile reference](../../profiles/nixos/README.md#session-and-existing-files)
lists competing program definitions. Hyprixe can be enabled for one or more
already-declared accounts. Add the user module and its enable option to each
chosen account.

From the host Flake directory, set `target` to the key of your host under
`nixosConfigurations`. These commands lock and build without activation.
Use a Flake directory that contains the configuration sources only.

```sh
target=desktop
nix flake lock "path:$PWD"
nix build --no-link "path:$PWD#nixosConfigurations.$target.config.system.build.toplevel"
```

Save your work and use a verified text console for the first activation.
`test` changes the running system and can affect the display manager. It
leaves the boot default in place.

```sh
sudo nixos-rebuild test --flake "path:$PWD#$target"
```

Log in to the UWSM session. Try **Super+Return** for Kitty, **Super+Space**
for Rofi and `hyprixe-theme status` for the wallpaper and palette. Use
`hyprixe-theme apply /path/to/image.jpg` to select a wallpaper. Review the
[profile's settings](../../profiles/nixos/README.md#personal-settings) and
[theme commands](../../profiles/nixos/README.md#dynamic-wallpaper-theming).

To change the default desktop keyboard layout, copy the Core's
[`user_settings.lua`](../../common/config/hypr/UserConfigs/user_settings.lua)
into your own configuration and change `kb_layout`. Add this entry in a
Home Manager module for that account.

```nix
{ lib, ... }:
{
  xdg.configFile."hypr/UserConfigs/user_settings.lua".source = lib.mkForce ./user_settings.lua;
}
```

Configure the greeter keyboard using your host settings.

After confirming login and recovery, `sudo nixos-rebuild switch --flake
"path:$PWD#$target"` activates the configuration and makes it the boot
default using the host's existing boot configuration. [NixOS manual on configuration changes](https://nixos.org/manual/nixos/stable/#sec-changing-config)

## Update, roll back and uninstall

Save the host sources and `flake.lock` together. After a supported revision
is published, choose a fixed commit or a branch that contains the profile.

| Source | Input URL | How it updates |
| --- | --- | --- |
| Release tag | `github:pixe71/Hyprixe?ref=v1.3.0` | Choose a newer published tag in the host Flake, then refresh the lock. |
| Fixed Git commit | `github:pixe71/Hyprixe?rev=FULL_COMMIT_SHA` | Replace `FULL_COMMIT_SHA` with the full SHA you want, then refresh the lock. A fixed revision stays the same on subsequent updates. |
| Branch | `github:pixe71/Hyprixe?ref=main` | The lock records a specific commit. An explicit refresh resolves the branch again. Use `main` once it contains the supported profile. |
| Local source | `path:/absolute/path/to/Hyprixe` | Update the complete local source or change the path, then refresh the lock. |

From the host's Flake directory, refresh just the Hyprixe input and review
changes to inputs that follow Hyprixe. Build and test before activating.
[Nix Flake update reference](https://nix.dev/manual/nix/stable/command-ref/new-cli/nix3-flake-update.html)

```sh
nix flake update hyprixe --flake "path:$PWD"
```

- If a temporary test fails, select the previously recorded working boot
  generation when you reboot. If you already made a new generation persistent,
  `sudo nixos-rebuild switch --rollback` can restore the previous generation.
  Keep a verified console or recovery environment available. Restore the
  matching host sources and lock before your next build. Personal files and
  writable theme state are separate from the system rollback.
- To remove Hyprixe, disable it for each Home Manager account and at system
  scope. Disable `programs.hyprixe.sddm.sync.enable` and
  `programs.hyprixe.sddm.enable` if used, and restore any host session override
  added for Hyprixe. Make sure the host has a usable session or text
  login. Build and activate this configuration, then start a fresh login.
  Hyprixe's declarative files and units are removed from the active
  generation. User themes, preferences and snapshots remain. You can remove
  the module imports and input in a subsequent configuration change.

## Validation and limitations

| Environment | Evidence |
| --- | --- |
| NixOS 26.05 `x86_64-linux`, graphical VM | Installation from an external Flake, Home Manager generations, Hyprland under UWSM, SDDM X11 with static and dynamic themes, login and logout, rollback, and the desktop application regressions. |
| NixOS 26.05, physical installation | Confirmed desktop installation and use, Flake input updates, Breeze 24 px, Kitty tiling, and the 285-test Core suite. |
| Debian 13 | Core and Debian backend regression suites, including the 16 historical deployment scenarios. |

The no-SDDM configuration is evaluated and built. Text-console login,
alternative display managers, the SDDM Wayland greeter, simultaneous graphical
sessions, other NixOS releases and other architectures are outside the
graphically validated scope. VM backlight and idle checks use fixtures.
Brightness, suspension and peripherals depend on the host's hardware.
Dolphin's embedded Konsole panel is omitted after a crash in the VM.

## Verification commands

Run the source and integration checks from the Hyprixe checkout.

```sh
nix develop -c ./verify.sh --profile nixos  # Shared source and Core regressions
nix flake check                           # NixOS and Home Manager integration
```

For live diagnostics, run `hyprctl configerrors -j`, `hyprixe-theme status`
and `systemctl --user --failed` from an active Hyprixe session. See the
[installed-session diagnostics](../../profiles/nixos/README.md#installed-session-diagnostics)
for the UWSM and greeter journals.

## Troubleshooting

### Home Manager GTK file collisions

Hyprixe enables Home Manager's GTK settings by default to apply the cursor
theme. Activation can stop if any of these paths already contains a file
that Home Manager does not manage:

- `~/.gtkrc-2.0`
- `~/.config/gtk-3.0/settings.ini`
- `~/.config/gtk-4.0/settings.ini`

Read `journalctl -b -u home-manager-ACCOUNT.service --no-pager`, replacing
`ACCOUNT` with the affected user's name. Use the actual config directory if
the account has a custom `XDG_CONFIG_HOME`. As that user, move only the
reported unmanaged files to a new backup directory outside the managed
paths. This example moves all three when all three are reported. Omit the
`mv` lines for files that are already managed or absent.

```sh
(
  set -e
  config_home=${XDG_CONFIG_HOME:-"$HOME/.config"}
  backup=$(mktemp -d "$HOME/hyprixe-gtk-backup.XXXXXXXX")
  printf 'Saving GTK files in %s\n' "$backup"
  mv -- "$HOME/.gtkrc-2.0" "$backup/.gtkrc-2.0"
  mv -- "$config_home/gtk-3.0/settings.ini" "$backup/gtk3-settings.ini"
  mv -- "$config_home/gtk-4.0/settings.ini" "$backup/gtk4-settings.ini"
)
```

Copy preferences you want to keep into the account's Home Manager `gtk`
options, then rerun the [NixOS activation](#build-activate-and-log-in).
Keep the backup. Home Manager recognizes and updates its own links on normal
generation changes. A file recreated at one of these paths by another tool,
or a newly managed destination, can cause a new conflict.
[Home Manager target check at the locked revision](https://github.com/nix-community/home-manager/blob/5643e73425b85ac359ba2aaf83deae8ce1cd7968/modules/files/check-link-targets.sh)

### Other failures

- **Source verification reports missing Pillow or jq**. Run
  `nix develop -c ./verify.sh --profile nixos` from the Hyprixe checkout.
  The dev shell supplies the test dependencies. See the
  [verification commands](../../profiles/nixos/README.md#checks) for module
  integration tests and diagnostics inside an installed session.
- **Evaluation fails**. Check the host and Home Manager error messages for
  duplicate modules and SDDM options. Run `nix flake show "path:$PWD"` to
  confirm the selected host key and that local source files are included.
- **Home Manager reports another existing file**. Preserve the original and
  review which module owns the destination before retrying.
- **Login fails**. From a text console, check `journalctl -b -u
  display-manager.service` if using SDDM. Select the UWSM entry. In a running
  session, run `hyprctl configerrors -j` and `systemctl --user --failed`.
- **Wallpaper or colours do not update**. Check `hyprixe-theme status` and
  `journalctl --user -b -u hyprixe-wallpaper.service -u waybar.service`.
  Repair the selected image or cache. If panels started with fallback CSS,
  restart `waybar.service` and `swaync.service` in the user manager.
