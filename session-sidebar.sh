#!/usr/bin/env bash
set -eu
here="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
if [[ ${1:-} == --list ]]; then
    exec tmux list-sessions -F '#{session_name} · #{pane_current_path}'
fi
exec python3 -B "$here/sessions.py" ui Sessions
