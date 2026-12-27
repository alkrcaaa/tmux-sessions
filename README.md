# tmux-sessions

Start a repeatable set of tmux sessions with Bash. The optional mouse dashboard adds
project switching, saved layouts, Git tools and task handoffs between coding agents.
Existing sessions stay open. No daemon, database or agent account is required.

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
The installer leaves links to other checkouts intact. To move an installation,
uninstall from the original checkout first or choose a different `PREFIX_BIN`.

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
`TMUX_SESSIONS_DIR` to start somewhere else. The Sessions list shows pane directories alongside the session names.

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

## Mouse dashboard

Requires tmux 3.4+, Python 3.10+ with curses and a UTF-8 terminal. Git powers the branch
and worktree actions. YAML profiles use optional PyYAML. JSON works out of the box.
Use `tmux-sessions doctor` to check the environment. Add this line to ~/.tmux.conf,
adjusting the clone path, then load it with `tmux source-file ~/tmux-sessions/status.conf`.
No server restart is necessary.

```
source-file ~/tmux-sessions/status.conf
```

Click **☰** at the top left to browse sessions. The right side opens **Agents**,
**Projects**, **Git** (the branch label) and **Tools** directly. Select a row and
click an action along the bottom. Scroll over either side, or double-click a pane
to open it. Narrow terminals put the preview below the list. Type into **Find** to
filter the current tab. **Close** leaves all panes running.

| Tab | Actions |
| --- | --- |
| Sessions | Open a pane, split, zoom, copy the visible tail or compare staged and unstaged changes. |
| Agents | Inspect live output, review prompts in place, assign work and send messages. |
| Tasks | Read task history, copy a handoff or record a result with Finish. |
| Projects | Open a folder in a dedicated session or return to an existing one. |
| Layouts | Save all sessions, restore missing ones or load a profile. |
| Git | Inspect commits, switch clean branches or create an isolated worktree in a sibling directory. |
| Tools | Search actions, run Doctor, launch installed agents, or choose Terminal, Catppuccin, Gruvbox, Nord or Tokyo Night. |

Keyboard alternatives include prefix + b (Sessions), a (Agents), g (Git), Tab (next
waiting or idle agent) and f (float a pane on tmux 3.8+). In the dashboard use
left/right for tabs, up/down for rows, Enter for the primary action, / to find,
Tab to toggle the diff, Ctrl-O to reply, Ctrl-K to copy and Esc to cancel or close.
The optional dashboard replaces these bindings and the status bar.

### Workspaces

Projects lists sibling folders of this checkout when installed under your home directory.
Otherwise it starts from your home directory. To choose different locations on each
machine, put one root per line in `$XDG_CONFIG_HOME/tmux-sessions/projects` (default
`~/.config/tmux-sessions/projects`). Relative roots start at home. A colon-separated
`TMUX_PROJECTS` in the tmux server environment takes precedence. Doctor lists the roots.

Copy [profiles.example.json](profiles.example.json) to
`~/.config/tmux-sessions/profiles/Development.json` and edit the directories.
A minimal YAML profile in the same directory can look like this:

```yaml
name: Example
sessions:
  - name: code
    cwd: ~/
  - name: test
    cwd: ~
```

```sh
tmux-sessions open Development --attach
tmux-sessions save Friday
tmux-sessions restore Friday --attach
tmux-sessions project "$PWD" --attach
tmux-sessions worktree feature/test --attach
tmux-sessions theme Terminal       # follow the current terminal's ANSI palette (default)
tmux-sessions theme "Tokyo Night"   # save a fixed palette instead
```

Snapshots retain window names, pane directories, split layouts and active panes.
Directories under your home are stored with a leading tilde. Paths outside home
stay absolute. Check that the directories exist before restoring on another machine.
Restore only creates missing sessions. It does not replay commands, resume agent
conversations or recover unsaved editor buffers. Use compatible tmux versions.
A worktree starts from a committed revision. Local edits stay in the original tree.
Switching is blocked on dirty trees or when a detected agent is using the same tree.

### Agent handoffs

```sh
tmux-sessions agents --json
tmux-sessions launch agy --cwd ~/code/api
tmux-sessions assign %4 --task task.md
tmux-sessions send %5 "Please review the last commit"
tmux-sessions history
tmux-sessions wait %4 --timeout 600
tmux-sessions result %4
```

Launch opens an agent in a new window of the current session, or of `--session NAME`,
waits until it accepts input and prints its pane ID. Agy and Qwen start in their own
`auto` approval mode. Launch never passes a flag that turns approvals off. Wait returns
early when the agent sits at an approval prompt.

Use the current pane ID or a unique agent or session name. Assign returns a task ID
and asks the recipient to call `tmux-sessions finish TASK_ID "summary and checks"`.
The Tasks tab also supports manual completion. Wait and result accept the exact ID.
An idle screen never counts as a successful result. If a recipient cannot run the
CLI, use Finish. Any process running as the same user can record a result.

The detector recognizes Claude, Codex, Qwen, Agy, Gemini, Aider and OpenCode. It
checks foreground processes and estimates WAIT, RUN or IDLE from the last 15 nonempty
lines and title. These estimates can be wrong. Assign and send refuse when the
input box holds unsent text. `--process PID` also refuses when another process has
taken over the pane. Assign requires an idle agent. If other agents have the same Git
worktree open, the task tells the recipient to stay within its named files and leave
branches, stashes and commits alone. Open a worktree when two agents must edit the same
files. Reply sends plain text to an idle or working agent. Approval always happens in the target pane.
The legacy --approve option only navigates to a waiting agent. Blind approval keys
have been removed. Desktop notifications use notify-send or osascript. Set
TMUX_SESSIONS_QUIET=1 in the tmux server environment to silence them.

CPU and RAM estimates sum process-tree CPU percentages and resident memory from ps.
Shared memory may count more than once. The Git badge shows ahead, behind and changed
entries. Layouts and tasks live under ~/.local/state/tmux-sessions and respect
XDG_STATE_HOME. Task text and results are local plaintext files with mode 0600.
Do not put credentials in assignments. Copy can also update your system clipboard.

### Testing

```sh
python3 -B -m unittest discover tests -v
shellcheck *.sh
```

The integration tests use temporary sockets and synthetic agents.

## Optional mouse setup

tmux's default mouse handling clears a selection as soon as you release the button and
closes the right-click menu on release. `mouse.conf` makes it behave like a normal
terminal: drag to select (copied, stays highlighted), click to clear, middle click to
paste, and a right-click menu that stays open (paste, copy word/line, split, zoom, kill,
switch/new/rename session). Shift + drag still uses the terminal's own selection.

In Codex, Claude, Qwen, Agy and OpenCode, drag to copy and right-click to
split even with text selected. Node and Bun panes use the same bindings
because some agents appear under their runtime name. For a different app
that needs its own mouse handling, run `tmux set -p @terminal_mouse 0` in
that pane. Use `1` to force terminal selection or `tmux set -pu @terminal_mouse`
to restore automatic detection.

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
