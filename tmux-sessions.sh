#!/usr/bin/env bash
# Create empty tmux sessions, no agents, no personal paths.
#
# Usage:
#   tmux-sessions.sh                 # six empty sessions in $HOME: main dev test ops notes scratch
#   tmux-sessions.sh api=~/code/api  # explicit name=dir pairs (replace the defaults)
#   tmux-sessions.sh --count 7       # 7 unnamed sessions (0, 1, ...) in $HOME, topped up if some exist
#   tmux-sessions.sh --split         # make every session two side-by-side panes
#   tmux-sessions.sh --attach        # attach to the first session afterwards
#   tmux-sessions.sh ui              # mouse dashboard inside tmux
#   tmux-sessions.sh doctor          # check the installation
#   tmux-sessions.sh open NAME [--attach] / save NAME / restore NAME [--attach]
#   tmux-sessions.sh project DIR / worktree NEW-BRANCH [--attach]
#   tmux-sessions.sh agents [--json] / assign TARGET --task FILE / send TARGET MESSAGE
#   tmux-sessions.sh launch agy|claude|codex|opencode|qwen [--cwd DIR] [--session NAME]
#   tmux-sessions.sh history / wait TARGET / result TARGET / finish TASK_ID SUMMARY
#   tmux-sessions.sh theme NAME      # Terminal (default), Catppuccin, Gruvbox, Nord, Tokyo Night
#
# Existing sessions are left untouched, so it is safe to run repeatedly.
#
# Customise once: put one "name=dir" per line in ~/.config/tmux-sessions/sessions
# (override the path with TMUX_SESSIONS_CONF). Example:
#   api=~/code/api
#   infra=~/code/infra
#   scratch=~
#
# --count mode ignores names and the config file. Sessions start in $HOME
# (override with TMUX_SESSIONS_DIR). The Sessions tab lists pane folders.
set -euo pipefail

case "${1:-}" in
    ui|doctor|open|save|restore|project|worktree|theme|agents|history|wait|result|finish|assign|send|launch)
        script=${BASH_SOURCE[0]}
        while [[ -L $script ]]; do
            link=$(readlink "$script")
            [[ $link = /* ]] || link="$(dirname "$script")/$link"
            script=$link
        done
        exec python3 -B "$(dirname "$script")/sessions.py" "$@" ;;
esac

split=0
attach=0
count=""
pairs=()

while [ $# -gt 0 ]; do
    case "$1" in
        --split)  split=1 ;;
        --attach) attach=1 ;;
        -n|--count)
            [ $# -ge 2 ] || { echo "$1 needs a number" >&2; exit 2; }
            count="$2"; shift ;;
        --count=*) count="${1#--count=}" ;;
        -h|--help) sed -n '2,/^set /p' "$0" | sed '$d; s/^# \{0,1\}//'; exit 0 ;;
        *=*)      pairs+=("$1") ;;
        *) echo "unknown argument: $1 (try --help)" >&2; exit 2 ;;
    esac
    shift
done

command -v tmux >/dev/null || { echo "tmux is not installed" >&2; exit 1; }

first=""

if [ -n "$count" ]; then
    [[ $count =~ ^[0-9]+$ ]] || { echo "--count needs a number, got: $count" >&2; exit 2; }
    count=$((10#$count))
    (( count > 0 )) || { echo "--count must be positive" >&2; exit 2; }
    dir="${TMUX_SESSIONS_DIR:-$HOME}"
    dir="${dir/#\~/$HOME}"
    [ -d "$dir" ] || { echo "not a directory: $dir" >&2; exit 1; }

    existing=$(tmux list-sessions -F x 2>/dev/null | wc -l || true)
    created=0
    while (( existing + created < count )); do
        pane=$(tmux new-session -d -P -F '#{pane_id}' -c "$dir")
        if [ "$split" -eq 1 ]; then
            tmux split-window -h -t "$pane" -c "$dir"
            tmux select-pane -t "$pane"
        fi
        created=$(( created + 1 ))
    done
    echo "sessions: $existing existing, $created created (cwd: $dir)"
    first=$(tmux list-sessions -F '#{session_name}' | head -n 1)
else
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

    for pair in "${pairs[@]}"; do
        name="${pair%%=*}"
        dir="${pair#*=}"
        # Trim whitespace around both sides of '='.
        name="${name#"${name%%[![:space:]]*}"}"; name="${name%"${name##*[![:space:]]}"}"
        dir="${dir#"${dir%%[![:space:]]*}"}";    dir="${dir%"${dir##*[![:space:]]}"}"
        dir="${dir/#\~/$HOME}"
        # tmux treats '.' and ':' in session names as target separators.
        name="${name//[.:]/_}"

        [ -n "$name" ] || { echo "missing session name" >&2; exit 2; }
        if [ ! -d "$dir" ]; then
            echo "skipped $name: not a directory: $dir" >&2
            continue
        fi
        [ -n "$first" ] || first="$name"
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
fi

if [ "$attach" -eq 1 ] && [ -n "$first" ]; then
    if [ -n "${TMUX:-}" ]; then
        tmux switch-client -t "=$first"
    else
        exec tmux attach-session -t "=$first"
    fi
fi
