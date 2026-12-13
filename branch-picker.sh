#!/usr/bin/env bash
# Interactive local git branch picker popup for the active tmux pane's directory.
#   branch-picker.sh <cwd>
set -u

cwd=${1:-$(tmux display-message -p '#{pane_current_path}' 2>/dev/null || pwd)}
if ! repo_root=$(git -C "$cwd" rev-parse --show-toplevel 2>/dev/null); then
    tmux display-message "Not inside a git repository"
    exit 0
fi

if ! command -v fzf >/dev/null 2>&1; then
    tmux display-message "fzf is required for branch picker"
    exit 0
fi

list_branches() {
    git -C "$repo_root" for-each-ref \
        --sort=-committerdate \
        --format='%(if)%(HEAD)%(then)*%(else) %(end)|%(refname:short)|%(committerdate:relative)|%(subject)' \
        refs/heads/ 2>/dev/null | awk -F'|' '{
            mark = ($1 == "*") ? "\033[1;32m*\033[0m" : " ";
            printf "%s|%s  \033[1;35m%-28s\033[0m \033[90m(%s)\033[0m %s\n", $2, mark, $2, $3, substr($4, 1, 50);
        }'
}

hdr_w=$(tput cols 2>/dev/null || echo 80)
hdr_left="Enter/DblClick: git switch"
hdr_right="[✕ Close]"
hdr_pad=$(( hdr_w - ${#hdr_left} - ${#hdr_right} - 2 ))
(( hdr_pad < 2 )) && hdr_pad=2
hdr=$(printf "%s%*s\033[1;31m%s\033[0m" "$hdr_left" "$hdr_pad" "" "$hdr_right")

selected=$(list_branches | fzf \
    --ansi \
    --delimiter='|' \
    --with-nth=2 \
    --no-sort \
    --layout=reverse \
    --border=none \
    --header-first \
    --header="$hdr" \
    --prompt='branch> ' \
    --bind='click-header:abort' \
    --preview="git -C '$repo_root' log --oneline --graph --decorate --color=always -n 20 {1}" \
    --preview-window='down:45%:wrap:border-rounded' \
)

[[ -z $selected ]] && exit 0
branch=${selected%%|*}
cur=$(git -C "$repo_root" symbolic-ref --short -q HEAD 2>/dev/null || true)
[[ $branch == "$cur" ]] && exit 0

if out=$(git -C "$repo_root" switch "$branch" 2>&1); then
    tmux refresh-client -S 2>/dev/null || true
    tmux display-message "Switched to branch: $branch"
else
    first_line=$(printf '%s' "$out" | head -n 1)
    tmux display-message "git switch failed: $first_line"
fi
