#!/usr/bin/env bash
set -euo pipefail

action=$1
shift
repo=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd -P)
export PYTHONDONTWRITEBYTECODE=1
export PYTHONPATH="$repo/scripts:$repo/common/tools:$repo/common/compat:$repo/common/locale:$repo/profiles/debian/install${PYTHONPATH:+:$PYTHONPATH}"
export HYPRIXE_I18N_SOURCE="$repo/common/local/bin/hyprixe-i18n"
# shellcheck source=/dev/null
source "$repo/common/config/hypr/scripts/i18n.sh"

if [[ -r /etc/os-release ]]; then
    # shellcheck source=/dev/null
    source /etc/os-release
fi

case "${ID:-}" in
    debian)
        exec bash "$repo/profiles/debian/install/$action.sh" "$@"
        ;;
    fedora)
        exec bash "$repo/profiles/fedora/install/$action.sh" "$@"
        ;;
    nixos)
        hx 'Use the Hyprixe Flake and Home Manager on NixOS. See docs/wiki/NixOS-Installation.md.'
        ;;
    *)
        hx 'Unsupported Linux distribution. See the installation guides in docs/wiki/.' >&2
        ;;
esac
exit 1
