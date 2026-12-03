#!/usr/bin/env bash
# Renders one row of the tmux session tab bar (called from status.conf via #()).
#   session-bar.sh <row 0|1> <client_width> <current_session_id>
#   row 0 = the session tabs, row 1 = the legend.
# Tabs that do not fit the width are cut off and counted as "+N". A leading "●"
# marks a session with an agent running in any pane (●2 = two agents). Green =
# current, orange = bell, yellow ● = agent.
# Sessions still carrying tmux's default numeric name (0, 1, ...) are shown as the
# folder of their active pane, dimmed; named sessions are shown as named.
set -u

row=${1:-0}
width=${2:-80}
cur=${3:-}
max_label=16
(( width < 110 )) && max_label=9   # narrow / portrait: shorter names so more tabs fit
agent_re='^(claude|agy|qwen|gemini|codex|aider|opencode)$'

# session_id -> number of agent panes. A bare "node" counts when its title is not
# a shell prompt (some agent CLIs show up as node).
declare -A agents
while IFS='|' read -r sid cmd title; do
    if [[ $cmd =~ $agent_re ]] || { [[ $cmd == node ]] && [[ ! $title =~ ^[a-z]+@ ]]; }; then
        agents[$sid]=$(( ${agents[$sid]:-0} + 1 ))
    fi
done < <(tmux list-panes -a -F '#{session_id}|#{pane_current_command}|#{pane_title}')

# Pass 1: resolve display labels (auto names for numeric sessions, de-duplicated).
sids=(); labels=(); alerts_of=(); auto_of=()
declare -A seen
while IFS='|' read -r sid name alerts dir; do
    auto=0
    if [[ $name =~ ^[0-9]+$ ]]; then
        auto=1
        name=${dir:-$name}
        seen[$name]=$(( ${seen[$name]:-0} + 1 ))
        (( ${seen[$name]} > 1 )) && name+="·${seen[$name]}"
    fi
    sids+=("$sid"); labels+=("$name"); alerts_of+=("$alerts"); auto_of+=("$auto")
done < <(tmux list-sessions -F '#{session_id}|#{session_name}|#{session_alerts}|#{b:pane_current_path}')

if (( row == 1 )); then
    # Legend row.
    printf '%s' '#[fg=#6c7086] #[fg=#f9e2af]●#[fg=#6c7086] agent open   #[fg=#fab387]■#[fg=#6c7086] bell: done / needs input   #[fg=#a6e3a1]■#[fg=#6c7086] this session   #[fg=#7f849c]dim#[fg=#6c7086] = auto name'
    exit 0
fi

out=""
used=0
hidden=0

for i in "${!sids[@]}"; do
    sid=${sids[i]}
    label=${labels[i]}
    (( ${#label} > max_label )) && label="${label:0:max_label-1}…"
    n=${agents[$sid]:-0}
    mark=""
    if (( n > 0 )); then
        mark="●"
        (( n > 1 )) && mark="●$n"
        mark+=" "
    fi
    len=$(( ${#mark} + ${#label} + 2 ))   # " mark label "

    if (( hidden > 0 || (used > 0 && used + len + 1 > width) )); then
        hidden=$(( hidden + 1 ))
        continue
    fi

    if [[ $sid == "$cur" ]]; then
        style='#[fg=#1e1e2e,bg=#a6e3a1,bold]'; mstyle=''
    elif [[ ${alerts_of[i]} == *'!'* ]]; then
        style='#[fg=#1e1e2e,bg=#fab387,bold]'; mstyle=''
    elif (( auto_of[i] )); then
        style='#[fg=#7f849c]'; mstyle='#[fg=#f9e2af]'
    else
        style='#[fg=#a6adc8]'; mstyle='#[fg=#f9e2af]'
    fi
    # Escape '#' so tmux does not read a session name as a format.
    esc=${label//#/##}
    tab="#[range=session|$sid]${style} ${mstyle}${mark}${style}${esc} #[default]#[norange]"
    # Dim divider between tabs (not before the first tab).
    [[ -n $out ]] && out+='#[fg=#6c7086]│#[default]'
    out+=$tab
    used=$(( used + len + 1 ))
done

# Tabs that did not fit the single row are counted, not wrapped.
(( hidden > 0 )) && out+="#[fg=#6c7086] +$hidden"
printf '%s' "$out"
