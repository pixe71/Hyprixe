#!/usr/bin/env bash
set -euo pipefail
repo=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd -P)
export HYPRIXE_ENTRYPOINT="$0"
exec bash "$repo/scripts/dispatch-profile.sh" install "$@"
