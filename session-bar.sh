#!/usr/bin/env bash
# Renders one row of the tmux session tab bar (called from status.conf via #()).
#   session-bar.sh <row 0|1> <client_width> <current_session_id>
#   row 0 = the session tabs, row 1 = sessions that need you + the legend.
#
# Each tab is the folder of the session's active pane, so cd into a project and the
# tab follows. The session name and git branch are on row 2 (see status.conf).
#
# Agent panes (claude, qwen, gemini, ...) get a marker, worst state wins:
#   ◆ red     needs approval: a permission prompt is on screen (whole tab turns red)
#   ● yellow  working
#   ● green   idle: finished, your turn
# A digit after the marker counts agents (●2). Blue tab = the session you are in,
# orange tab = a pane rang the bell. Tabs that do not fit are counted as "+N".
set -u

row=${1:-0}
width=${2:-80}
cur=${3:-}
max_label=16
(( width < 110 )) && max_label=9   # narrow / portrait: shorter names so more tabs fit
agent_re='^(claude|agy|qwen|gemini|codex|aider|opencode)$'
# Bottom of an agent's screen while it waits for a yes/no or a choice.
ask_re='Waiting for user confirmation|Allow execution|[[:space:]]1\. (Yes|Allow)|Enter to select|Do you want to (proceed|make|create|allow)|\([yY]/[nN]\)|\[[yY]/[nN]\]|Action Required'
# Bottom of an agent's screen while it is busy.
busy_re='esc to (interrupt|cancel)'

# Palette (Catppuccin Mocha).
c_bg='#1e1e2e'; c_text='#a6adc8'; c_dim='#6c7086'
c_blue='#89b4fa'; c_yellow='#f9e2af'; c_green='#a6e3a1'
# Alarm red: Mocha's own red reads as pink, so a saturated red with white text.
c_red='#e5484d'; c_white='#ffffff'
c_orange='#fab387'

# Per session: agent count and the worst state (3 = ask, 2 = busy, 1 = idle).
declare -A agents state
while IFS='|' read -r sid pid cmd title; do
    if [[ $cmd =~ $agent_re ]] || { [[ $cmd == node ]] && [[ ! $title =~ ^[a-z]+@ ]]; }; then
        agents[$sid]=$(( ${agents[$sid]:-0} + 1 ))
        screen=$(tmux capture-pane -p -t "$pid" 2>/dev/null | grep -v '^[[:space:]]*$' | tail -n 15)
        if [[ $screen =~ $ask_re ]]; then
            s=3
        elif [[ $screen =~ $busy_re ]] || [[ $title =~ ^[⠀-⣿] ]]; then
            s=2   # a braille spinner in the title also means busy
        else
            s=1
        fi
        (( s > ${state[$sid]:-0} )) && state[$sid]=$s
    fi
done < <(tmux list-panes -a -F '#{session_id}|#{pane_id}|#{pane_current_command}|#{pane_title}')

# Labels: folder of the active pane, de-duplicated.
sids=(); labels=(); alerts_of=()
declare -A seen
while IFS='|' read -r sid name alerts path; do
    label=${path##*/}
    label=${label:-$name}
    seen[$label]=$(( ${seen[$label]:-0} + 1 ))
    (( ${seen[$label]} > 1 )) && label+="·${seen[$label]}"
    sids+=("$sid"); labels+=("$label"); alerts_of+=("$alerts")
done < <(tmux list-sessions -F '#{session_id}|#{session_name}|#{session_alerts}|#{pane_current_path}')

if [[ $row == "badge" ]]; then
    ask_list=""; work=0; idle=0
    for i in "${!sids[@]}"; do
        sid=${sids[i]}
        case ${state[$sid]:-0} in
            3) ask_list+="${ask_list:+, }${labels[i]//#/##}" ;;
            2) work=$(( work + 1 )) ;;
            1) idle=$(( idle + 1 )) ;;
        esac
    done
    state_file="/tmp/tmux-agent-wait-${UID:-0}"
    prev_wait=""
    [[ -f $state_file ]] && prev_wait=$(cat "$state_file" 2>/dev/null || true)
    if [[ $ask_list != "$prev_wait" ]]; then
        printf "%s" "$ask_list" > "$state_file" 2>/dev/null || true
        if [[ -n $ask_list ]]; then
            # Notify only for sessions newly entering WAIT state.
            new_names=""
            IFS=", " read -r -a cur_arr <<< "$ask_list"
            for item in "${cur_arr[@]}"; do
                [[ -z $item ]] && continue
                case ", $prev_wait, " in
                    *", $item, "*) ;;
                    *) new_names+="${new_names:+, }$item" ;;
                esac
            done
            if [[ -n $new_names ]]; then
                if command -v notify-send >/dev/null 2>&1; then
                    notify-send -a "tmux-sessions" "Agent waiting for you" "$new_names needs approval" 2>/dev/null &
                elif command -v osascript >/dev/null 2>&1; then
                    osascript -e "display notification "$new_names needs approval" with title "tmux-sessions"" 2>/dev/null &
                fi
            fi
        fi
    fi
    out=""
    [[ -n $ask_list ]] && out+="#[fg=$c_white,bg=$c_red,bold] WAIT: ${ask_list} #[default] "
    (( work > 0 ))     && out+="#[fg=$c_yellow,bold]${work} RUN#[default] "
    (( idle > 0 ))     && out+="#[fg=$c_green]${idle} IDLE#[default] "
    printf "%s" "$out"
    exit 0
