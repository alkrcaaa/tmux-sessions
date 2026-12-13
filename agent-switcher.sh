#!/usr/bin/env bash
# Interactive live switcher, diff inspector, handoff helper, and JSON API for agent panes in tmux.
#   agent-switcher.sh                    # open fzf popup with live ANSI preview (Tab toggles git diff)
#   agent-switcher.sh --next             # jump to next pane needing approval (or idle)
#   agent-switcher.sh --list             # print formatted agent rows (used by fzf reload)
#   agent-switcher.sh --json             # print machine-readable JSON of running agents
set -u

agent_re='^(claude|agy|qwen|gemini|codex|aider|opencode)$'
ask_re='Waiting for user confirmation|Allow execution|[[:space:]]1\. (Yes|Allow)|Enter to select|Do you want to (proceed|make|create|allow)|\([yY]/[nN]\)|\[[yY]/[nN]\]|Action Required'
busy_re='esc to (interrupt|cancel)'

fzf_colors='bg:#1e1e2e,bg+:#313244,fg:#cdd6f4,fg+:#cdd6f4,hl:#89b4fa,hl+:#fab387,info:#a6adc8,prompt:#89b4fa,pointer:#fab387,marker:#a6e3a1,spinner:#f9e2af,header:#a6adc8,border:#45475a,label:#89b4fa'

copy_to_clipboard() {
    local text=$1
    printf '%s' "$text" | tmux load-buffer - 2>/dev/null || true
    if command -v wl-copy >/dev/null 2>&1 && [[ -n ${WAYLAND_DISPLAY:-} ]]; then
        printf '%s' "$text" | wl-copy 2>/dev/null || true
    elif command -v xclip >/dev/null 2>&1 && [[ -n ${DISPLAY:-} ]]; then
        printf '%s' "$text" | xclip -selection clipboard 2>/dev/null || true
    elif command -v pbcopy >/dev/null 2>&1; then
        printf '%s' "$text" | pbcopy 2>/dev/null || true
    fi
}

