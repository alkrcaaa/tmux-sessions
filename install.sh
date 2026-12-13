#!/usr/bin/env bash
# Install tmux-sessions for the current user.
#
#   ./install.sh              # link the script into ~/.local/bin and seed the config
#   ./install.sh --uninstall  # remove the link (the config is kept)
#
# Environment:
#   PREFIX_BIN  where to put the link (default: ~/.local/bin)
#
# The script is symlinked, so `git pull` updates it. An existing config is never overwritten.
set -euo pipefail

src_dir="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
bin_dir="${PREFIX_BIN:-$HOME/.local/bin}"
link="$bin_dir/tmux-sessions"
conf_dir="${XDG_CONFIG_HOME:-$HOME/.config}/tmux-sessions"
conf="$conf_dir/sessions"

if [ -L "$link" ] && [ "$(readlink "$link")" != "$src_dir/tmux-sessions.sh" ] && [ ! "$link" -ef "$src_dir/tmux-sessions.sh" ]; then
    echo "refusing to change $link: it points to another installation" >&2
    exit 1
fi

if [ "${1:-}" = "--uninstall" ]; then
    if [ -L "$link" ]; then
        rm "$link"
        echo "removed $link"
    else
        echo "nothing to remove: $link is not a symlink"
    fi
    echo "config kept: $conf"
    exit 0
fi

command -v tmux >/dev/null || echo "warning: tmux is not installed (install it before running tmux-sessions)" >&2
command -v python3 >/dev/null || echo "note: install Python 3 for the optional workspace dashboard" >&2

mkdir -p "$bin_dir" "$conf_dir/profiles"
if [ -e "$link" ] && [ ! -L "$link" ]; then
    echo "refusing to overwrite $link: it exists and is not a symlink" >&2
    exit 1
fi
ln -sfn "$src_dir/tmux-sessions.sh" "$link"
echo "linked $link -> $src_dir/tmux-sessions.sh"

if [ ! -e "$conf" ]; then
    mkdir -p "$conf_dir"
    # Seed with every example line commented out, so the defaults keep working until edited.
    sed 's/^\([^#]\)/# \1/' "$src_dir/sessions.example" > "$conf"
    echo "created config: $conf (uncomment/edit lines to choose your sessions)"
else
    echo "config exists, left alone: $conf"
fi

case ":$PATH:" in
    *":$bin_dir:"*) ;;
    *) echo "note: $bin_dir is not in your PATH; add it to your shell profile" >&2 ;;
esac

printf 'For the mouse dashboard add this to ~/.tmux.conf:\nsource-file "%s/status.conf"\n' "$src_dir"
