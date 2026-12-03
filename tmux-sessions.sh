#!/usr/bin/env bash
# Create empty tmux sessions, no agents, no personal paths.
#
# Usage:
#   tmux-sessions.sh                 # six empty sessions in $HOME: main dev test ops notes scratch
#   tmux-sessions.sh api=~/code/api  # explicit name=dir pairs (replace the defaults)
#   tmux-sessions.sh --split         # make every session two side-by-side panes
#   tmux-sessions.sh --attach        # attach to the first session afterwards
#
# Existing sessions are left untouched, so it is safe to run repeatedly.
#
# Customise once: put one "name=dir" per line in ~/.config/tmux-sessions/sessions
# (override the path with TMUX_SESSIONS_CONF). Example:
#   api=~/code/api
#   infra=~/code/infra
#   scratch=~
set -euo pipefail

split=0
attach=0
pairs=()

for arg in "$@"; do
    case "$arg" in
        --split)  split=1 ;;
        --attach) attach=1 ;;
        -h|--help) sed -n '2,/^set /p' "$0" | sed '$d; s/^# \{0,1\}//'; exit 0 ;;
        *=*)      pairs+=("$arg") ;;
        *) echo "unknown argument: $arg (try --help)" >&2; exit 2 ;;
    esac
done

command -v tmux >/dev/null || { echo "tmux is not installed" >&2; exit 1; }

# No arguments: read the user's config if present (one name=dir per line, '#' comments).
conf="${TMUX_SESSIONS_CONF:-${XDG_CONFIG_HOME:-$HOME/.config}/tmux-sessions/sessions}"
if [ ${#pairs[@]} -eq 0 ] && [ -f "$conf" ]; then
    while IFS= read -r line || [ -n "$line" ]; do
        line="${line%%#*}"
        line="${line#"${line%%[![:space:]]*}"}"
        line="${line%"${line##*[![:space:]]}"}"
        [[ "$line" == *=* ]] && pairs+=("$line")
    done < "$conf"
fi

# Still nothing: six empty sessions, all rooted in $HOME.
hint=0
if [ ${#pairs[@]} -eq 0 ]; then
    for n in main dev test ops notes scratch; do
        pairs+=("$n=$HOME")
    done
    hint=1
fi

first=""
for pair in "${pairs[@]}"; do
    name="${pair%%=*}"
    dir="${pair#*=}"
    # Trim whitespace around both sides of '='.
    name="${name#"${name%%[![:space:]]*}"}"; name="${name%"${name##*[![:space:]]}"}"
    dir="${dir#"${dir%%[![:space:]]*}"}";    dir="${dir%"${dir##*[![:space:]]}"}"
    dir="${dir/#\~/$HOME}"
    # tmux treats '.' and ':' in session names as target separators.
    name="${name//[.:]/_}"

    [ -n "$first" ] || first="$name"

    if [ ! -d "$dir" ]; then
        echo "skipped $name: not a directory: $dir" >&2
        continue
    fi
    if tmux has-session -t "=$name" 2>/dev/null; then
        echo "session already exists: $name"
        continue
    fi

    pane=$(tmux new-session -d -P -F '#{pane_id}' -s "$name" -c "$dir")
    if [ "$split" -eq 1 ]; then
        tmux split-window -h -t "$pane" -c "$dir"
        tmux select-pane -t "$pane"
    fi
    echo "created session: $name (cwd: $dir)"
done

if [ "$hint" -eq 1 ]; then
    echo "tip: using the default sessions. To choose your own, add name=dir lines to: $conf"
fi

if [ "$attach" -eq 1 ] && [ -n "$first" ]; then
    if [ -n "${TMUX:-}" ]; then
        tmux switch-client -t "=$first"
    else
        exec tmux attach-session -t "=$first"
    fi
fi
