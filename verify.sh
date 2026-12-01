#!/usr/bin/env bash
set -euo pipefail
repo=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd -P)
export PYTHONDONTWRITEBYTECODE=1
# Outside a dev shell, use the same managed runtime binaries as install.sh.
if [[ -z ${IN_NIX_SHELL:-} ]]; then
    export PATH="$HOME/.local/bin:$PATH"
fi
if ! python=$(command -v python3); then
    printf '%s\n' 'FAIL: Python 3 is required for verification. On NixOS, run nix develop -c ./verify.sh --profile nixos.' \
        'RESULT: 1 failed check(s)'
    exit 1
fi
exec "$python" "$repo/scripts/verify.py" "$@"