fi

if (( row == 1 )); then
    out=""
    # Sessions waiting for an approval come first, so they are hard to miss.
    list=""
    for i in "${!sids[@]}"; do
        (( ${state[${sids[i]}]:-0} == 3 )) && list+="${list:+, }${labels[i]//#/##}"
    done
    [[ -n $list ]] && out+="#[fg=$c_white,bg=$c_red,bold] ◆ waiting for you: $list #[default]  "
    out+="#[fg=$c_dim] #[fg=$c_red]◆#[fg=$c_dim] needs approval  #[fg=$c_yellow]●#[fg=$c_dim] working  #[fg=$c_green]●#[fg=$c_dim] your turn  #[fg=$c_orange]■#[fg=$c_dim] bell  #[fg=$c_blue]■#[fg=$c_dim] this session"
    printf '%s' "$out"
    exit 0
fi

out=""
used=0
hidden=0
hidden_ask=0

for i in "${!sids[@]}"; do
    sid=${sids[i]}
    label=${labels[i]}
    (( ${#label} > max_label )) && label="${label:0:max_label-1}…"
    n=${agents[$sid]:-0}
    s=${state[$sid]:-0}

    mark=""; mcolor=""
    if (( n > 0 )); then
        case $s in
            3) mark="◆"; mcolor=$c_red ;;
            2) mark="●"; mcolor=$c_yellow ;;
            *) mark="●"; mcolor=$c_green ;;
        esac
        (( n > 1 )) && mark+="$n"
        mark+=" "
    fi
    len=$(( ${#mark} + ${#label} + 2 ))   # " mark label "

    if (( hidden > 0 || (used > 0 && used + len + 1 > width) )); then
        hidden=$(( hidden + 1 ))
        (( s == 3 )) && hidden_ask=1
        continue
    fi

    # Filled tabs (current / waiting / bell) use one colour; plain tabs colour the marker.
    if [[ $sid == "$cur" ]]; then
        style="#[fg=$c_bg,bg=$c_blue,bold]"; mstyle=""
    elif (( s == 3 )); then
        style="#[fg=$c_white,bg=$c_red,bold]"; mstyle=""
    elif [[ ${alerts_of[i]} == *'!'* ]]; then
        style="#[fg=$c_bg,bg=$c_orange,bold]"; mstyle=""
    else
        style="#[fg=$c_text]"; mstyle="${mcolor:+#[fg=$mcolor]}"
    fi
    # Escape '#' so tmux does not read a name as a format.
    esc=${label//#/##}
    tab="#[range=session|$sid]${style} ${mstyle}${mark}${style}${esc} #[default]#[norange]"
    # Dim divider between tabs (not before the first tab).
    [[ -n $out ]] && out+="#[fg=$c_dim]│#[default]"
    out+=$tab
    used=$(( used + len + 1 ))
done

# Tabs that did not fit the single row are counted, not wrapped; red if one of them waits.
if (( hidden > 0 )); then
    if (( hidden_ask )); then
        out+="#[fg=$c_red,bold] +$hidden ◆"
    else
        out+="#[fg=$c_dim] +$hidden"
    fi
fi
printf '%s' "$out"