list_agents() {
    local cur_pane
    cur_pane=$(tmux display-message -p '#{pane_id}' 2>/dev/null || true)

    local rows=""
    while IFS='|' read -r sid sname wid pid cmd path title; do
        if [[ $cmd =~ $agent_re ]] || { [[ $cmd == node ]] && [[ ! $title =~ ^[a-z]+@ ]]; }; then
            local screen s prio icon label agent_name clean_title mark
            screen=$(tmux capture-pane -p -t "$pid" 2>/dev/null | grep -v '^[[:space:]]*$' | tail -n 15)
            if [[ $screen =~ $ask_re ]]; then
                s=3; prio=1; icon=$'\033[1;31m◆ WAIT\033[0m'
            elif [[ $screen =~ $busy_re ]] || [[ $title =~ ^[⠀-⣿] ]]; then
                s=2; prio=2; icon=$'\033[1;33m● WORK\033[0m'
            else
                s=1; prio=3; icon=$'\033[1;32m● IDLE\033[0m'
            fi

            label=${path##*/}
            label=${label:-$sname}
            agent_name=$cmd
            if [[ $cmd == node ]]; then
                agent_name=${title%% - *}
                agent_name=${agent_name:0:12}
            fi
            clean_title=$(printf '%s' "$title" | tr '|\t\r\n' '    ')
            (( ${#clean_title} > 36 )) && clean_title="${clean_title:0:35}…"
            mark=" "
            [[ $pid == "$cur_pane" ]] && mark=$'\033[1;34m▸\033[0m'

            rows+="${prio}|${s}|${pid}|${sid}|${wid}|${mark} ${icon}  ${sname} (${label}) · ${agent_name} · ${clean_title}"$'\n'
        fi
    done < <(tmux list-panes -a -F '#{session_id}|#{session_name}|#{window_id}|#{pane_id}|#{pane_current_command}|#{pane_current_path}|#{pane_title}' 2>/dev/null)

    [[ -z $rows ]] && return 0
    printf '%s' "$rows" | sort -t'|' -k1,1n -k4,4
}

list_agents_json() {
    python3 -c '
import json, re, subprocess

agent_re = re.compile(r"^(claude|agy|qwen|gemini|codex|aider|opencode)$")
ask_re = re.compile(r"Waiting for user confirmation|Allow execution|\s1\. (Yes|Allow)|Enter to select|Do you want to (proceed|make|create|allow)|\([yY]/[nN]\)|\[[yY]/[nN]\]|Action Required")
busy_re = re.compile(r"esc to (interrupt|cancel)")
braille_re = re.compile(r"^[\u2800-\u28ff]")

def run(cmd):
    return subprocess.run(cmd, capture_output=True, text=True).stdout

out = []
panes = run(["tmux", "list-panes", "-a", "-F", "#{session_id}|#{session_name}|#{window_id}|#{pane_id}|#{pane_current_command}|#{pane_current_path}|#{pane_title}"])
for line in panes.splitlines():
    parts = line.split("|", 6)
    if len(parts) < 7:
        continue
    sid, sname, wid, pid, cmd, path, title = parts
    if not (agent_re.match(cmd) or (cmd == "node" and not re.match(r"^[a-z]+@", title))):
        continue
    cap = [l for l in run(["tmux", "capture-pane", "-p", "-t", pid]).splitlines() if l.strip()][-15:]
    screen = "\n".join(cap)
    if ask_re.search(screen):
        st = "waiting"
    elif busy_re.search(screen) or braille_re.match(title):
        st = "working"
    else:
        st = "idle"
    agent = title.split(" - ")[0][:16] if cmd == "node" else cmd
    branch = run(["git", "-C", path, "symbolic-ref", "--short", "-q", "HEAD"]).strip() or None
    out.append({
        "pane_id": pid,
        "session": sname,
        "agent": agent,
        "state": st,
        "cwd": path,
        "branch": branch,
        "title": title,
    })
print(json.dumps(out, ensure_ascii=False, indent=2))
'
}

preview_pane() {
    local pid=$1 mode_file=${2:-}
    local mode="screen"
    [[ -n $mode_file && -f $mode_file ]] && mode=$(cat "$mode_file" 2>/dev/null || echo screen)

    if [[ $mode == "diff" ]]; then
        local path branch
        path=$(tmux display-message -p -t "$pid" '#{pane_current_path}' 2>/dev/null || true)
        if [[ -n $path ]] && git -C "$path" rev-parse --is-inside-work-tree >/dev/null 2>&1; then
            branch=$(git -C "$path" symbolic-ref --short -q HEAD 2>/dev/null || git -C "$path" rev-parse --short HEAD 2>/dev/null)
            printf '\033[1;35m⎇ %s\033[0m  \033[90m%s\033[0m\n\n' "$branch" "$path"
            local st
            st=$(git -C "$path" status -sb 2>/dev/null)
            printf '%s\n\n' "$st"
            local diff_out
            diff_out=$(git -C "$path" diff --color=always --stat 2>/dev/null)
            if [[ -n $diff_out ]]; then
                printf '%s\n\n' "$diff_out"
                git -C "$path" diff --color=always 2>/dev/null | head -n 120
            else
                printf '\033[90m(working tree clean — no unstaged diff)\033[0m\n'
            fi
        else
            printf '\033[90mNot inside a git repository: %s\033[0m\n' "${path:-unknown}"
        fi
    else
        tmux capture-pane -ep -t "$pid" 2>/dev/null | tail -n 50
    fi
}

jump_to_pane() {
    local sid=$1 wid=$2 pid=$3
    tmux switch-client -t "$sid" 2>/dev/null || true
    tmux select-window -t "$wid" 2>/dev/null || true
    tmux select-pane -t "$pid" 2>/dev/null || true
}

case "${1:-}" in
    --list)
        list_agents
        exit 0
        ;;
    --json)
        list_agents_json
        exit 0
        ;;
    --preview)
        preview_pane "${2:-}" "${3:-}"
        exit 0
        ;;
    --toggle-mode)
        mf=${2:-}
        if [[ -n $mf ]]; then
            cur=$(cat "$mf" 2>/dev/null || echo screen)
            if [[ $cur == "diff" ]]; then echo screen > "$mf"; else echo diff > "$mf"; fi
        fi
        exit 0
        ;;
    --approve)
        pid=${2:-}
        if [[ -n $pid ]]; then
            screen=$(tmux capture-pane -p -t "$pid" 2>/dev/null | grep -v "^[[:space:]]*$" | tail -n 15)
            if [[ $screen =~ [[:space:]]1\.[[:space:]](Yes|Allow) ]]; then
                tmux send-keys -t "$pid" 1 2>/dev/null || true
                sleep 0.1
                tmux send-keys -t "$pid" Enter 2>/dev/null || true
            elif [[ $screen =~ \([yY]/[nN]\)|\[[yY]/[nN]\] ]]; then
                tmux send-keys -t "$pid" y 2>/dev/null || true
                sleep 0.1
                tmux send-keys -t "$pid" Enter 2>/dev/null || true
            else
                tmux send-keys -t "$pid" Enter 2>/dev/null || true
            fi
            tmux display-message "Approved pane $pid" 2>/dev/null || true
        fi
        exit 0
        ;;
    --reply)
        pid=${2:-}
        if [[ -n $pid ]]; then
            printf "\n\033[1;34mReply to %s\033[0m (Enter to send, empty to cancel): " "$pid" > /dev/tty
            IFS= read -r msg < /dev/tty || true
            if [[ -n ${msg:-} ]]; then
                tmux send-keys -t "$pid" -l "$msg" 2>/dev/null || true
                sleep 0.1
                tmux send-keys -t "$pid" Enter 2>/dev/null || true
                tmux display-message "Sent reply to $pid" 2>/dev/null || true
            fi
        fi
        exit 0
        ;;
    --copy-context)
        pid=${2:-}
        if [[ -n $pid ]]; then
            txt=$(tmux capture-pane -p -t "$pid" 2>/dev/null | grep -v '^[[:space:]]*$' | tail -n 60)
            copy_to_clipboard "$txt"
            tmux display-message "Copied last 60 lines from pane $pid" 2>/dev/null || true
        fi
        exit 0
        ;;
    --next)
        cur_pane=$(tmux display-message -p '#{pane_id}' 2>/dev/null || true)
        target=""
        for wanted in 3 1; do
            while IFS='|' read -r _ s pid sid wid _; do
                [[ -z $pid || $pid == "$cur_pane" ]] && continue
                if [[ $s == "$wanted" ]]; then
                    target="${sid}|${wid}|${pid}"
                    break 2
                fi
            done < <(list_agents)
        done
        if [[ -n $target ]]; then
            IFS='|' read -r sid wid pid <<< "$target"
            jump_to_pane "$sid" "$wid" "$pid"
        else
            tmux display-message "No waiting or idle agent panes"
        fi
        exit 0
        ;;
