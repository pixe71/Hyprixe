# Architecture

Hyprixe has one shared desktop Core, two supported platform integrations
and a Fedora preview.
Debian 13 offers native and VMware installation modes. NixOS 26.05 uses
Home Manager release-26.05 on `x86_64-linux`. The Fedora profile targets
traditional Fedora 45 on x86_64. One Hyprixe release covers the
whole repository.

```text
common/             desktop behaviour, theme engine, shell and shared assets
profiles/debian/    APT/build, deployment, system integration and platform adapters
profiles/fedora/    DNF/RPM selection, guarded deployment and Fedora adapters
profiles/nixos/     Flake modules, packages and integration tests
scripts/            shared source mappings, verification and test runner
tests/              isolated Core/platform regressions and frozen fixtures
docs/wiki/          canonical documentation
docs/               screenshots, licenses and machine-readable audit evidence
```

> A shared Hyprixe component must have exactly one canonical source under `common/`. Profiles define platform integration, not duplicated desktop configuration.

## Ownership

| Core | Platform integration |
| --- | --- |
| Desktop layout, colours, bindings, runtime helpers | Package names and installation methods |
| UWSM lifecycle and shared user-service behaviour | Vendor service/authentication adapters |
| Wallpaper state, semantic palette and user-component imports | SDDM receiver deployment and authorization |
| Shared greeter QML and fallback assets | System paths, Debian and Fedora backups, and NixOS generations |

Edit shared behaviour once; do not copy it into profiles. Identical profile
copies and undeclared shadowing fail verification. Real platform divergence
needs an explicit declared integration/override.

## Deployment and session

On Debian and Fedora, `scripts/source_layout.py` maps canonical sources to
HOME/XDG paths. The file transactions, Dolphin settings, Zsh runtime checks
and pinned build recipes live in `common/tools/`. The SDDM theme transaction
engine lives in `common/sddm/`. Debian binds its login-shell migration and
linked SDDM backups to the shared transaction engine. Fedora provides RPM
selection, ownership checks for pre-existing files, and SELinux labeling
for its separate SDDM transaction. Both profiles retain the existing backup
formats.

NixOS and Home Manager consume the same desktop sources through Flake
generations. The per-user theme cache and preferences stay writable.

The shared session contract is:

```text
SDDM → Hyprland (uwsm-managed) → graphical-session.target → Hyprixe services
```

UWSM owns environment/application scopes; profiles implement the platform pieces.
The profiles reuse the authenticated SDDM sync transport.
See [Dynamic Theming](Dynamic-Theming) for the theme engine and the
[NixOS guide](NixOS-Installation.md#choose-the-login-method) for greeter settings.

## Compatibility

The minimum is **Hyprland 0.55.2**, excluding prereleases of that minimum.
Reference release numbers are **0.55.2 and 0.56.2**. Other eligible versions get
a provisional warning, not an arbitrary upper-version rejection. Unrecognizable
versions or missing required APIs/configuration remain failures.

The version policy is defined in `scripts/hyprland_version.py`. See the
[NixOS validation scope](NixOS-Installation.md#validation-and-limitations)
for the pinned stack, SDDM X11 and hardware testing.

## Contributing and evidence

Run `./verify.sh` for the Core and Debian regressions. On NixOS,
`nix develop -c ./verify.sh --profile nixos` runs the Core checks and
`nix flake check` runs the module integration. Live diagnostics require an
active desktop. `./verify.sh --profile fedora` runs the Core checks and the
Fedora transaction tests. Frozen deployment/restore fixtures protect the Debian
contract.

Machine-readable historical inventories remain under `docs/`; old narrative
audit/change/test logs remain available in Git history rather than current guides.
They are not proof that today's installed session passed. Preserve upstream
notices and review [assets](Assets) when changing bundled media.
