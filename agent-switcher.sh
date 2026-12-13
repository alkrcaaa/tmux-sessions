#!/usr/bin/env bash
set -eu
here="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
if (( $# )); then
    exec python3 -B "$here/sessions.py" "$@"
fi
exec python3 -B "$here/sessions.py" ui Agents
