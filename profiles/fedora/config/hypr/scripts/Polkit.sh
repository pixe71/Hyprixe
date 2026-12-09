#!/usr/bin/env bash
set -euo pipefail
# shellcheck source=/dev/null
source "$(dirname "${BASH_SOURCE[0]}")/i18n.sh"
if pgrep -u "$UID" -f '[p]olkit-kde-authentication-agent-1|[h]yprpolkitagent' >/dev/null; then
    exit 0
fi
agent=/usr/libexec/kf6/polkit-kde-authentication-agent-1
[[ -x $agent ]] || { hx 'Missing required dependency: {command}' 'command=polkit-kde' >&2; exit 1; }
exec "$agent"
