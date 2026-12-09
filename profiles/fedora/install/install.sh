#!/usr/bin/env bash
set -euo pipefail
repo=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/../../.." && pwd -P)
backend="$repo/profiles/fedora/install"
export HYPRIXE_I18N_SOURCE="$repo/common/local/bin/hyprixe-i18n"
# shellcheck source=/dev/null
source "$repo/common/config/hypr/scripts/i18n.sh"
export PATH="$HOME/.local/bin:$PATH"

mode=native
packages=true
preview=false
update=false
repair=false
copr=false
sddm=false
build_runtime=false
usage() {
    hx 'Usage: {command} [native|vmware] [--dry-run] [--update | --reinstall] [--no-packages] [--with-copr] [--build-runtime] [--sddm]' \
        "command=${HYPRIXE_ENTRYPOINT:-./install.sh}"
}
for arg in "$@"; do
    case "$arg" in
        native|vmware) mode=$arg ;;
        --no-packages) packages=false ;;
        --dry-run) preview=true ;;
        --update) update=true ;;
        --reinstall) repair=true ;;
        --with-copr) copr=true ;;
        --build-runtime) build_runtime=true ;;
        --sddm) sddm=true ;;
        --help|-h) usage; exit 0 ;;
        *) usage >&2; exit 2 ;;
    esac
done
if $update && $repair || ! $packages && $build_runtime; then
    usage >&2
    exit 2
fi
command -v python3 >/dev/null || { hx 'ERROR: python3 is required.' >&2; exit 1; }
python3 "$backend/fedora_deploy.py" platform

read_packages() { sed -e 's/#.*//' -e '/^[[:space:]]*$/d' "$1"; }
package_dir="$repo/profiles/fedora/packages"
external_repo='copr:copr.fedorainfracloud.org:lionheartp:Hyprland'
mapfile -t official < <(read_packages "$package_dir/runtime.txt")
mapfile -t sound < <(read_packages "$package_dir/audio.txt")
official+=("${sound[@]}")
mapfile -t compositor < <(read_packages "$package_dir/compositor.txt")
if [[ $mode == vmware ]]; then
    mapfile -t guest < <(read_packages "$package_dir/vmware.txt")
    official+=("${guest[@]}")
fi
if $sddm; then
    mapfile -t greeter < <(read_packages "$package_dir/sddm.txt")
    official+=("${greeter[@]}")
fi
deploy=(install --mode "$mode")
$repair && deploy+=(--reinstall)
if $preview; then
    if $packages; then
        hx 'Fedora RPM plan: {packages}' "packages=${official[*]} ${compositor[*]}"
        if $copr; then
            hx 'External dependency source: {repository}' "repository=$external_repo"
        fi
    fi
    $build_runtime && hx 'Build the pinned runtime components that fail the capability checks.'
    $sddm && hx 'Preview includes the optional SDDM theme. The display manager selection is preserved.'
    exec python3 "$backend/fedora_deploy.py" "${deploy[@]}" --dry-run
fi

[[ $EUID -ne 0 ]] || { hx 'Run the Fedora installer as your desktop user. DNF and the optional SDDM theme use sudo separately.' >&2; exit 1; }
# Check home conflicts before any DNF transaction or source build.
python3 "$backend/fedora_deploy.py" "${deploy[@]}" --preflight

dnf_flags=(--repo=fedora --repo=updates --setopt=gpgcheck=1 --setopt=fedora.gpgcheck=1
           --setopt=updates.gpgcheck=1 --setopt=install_weak_deps=False)
if $packages; then
    command -v sudo >/dev/null || { hx 'ERROR: sudo is required to install RPM packages.' >&2; exit 1; }
    if $copr; then
        # DNF can otherwise satisfy dependencies from previously installed RPMs
        # even when the repositories that supplied those RPMs are disabled.
        installed=$(dnf repoquery --installed --queryformat '%{name}|%{from_repo}\n' \
            'hyprland*' 'hyprgraphics*' 'hyprutils*' 'hyprcursor*' 'hyprlang*' \
            'hyprwayland-scanner*' 'aquamarine*' 'hypridle*' 'hyprlock*' \
            xdg-desktop-portal-hyprland uwsm awww)
        while IFS='|' read -r name origin; do
            case "$origin" in
                ''|fedora|updates|"$external_repo") ;;
                *)
                    hx 'Installed compositor package {package} came from {repository}. Review the existing stack before selecting the COPR.' \
                        "package=$name" "repository=$origin" >&2
                    exit 1
                    ;;
            esac
        done <<< "$installed"
        dnf_flags+=("--repo=$external_repo" "--setopt=$external_repo.gpgcheck=1")
    elif ! rpm -q "${compositor[@]}" >/dev/null; then
        hx 'Install the compositor prerequisites from one reviewed source, or review the COPR instructions and use --with-copr.' >&2
        exit 1
    fi
    requested=("${official[@]}")
    $copr && requested+=("${compositor[@]}")
    sudo dnf "${dnf_flags[@]}" install "${requested[@]}"
    if $update; then
        sudo dnf "${dnf_flags[@]}" upgrade "${requested[@]}"
    fi
fi

runtime=$(mktemp -d -t hyprixe-fedora-runtime.XXXXXXXX)
trap 'rm -rf -- "$runtime"' EXIT
if $build_runtime; then
    bash "$backend/build-runtime.sh" "$runtime"
fi
python3 "$repo/common/tools/shell_assets.py" --runtime "$runtime"
PATH="$runtime:$PATH" python3 "$backend/fedora_verify.py" --runtime
python3 "$backend/fedora_deploy.py" "${deploy[@]}" --runtime "$runtime"
fc-cache -f "${XDG_DATA_HOME:-$HOME/.local/share}/fonts"
if $sddm; then
    sudo python3 "$backend/fedora_sddm.py" install
fi
hx 'Fedora profile deployed. Log in to the Hyprland (uwsm-managed) session.'
