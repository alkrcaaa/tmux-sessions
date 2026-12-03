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
tmux-sessions --split          # every session gets two side-by-side panes
tmux-sessions --attach         # attach (or switch) to the first session afterwards
```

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

## Behaviour

- A missing directory is skipped with a warning; the other sessions are still created.
- `.` and `:` in a session name become `_` (tmux uses them as target separators).
- Panes are targeted by id, so `base-index` / `pane-base-index` settings don't matter.

## License

MIT, see [LICENSE](LICENSE).
