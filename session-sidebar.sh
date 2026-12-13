#!/usr/bin/env bash
# Left-docked vertical session sidebar for tmux (fzf + live preview).
#   session-sidebar.sh          # open sidebar UI
#   session-sidebar.sh --list   # print formatted session rows
set -u

agent_re='^(claude|agy|qwen|gemini|codex|aider|opencode)$'
ask_re='Waiting for user confirmation|Allow execution|[[:space:]]1\. (Yes|Allow)|Enter to select|Do you want to (proceed|make|create|allow)|\([yY]/[nN]\)|\[[yY]/[nN]\]|Action Required'
busy_re='esc to (interrupt|cancel)'

list_sessions() {
    local cur_sid
    cur_sid=$(tmux display-message -p '#{session_id}' 2>/dev/null || true)

    declare -A agents state
    while IFS='|' read -r sid pid cmd title; do
        if [[ $cmd =~ $agent_re ]] || { [[ $cmd == node ]] && [[ ! $title =~ ^[a-z]+@ ]]; }; then
            agents[$sid]=$(( ${agents[$sid]:-0} + 1 ))
            local screen s
            screen=$(tmux capture-pane -p -t "$pid" 2>/dev/null | grep -v '^[[:space:]]*$' | tail -n 15)
            if [[ $screen =~ $ask_re ]]; then
                s=3
            elif [[ $screen =~ $busy_re ]] || [[ $title =~ ^[⠀-⣿] ]]; then
                s=2
            else
                s=1
            fi
            (( s > ${state[$sid]:-0} )) && state[$sid]=$s
        fi
    done < <(tmux list-panes -a -F '#{session_id}|#{pane_id}|#{pane_current_command}|#{pane_title}' 2>/dev/null)

    local rows=""
    while IFS='|' read -r sid sname alerts path panes; do
        local n=${agents[$sid]:-0}
        local s=${state[$sid]:-0}
        local prio=4 icon=$'\033[90m○\033[0m' badge=""
        if (( n > 0 )); then
            (( n > 1 )) && badge="$n"
            case $s in
                3) prio=1; icon=$'\033[1;31m◆'"${badge}"$'\033[0m' ;;
                2) prio=2; icon=$'\033[1;33m●'"${badge}"$'\033[0m' ;;
                *) prio=3; icon=$'\033[1;32m●'"${badge}"$'\033[0m' ;;
            esac
        elif [[ $alerts == *'!'* ]]; then
            prio=2; icon=$'\033[1;35m■\033[0m'
        fi

        local folder=${path##*/}
        folder=${folder:-$sname}
        local cur_mark=" "
        [[ $sid == "$cur_sid" ]] && cur_mark=$'\033[1;34m▸\033[0m'
        local pane_tag=""
        (( panes > 1 )) && pane_tag=$'\033[90m'" [${panes}p]"$'\033[0m'

        rows+="${prio}|${sid}|${cur_mark} ${icon}  ${sname} · ${folder}${pane_tag}"$'\n'
    done < <(tmux list-sessions -F '#{session_id}|#{session_name}|#{session_alerts}|#{pane_current_path}|#{window_panes}' 2>/dev/null)

    [[ -z $rows ]] && return 0
    printf '%s' "$rows" | sort -t'|' -k1,1n -k2,2
}

if [[ ${1:-} == "--list" ]]; then
    list_sessions
    exit 0
fi

if ! command -v fzf >/dev/null 2>&1; then
    tmux choose-tree -Zs
    exit 0
fi

self="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)/$(basename "${BASH_SOURCE[0]}")"
hdr_w=$(tput cols 2>/dev/null || echo 38)
hdr_left="Enter: switch │ ^r: ↻"
hdr_right="[✕ Close]"
hdr_pad=$(( hdr_w - ${#hdr_left} - ${#hdr_right} - 2 ))
(( hdr_pad < 2 )) && hdr_pad=2
hdr=$(printf "%s%*s\033[1;31m%s\033[0m" "$hdr_left" "$hdr_pad" "" "$hdr_right")

selected=$(list_sessions | fzf \
    --ansi \
    --color="bg:#1e1e2e,bg+:#313244,fg:#cdd6f4,fg+:#cdd6f4,hl:#89b4fa,hl+:#fab387,info:#a6adc8,prompt:#89b4fa,pointer:#fab387,marker:#a6e3a1,spinner:#f9e2af,header:#a6adc8,border:#45475a,label:#89b4fa" \
    --delimiter='|' \
    --with-nth=3 \
    --no-sort \
    --layout=reverse \
    --border=none \
    --prompt='session> ' \
    --header-first \
    --header="$hdr" \
    --bind="click-header:abort" \
    --preview='tmux capture-pane -ep -t {2} 2>/dev/null | tail -n 30' \
    --preview-window='down:45%:wrap:follow:border-rounded' \
    --bind="ctrl-r:reload($self --list)" \
)

[[ -z $selected ]] && exit 0
IFS='|' read -r _ sid _ <<< "$selected"
tmux switch-client -t "$sid" 2>/dev/null || true
