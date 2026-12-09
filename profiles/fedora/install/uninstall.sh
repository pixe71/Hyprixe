#!/usr/bin/env bash
set -euo pipefail
repo=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/../../.." && pwd -P)
backend="$repo/profiles/fedora/install"
if [[ ${1:-} == --sddm-only ]]; then
    shift
    exec sudo python3 "$backend/fedora_sddm.py" restore "$@"
fi
exec python3 "$backend/fedora_deploy.py" restore "$@"
