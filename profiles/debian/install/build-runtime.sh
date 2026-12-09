#!/usr/bin/env bash
set -euo pipefail
# Build missing applications or missing required capabilities. Builds run as the user.
# Binaries are staged, then backed up/deployed by deploy.py with the dotfiles.
output=${1:?Usage: build-runtime.sh STAGING_DIRECTORY}
script_dir=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd -P)
repo=$(cd -- "$script_dir/../../.." && pwd -P)
export HYPRIXE_I18N_SOURCE="$repo/common/local/bin/hyprixe-i18n"
# shellcheck source=/dev/null
source "$repo/common/config/hypr/scripts/i18n.sh"
[[ -d "$output" ]] || { hx 'ERROR: staging directory must exist' >&2; exit 1; }
build=$(mktemp -d -t hyprixe-build.XXXXXXXX)
trap 'rm -rf -- "$build"' EXIT
install_build_dependencies() {
    if [[ $1 == wallust ]]; then
        sudo apt-get install -y --no-remove build-essential pkg-config libssl-dev
        return
    fi
    local plan
    local -a packages
    # Do not use process substitution: a failed planner must stop installation.
    plan=$(python3 "$script_dir/apt-build-deps.py" "$1") || return 1
    mapfile -t packages <<<"$plan"
    sudo apt-get install -y --no-remove -o APT::Get::allow-Downgrades=false "${packages[@]}"
}
install_rust() {
    sudo apt-get install -y -t trixie-backports cargo rustc
}
# shellcheck source=/dev/null
source "$repo/common/tools/build-desktop-runtime.sh"
build_desktop_runtime "$repo" "$build" "$output"
