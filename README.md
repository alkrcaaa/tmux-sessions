# tmux-sessions

One command that creates your usual set of empty tmux sessions. No agents, no
plugins, no config required. Safe to run repeatedly: existing sessions are skipped.

## Install

```sh
git clone https://github.com/alkrcaaa/tmux-sessions.git ~/tmux-sessions
cd ~/tmux-sessions && ./install.sh
```

`install.sh` symlinks the script to `~/.local/bin/tmux-sessions` (so `git pull`
updates it) and creates `~/.config/tmux-sessions/sessions` with every example line
commented out. It never overwrites an existing file. Remove the link with
`./install.sh --uninstall`; your config is kept. Set `PREFIX_BIN` to install
somewhere other than `~/.local/bin`.

Or skip it and run `./tmux-sessions.sh` straight from the clone.

Requires `bash` and `tmux`.

## Usage

```sh
tmux-sessions                  # six empty sessions in $HOME: main dev test ops notes scratch
tmux-sessions api=~/code/api   # explicit name=dir pairs (replace the defaults)
tmux-sessions --count 7        # seven unnamed sessions (0, 1, ...) in $HOME
tmux-sessions --split          # every session gets two side-by-side panes
tmux-sessions --attach         # attach (or switch) to the first session afterwards
```

### Unnamed sessions

`--count N` skips names and the config file. It tops up to `N` sessions, so running it
again never adds more and never closes any. Sessions start in `$HOME`; set
`TMUX_SESSIONS_DIR` (for example `~/workspace`) to start somewhere else. With the status
bar below, each tab shows the folder you are in, so there is nothing to name or keep up
to date.

## Choose your own sessions

Create `~/.config/tmux-sessions/sessions` once, one `name=dir` per line
(see [`sessions.example`](sessions.example)):

```
api=~/code/api
infra=~/code/infra
scratch=~
```

Then run `tmux-sessions` with no arguments.

Order of precedence: command-line `name=dir` arguments, then the config file,
then the six defaults. Set `TMUX_SESSIONS_CONF` to use a different config path.

## Optional status bar & agent popups

`status.conf` configures a single-row top status bar with clickable popups for sessions,
AI coding agents, and local git branches (tmux 3.4+, `fzf` recommended):

```
 ☰ api  0:zsh  1:vim        WAIT: infra  1 RUN  2 IDLE  ▣ Agents │ ⎇ main │ 14:05
```

- **Left (`☰ <session>` / `prefix + b`):** opens a left-docked vertical session sidebar
  (`session-sidebar.sh`) listing every session with agent status markers, pane counts,
  and a live bottom preview. Double-click or press `Enter` to switch.
- **Agent status badge & notifications (`session-bar.sh`):** tracks running agent panes
  (`claude`, `agy`, `qwen`, `gemini`, `codex`, `aider`, `opencode`) every 3 seconds.
  Shows a red `WAIT: <session>` badge when an agent needs approval, plus `N RUN` and
  `N IDLE` counters. Sends a one-shot desktop notification (`notify-send` on Linux,
  `osascript` on macOS) whenever a session newly enters the `WAIT` state.
- **Agents popup (`▣ Agents` / `prefix + a`):** opens `agent-switcher.sh` with a live
  ANSI screen preview on the right:
  - `Enter`: jump to the selected agent pane
  - `Tab`: toggle the right preview between live screen and live `git status` / `git diff`
  - Click `✓ YES / APPROVE` (footer) or press `F1`–`F3` / `Alt-1`–`Alt-3`: approve prompts
    without leaving your current pane
  - `Ctrl-o`: send a typed reply directly to the selected pane
  - `Ctrl-k`: copy the last 60 lines of the selected pane to the clipboard
  - `agent-switcher.sh --json`: machine-readable list of running agents (`pane_id`,
    `session`, `agent`, `state`, `cwd`, `branch`, `title`)
- **Quick jump (`prefix + Tab`):** jumps directly to the next waiting (or idle) agent pane.
- **Git branch picker (`⎇ <branch>` / `prefix + g`):** opens `branch-picker.sh` for the
  active pane's repository, listing local branches with `git log --graph` preview and
  switching on selection.
- **Floating panes (`prefix + f`):** toggles the active pane between tiled and floating
  (tmux 3.8+).
- **Split pane labels:** split windows label each pane on its top border
  (`index: command · dir · title`). Single-pane windows keep the full height.

Add one line to `~/.tmux.conf` and reload:

```
source-file ~/tmux-sessions/status.conf
```

Clicking bar buttons and popups needs `set -g mouse on`. All popups share a Catppuccin
Mocha theme with rounded borders and a clickable `[✕ Close]` header.

Agent states are read from the bottom 15 lines of each agent pane every 3 seconds: a
permission prompt (`1. Yes`, `Allow execution`, `Waiting for user confirmation`,
`Enter to select`, `(y/n)`, `Action Required`) means waiting, `esc to interrupt` /
`esc to cancel` or a spinner in the pane title means working, anything else means idle.

## Optional mouse setup

tmux's default mouse handling clears a selection as soon as you release the button and
closes the right-click menu on release. `mouse.conf` makes it behave like a normal
terminal: drag to select (copied, stays highlighted), click to clear, middle click to
paste, and a right-click menu that stays open (paste, copy word/line, split, zoom, kill,
switch/new/rename session). Shift + drag still uses the terminal's own selection.

```
source-file ~/tmux-sessions/mouse.conf
```

It turns on `mouse` and copies to the system clipboard with `pbcopy`, `wl-copy` or
`xclip`, whichever is available.

## Behaviour

- A missing directory is skipped with a warning; the other sessions are still created.
- `--count` needs a number; anything else exits with status 2.
- `.` and `:` in a session name become `_` (tmux uses them as target separators).
- Panes are targeted by id, so `base-index` / `pane-base-index` settings don't matter.

## License

MIT, see [LICENSE](LICENSE).
