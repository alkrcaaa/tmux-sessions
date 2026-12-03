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

## Optional status bar

`status.conf` turns the top of tmux into a three-row bar (tmux 3.4 or newer):

```
 ● api │ ◆ infra │ notes │ ● scratch
 api  0:zsh  1:vim                                        ⎇ main  14:05
 ◆ waiting for you: infra   ◆ needs approval  ● working  ● your turn  ■ bell  ■ this session
```

- Row 1: every session as a tab, labelled with the folder of its active pane. `cd` into
  a project and the tab follows.
- Agents (`claude`, `agy`, `qwen`, `gemini`, `codex`, `aider`, `opencode`) get a marker,
  worst state wins: red `◆` needs approval, yellow `●` working, green `●` finished and
  waiting for your next prompt. `●2` means two agents.
- Tab colours: blue is the session you are in, red a session waiting for your approval,
  orange a session whose pane rang the bell. Tabs that do not fit are counted as `+N`
  (red `+N ◆` if one of them is waiting).
- Row 2: the session name, its windows, and on the right the git branch of the active
  pane (`⎇`, a short commit id when detached) and the time.
- Row 3: sessions waiting for you, then the legend.
- Split windows label each pane on its top border, e.g. `1: claude · api · <title>`,
  so you can tell which pane runs which agent. Single-pane windows have no label.

Add one line to `~/.tmux.conf` and reload:

```
source-file ~/tmux-sessions/status.conf
```

Clicking a tab (or a window) needs `set -g mouse on`. The file replaces your status
bar colours and status-left/right, so skip it if you like your own.

Agent states are read from the bottom 15 lines of each agent pane every 3 seconds: a
permission prompt (`1. Yes`, `Allow execution`, `Waiting for user confirmation`,
`Enter to select`, `(y/n)`) means approval, `esc to interrupt` / `esc to cancel` or a
spinner in the pane title means working, anything else means your turn. It is a
heuristic on screen text: a CLI that words its prompt differently shows as "your turn".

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
