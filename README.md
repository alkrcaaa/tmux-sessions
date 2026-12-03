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
 ● api │ infra │ notes │ scratch
 0:zsh  1:vim
 ● agent open   ■ bell: done / needs input   ■ this session   dim = auto name
```

- Row 1: every session as a tab. `●` means an agent (`claude`, `agy`, `qwen`, `gemini`,
  `codex`, `aider`, `opencode`) is running in any of its panes; `●2` means two.
  Green is the session you are in, orange a session whose pane rang the bell.
  Tabs that do not fit are counted as `+N`.
- Sessions that still have tmux's numeric name show the folder of their active pane, dimmed.
- Row 2: the windows of the current session. Row 3: the legend.

Add one line to `~/.tmux.conf` and reload:

```
source-file ~/tmux-sessions/status.conf
```

Clicking a tab (or a window) needs `set -g mouse on`. The file replaces your status
bar colours and status-left/right, so skip it if you like your own. `●` shows that an
agent is open, not that it is busy; agents that ring the bell (Claude Code with the
terminal bell enabled) turn the tab orange when they finish or wait for input.

## Behaviour

- A missing directory is skipped with a warning; the other sessions are still created.
- `--count` needs a number; anything else exits with status 2.
- `.` and `:` in a session name become `_` (tmux uses them as target separators).
- Panes are targeted by id, so `base-index` / `pane-base-index` settings don't matter.

## License

MIT, see [LICENSE](LICENSE).