esac

if ! command -v fzf >/dev/null 2>&1; then
    tmux choose-tree -Zs
    exit 0
fi

self="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)/$(basename "${BASH_SOURCE[0]}")"
agents=$(list_agents)
if [[ -z $agents ]]; then
    tmux display-message "No running agent panes found"
    exit 0
fi

mode_file=$(mktemp /tmp/tmux-agent-mode.XXXXXX)
echo screen > "$mode_file"
trap 'rm -f "$mode_file"' EXIT

hdr_w=$(( $(tput cols 2>/dev/null || echo 120) * 40 / 100 ))
hdr_left="Tab:diff │ ^o:reply │ F1-3:1-3 │ ^k:copy"
hdr_right="[✕ Close]"
hdr_pad=$(( hdr_w - ${#hdr_left} - ${#hdr_right} - 2 ))
(( hdr_pad < 2 )) && hdr_pad=2
hdr=$(printf "%s%*s\033[1;31m%s\033[0m" "$hdr_left" "$hdr_pad" "" "$hdr_right")

selected=$(printf '%s\n' "$agents" | fzf \
    --ansi \
    --color="$fzf_colors" \
    --delimiter='|' \
    --with-nth=6 \
    --no-sort \
    --layout=reverse \
    --border=none \
    --header-first \
    --header="$hdr" \
    --prompt='agent> ' \
    --preview="$self --preview {3} '$mode_file'" \
    --preview-window='right:60%:wrap:follow:border-rounded' \
    --preview-label=' Live Screen (Tab: Git Diff) ' \
    --footer=$'\033[1;30;42m  ✓ YES / APPROVE  \033[0m  click to approve selected agent' \
    --bind="click-header:abort" \
    --bind="click-footer:execute-silent($self --approve {3})+reload($self --list)+refresh-preview" \
    --bind="tab:execute-silent($self --toggle-mode '$mode_file')+refresh-preview" \
    --bind="ctrl-o:execute($self --reply {3})+reload($self --list)+refresh-preview" \
    --bind="f1:execute-silent(tmux send-keys -t {3} 1 Enter)+reload($self --list)+refresh-preview" \
    --bind="f2:execute-silent(tmux send-keys -t {3} 2 Enter)+reload($self --list)+refresh-preview" \
    --bind="f3:execute-silent(tmux send-keys -t {3} 3 Enter)+reload($self --list)+refresh-preview" \
    --bind="alt-1:execute-silent(tmux send-keys -t {3} 1 Enter)+reload($self --list)+refresh-preview" \
    --bind="alt-2:execute-silent(tmux send-keys -t {3} 2 Enter)+reload($self --list)+refresh-preview" \
    --bind="alt-3:execute-silent(tmux send-keys -t {3} 3 Enter)+reload($self --list)+refresh-preview" \
    --bind="ctrl-k:execute-silent($self --copy-context {3})" \
    --bind="ctrl-r:reload($self --list)+refresh-preview" \
    --bind="ctrl-y:execute-silent(tmux send-keys -t {3} y Enter)+reload($self --list)+refresh-preview" \
    --bind="ctrl-e:execute-silent(tmux send-keys -t {3} Enter)+reload($self --list)+refresh-preview" \
)

[[ -z $selected ]] && exit 0
IFS='|' read -r _ _ pid sid wid _ <<< "$selected"
jump_to_pane "$sid" "$wid" "$pid"
