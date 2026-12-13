"""Mouse-first tmux workspace browser. Uses only the Python standard library."""

import curses as c
import os
import re
import shutil
import textwrap
import time
import unicodedata
from pathlib import Path

import team
import workspace
from sessions import apply_theme
from team import CONFIG, STATE, THEMES, git, tm

TABS = ("Sessions", "Agents", "Tasks", "Projects", "Layouts", "Git", "Tools")
BG, PANEL, TEXT, MUTED, FOCUS, WORK, OK, WAIT = range(8)
ACTIVE, BUTTON, SELECTED, REF = range(8, 12)
TAB_COLORS = dict(zip(TABS, (FOCUS, OK, WORK, FOCUS, REF, REF, TEXT)))
STATES = {
    "waiting": ("WAIT", WAIT),
    "working": ("RUN", WORK),
    "idle": ("IDLE", OK),
    "terminal": ("SHELL", MUTED),
    "unknown": ("?", MUTED),
    "assigned": ("OPEN", WORK),
    "done": ("DONE", OK),
    "failed": ("FAILED", WAIT),
}


def fit(text, width):
    out = ""
    used = 0
    for char in str(text):
        if not char.isprintable():
            char = " "
        n = 2 if unicodedata.east_asian_width(char) in "WF" else 1
        if used + n > width:
            return out[:-1] + "…" if out else ""
        used += n
        out += char
    return out


def preview_style(tab, diff, index, line):
    if line.startswith("Shared worktree"):
        return WAIT, True
    if index == 0 and tab in ("Sessions", "Agents", "Git", "Projects"):
        return FOCUS, True
    if (index == 1 and tab in ("Sessions", "Agents")) or (index == 2 and tab == "Tasks"):
        return REF, False
    if diff or tab == "Projects":
        if line.startswith("## "):
            return REF, True
        if line.startswith(("diff --git ", "--- ", "+++ ", "@@")):
            return FOCUS, True
        if line in ("Staged", "Unstaged") or line.startswith("index "):
            return WORK, True
        if line.startswith("+"):
            return OK, False
        if line.startswith("-"):
            return WAIT, False
        if re.match(r"^[ MADRCU?]{2} ", line) and line[:2].strip():
            if "D" in line[:2] or "U" in line[:2]:
                return WAIT, False
            return (OK if line[1] == " " else WORK), False
    return TEXT, False


def since(start):
    minutes = int((time.time() - start) / 60)
    return f"{minutes // 60}h {minutes % 60:02d}m" if minutes > 59 else f"{minutes}m"


def copy_text(text):
    tm("load-buffer", "-", data=text)
    for binary, args, display in (
        ("wl-copy", [], "WAYLAND_DISPLAY"),
        ("xclip", ["-selection", "clipboard"], "DISPLAY"),
        ("pbcopy", [], None),
    ):
        if shutil.which(binary) and (not display or os.getenv(display)):
            team.run(binary, *args, data=text)
            return "Copied to clipboard"
    return "Copied to tmux buffer"


class Dashboard:
    def __init__(self, screen, tab):
        self.screen = screen
        self.tab = tab
        self.current = os.environ.get("TMUX_PANE") or tm("display-message", "-p", "#{pane_id}")
        self.query = self.notice = ""
        self.idx = self.offset = self.scroll = 0
        self.preview_diff = self.stop = False
        self.pending = None
        self.items = []
        self.setup()
        self.refresh()

    def setup(self):
        c.curs_set(0)
        c.mousemask(c.ALL_MOUSE_EVENTS)
        c.mouseinterval(100)
        c.set_escdelay(35)
        self.screen.timeout(1400)
        self.screen.keypad(True)
        self.native = False
        if c.has_colors():
            name = team.theme()
            palette = THEMES[name]
            self.native = name == "Terminal"
            if self.native:
                try:
                    c.use_default_colors()
                except c.error:
                    self.native = False

            def color(i):
                if self.native:
                    muted = 8 if c.COLORS >= 16 else -1
                    return (-1, muted, -1, muted, c.COLOR_CYAN, c.COLOR_YELLOW, c.COLOR_GREEN, c.COLOR_RED)[i]
                if c.COLORS < 256 or name == "Terminal":
                    return [0, 0, 7, 7, 6, 3, 2, 1][i]
                r, g, b = [int(palette[i][j : j + 2], 16) for j in (0, 2, 4)]
                levels = (0, 95, 135, 175, 215, 255)
                cube = [min(range(6), key=lambda n: abs(levels[n] - v)) for v in (r, g, b)]
                gray = min(23, max(0, round(((r + g + b) / 3 - 8) / 10)))
                if sum((8 + gray * 10 - v) ** 2 for v in (r, g, b)) < sum(
                    (levels[n] - v) ** 2 for n, v in zip(cube, (r, g, b))
                ):
                    return 232 + gray
                return 16 + 36 * cube[0] + 6 * cube[1] + cube[2]

            for i in range(8):
                c.init_pair(i + 1, color(i), color(BG))
            surface = color(BG if self.native else PANEL)
            c.init_pair(ACTIVE + 1, color(FOCUS), color(BG))
            c.init_pair(BUTTON + 1, color(TEXT), surface)
            c.init_pair(SELECTED + 1, color(FOCUS), surface)
            c.init_pair(REF + 1, c.COLOR_MAGENTA if self.native else color(WORK), color(BG))
            self.screen.bkgd(" ", c.color_pair(TEXT + 1))

    def refresh(self):
        previous = self.selected()
        self.rows = team.panes()
        self.here = next((r for r in self.rows if r["pane_id"] == self.current), None)
        self.tasks = team.history(self.tab == "Tasks")
        items = []
        if self.tab in ("Sessions", "Agents"):
            rows = self.rows if self.tab == "Sessions" else team.agents(self.rows)
            for p in rows:
                task = next(
                    (t for t in self.tasks if t["pane_id"] == p["pane_id"] and t["status"] == "assigned"),
                    None,
                )
                label = p["agent"] or p["command"]
                mark = "• " if p["pane_id"] == self.current else ""
                title = f"{mark}{p['session']}  /  {label}  {p['pane_id']}"
                sub = (
                    since(task["started"]) + " · " + task["text"].splitlines()[0]
                    if task
                    else Path(p["cwd"]).name + "  " + p["branch"] + " " + p["git"]
                )
                if p["shared"]:
                    sub = "Shared · " + sub
                items.append((p["pane_id"], title, sub, p["state"], p))
        elif self.tab == "Tasks":
            for t in self.tasks:
                items.append(
                    (t["id"], t["agent"] + "  /  " + t["session"], t["text"].splitlines()[0], t["status"], t)
                )
        elif self.tab == "Projects":
            for path in workspace.project_dirs():
                items.append((str(path), path.name, str(path.parent), "", path))
        elif self.tab == "Layouts":
            for path in workspace.locations():
                items.append(
                    (
                        str(path),
                        path.stem,
                        "Saved layout" if path.parent == STATE / "layouts" else "Profile",
                        "",
                        path,
                    )
                )
        elif self.tab == "Git":
            root = self.here["root"] if self.here else ""
            if root:
                self.head = git(root, "rev-parse", "HEAD")
                for line in git(
                    root,
                    "for-each-ref",
                    "--sort=-committerdate",
                    "--format=%(refname:short)%09%(committerdate:relative)%09%(subject)",
                    "refs/heads/",
                ).splitlines():
                    branch, date, subject = line.split("\t", 2)
                    items.append(
                        (
                            branch,
                            branch,
                            date + " · " + subject,
                            "idle" if branch == self.here["branch"] else "",
                            branch,
                        )
                    )
        else:
            for key, sub in [
                ("Doctor", "Environment and dependencies"),
                ("Save layout", "All sessions and pane directories"),
                ("New session", "Start in the current folder"),
                ("New worktree", "Isolate changes on a fresh branch"),
            ]:
                items.append((key, key, sub, "", key))
            for t, desc in zip(
                TABS,
                (
                    "Switch or split a pane",
                    "Assign, reply or review a prompt",
                    "Read results and finish work",
                    "Open a project folder",
                    "Restore a workspace",
                    "Compare and switch branches",
                ),
            ):
                items.append(("go " + t, t, desc, "", t))
            for name in sorted(team.AGENTS):
                if shutil.which(name):
                    items.append(("start " + name, "Start " + name, "Open in a new window", "", name))
            for name in THEMES:
                items.append(
                    (
                        "theme " + name,
                        name,
                        "Active theme" if name == team.theme() else "Apply theme",
                        "",
                        name,
                    )
                )
        self.items = [i for i in items if self.query.casefold() in (" ".join(i[:4])).casefold()]
        if previous:
            self.idx = next((n for n, i in enumerate(self.items) if i[0] == previous[0]), self.idx)
        self.idx = max(0, min(self.idx, len(self.items) - 1))
        self.preview = self.details()

    def selected(self):
        return self.items[self.idx] if self.items and self.idx < len(self.items) else None

    def details(self):
        item = self.selected()
        if not item:
            return (
                "No matches. Clear the search."
                if self.query
                else {
                    "Agents": "No agent detected. Open Tools to launch an installed agent.",
                    "Tasks": "Use Assign on an idle agent. Completed results will appear here.",
                    "Projects": "Set TMUX_PROJECTS to your projects directory.",
                    "Layouts": "Save the current layout or put JSON / YAML files in "
                    + str(CONFIG / "profiles"),
                    "Git": "Open Git from a pane in a repository.",
                }.get(self.tab, "No sessions")
            )
        key, title, sub, state, data = item
        if self.tab in ("Sessions", "Agents"):
            p = data
            prefix = (
                f"{p['cwd']}\n{p['branch']} {p['git']}    CPU {p['cpu']}%   RAM {p['memory_mb']:.0f} MiB\n"
            )
            if p["shared"]:
                prefix += "Shared worktree with " + ", ".join(p["shared"]) + "\n"
            if state == "waiting":
                prefix += "Open Review to answer in the original pane.\n"
            task = next((t for t in self.tasks if t["pane_id"] == key and t["status"] == "assigned"), None)
            if task:
                prefix += f"Task · {since(task['started'])} · {task['text'][:150]}\n"
            if self.preview_diff:
                return prefix + "\n" + team.diff(p["cwd"])
            lines = team.capture(key).rstrip().splitlines()
            return prefix + "\n" + "\n".join(lines[-max(4, self.screen.getmaxyx()[0] - 14) :])
        if self.tab == "Tasks":
            t = data
            stamp = time.strftime("%d %b %H:%M", time.localtime(t["started"]))
            return f"{key}   {stamp}   {since(t['started'])} ago\n{t['cwd']}\n{t['branch']}\n\nTask\n{t['text']}\n\nResult\n{t.get('result', 'No result recorded')}"
        if self.tab == "Projects":
            return (
                str(data)
                + "\n\n"
                + (git(key, "--no-optional-locks", "status", "-sb") or "Open in a dedicated session")
            )
        if self.tab == "Layouts":
            try:
                profile = workspace.load_profile(data)
                return "\n\n".join(
                    s["name"] + "\n" + "\n".join("  " + d for w in s["windows"] for d in w["panes"])
                    for s in profile["sessions"]
                )
            except (OSError, ValueError) as exc:
                return str(exc)
        if self.tab == "Git":
            root = self.here["root"]
            return (
                root
                + "\n\n"
                + (
                    team.diff(root)
                    if self.preview_diff
                    else git(root, "log", "-14", "--oneline", "--decorate", "refs/heads/" + key)
                )
            )
        if key == "Doctor":
            return "\n".join(workspace.doctor())
        if key.startswith("theme "):
            return (
                "Theme · "
                + title
                + "\n\nApplies to the dashboard and status bar.\n\nWAIT    Needs your input\nRUN     Agent is working\nIDLE    Ready for a task"
            )
        return title + "\n\n" + sub + "\n\n" + (self.here or {}).get("cwd", "")

    def actions(self):
        item = self.selected()
        if self.tab == "Layouts":
            return (["Restore"] if item else []) + ["Save layout"]
        if not item:
            return ["Tools"]
        key, _, _, state, data = item
        toggle = "Screen" if self.preview_diff else "Diff"
        if self.tab in ("Sessions", "Agents"):
            actions = ["Open", toggle]
            if state == "idle":
                actions += ["Assign", "Reply"]
            if state == "waiting":
                actions[0] = "Review"
            actions += ["Copy"]
            if data["root"]:
                actions += ["New worktree"]
            if self.tab == "Sessions":
                actions += ["Split right", "Split down", "Zoom"]
            return actions
        if self.tab == "Projects":
            return ["Open project"]
        if self.tab == "Tasks":
            return (["Finish"] if state == "assigned" else []) + ["Copy"]
        if self.tab == "Git":
            return ["Switch", "New worktree", "Log" if self.preview_diff else "Diff"]
        if key.startswith("theme "):
            return ["Apply theme"]
        if key.startswith("start "):
            return ["Launch"]
        if key.startswith("go "):
            return ["Open tab"]
        return ["Refresh" if key == "Doctor" else key]

    def draw(self):
        h, w = self.screen.getmaxyx()
        self.screen.erase()
        self.hits = []
        self.divider, self.preview_top = w, h

        def put(y, x, text, color=TEXT, width=None, bold=False, reverse=False):
            if y < 0 or x < 0 or y >= h or x >= w - 1:
                return
            attr = c.color_pair(color + 1) if c.has_colors() else 0
            if color == ACTIVE or reverse:
                attr |= c.A_REVERSE
            try:
                self.screen.addstr(
                    y,
                    x,
                    fit(text, min(w - x - 1, width if width is not None else w)),
                    attr | (c.A_BOLD if bold else 0),
                )
            except c.error:
                pass

        def button(y, x, label, action, active=False):
            s = " " + label + " "
            color = TAB_COLORS.get(label, FOCUS if label in ("Diff", "Log", "Screen", "Refresh") else BUTTON)
            put(y, x, s, ACTIVE if active else color, bold=active)
            self.hits.append((y, x, y, x + len(s) - 1, action))
            return x + len(s) + 1

        if h < 13 or w < 44:
            put(1, 1, "Enlarge to 44 × 13 or press Esc", WAIT)
            button(3, 1, "Close", "Close")
            self.screen.refresh()
            return
        put(0, 1, "WORKSPACE", FOCUS, bold=True)
        put(0, 13, team.theme() + "   /   " + str(len(self.rows)) + " panes", MUTED, w - 24)
        button(0, w - 10, "Close", "Close")
        y, x = 2, 1
        for t in TABS:
            if x + len(t) + 3 >= w:
                y += 1
                x = 1
            x = button(y, x, t, "tab:" + t, t == self.tab)
        y += 1
        button(y, 1, "Find", "Find")
        if self.query:
            button(y, 8, "Clear", "Clear")
        count = "1 entry" if len(self.items) == 1 else f"{len(self.items)} entries"
        put(y, 16 if self.query else 9, self.query or count, MUTED, w - 28)
        button(y, w - 11, "Refresh", "Refresh")
        if w >= 82:
            x = min(56, max(34, int(w * 0.42))) + 2
            preview_name = {
                "Tools": "Details",
                "Tasks": "Task & result",
                "Git": "Commit history",
                "Layouts": "Directories",
                "Projects": "Repository",
            }.get(self.tab, "Live preview")
            put(y, x, "Working tree" if self.preview_diff else preview_name, FOCUS, w - x - 12, True)
        start = y + 2
        actions = self.actions()
        action_rows = [[]]
        size = 1
        for a in actions:
            if size + len(a) + 3 >= w:
                action_rows.append([])
                size = 1
            action_rows[-1].append(a)
            size += len(a) + 3
        end = h - 2 - len(action_rows)
        split = w >= 82
        self.divider = min(56, max(34, int(w * 0.42))) if split else w
        list_end = end if split else start + max(2, (end - start) // 2)
        self.capacity = max(1, (list_end - start) // 2)
        self.offset = max(0, min(self.offset, self.idx))
        if self.idx >= self.offset + self.capacity:
            self.offset = self.idx - self.capacity + 1
        for i, item in enumerate(self.items[self.offset : self.offset + self.capacity]):
            _key, title, sub, state, data = item
            pos = start + 2 * i
            selected = i + self.offset == self.idx
            if selected:
                for line in (pos, pos + 1):
                    put(line, 1, " " * (self.divider - 3), BUTTON)
            tag, color = STATES.get(state, ("", MUTED))
            title_color = SELECTED if selected else TEXT
            if self.tab == "Git":
                title_color = OK if state else REF
                tag = "HEAD" if state else ""
            elif self.tab == "Projects":
                title_color = FOCUS
            put(pos, 1, "▸" if selected else " ", FOCUS)
            width = self.divider - (13 if tag else 6)
            put(pos, 3, title, title_color, width, bold=True, reverse=selected and self.native)
            put(pos, self.divider - 9, tag, color, 7, True)
            put(pos + 1, 3, sub, MUTED, self.divider - 6)
            if self.tab in ("Sessions", "Agents") and data["branch"]:
                suffix = f"{data['branch']} {data['git']}"
                if sub.endswith("  " + suffix):
                    prefix = sub[:-len(suffix)]
                    offset = sum(2 if unicodedata.east_asian_width(ch) in "WF" else 1 for ch in prefix)
                    put(pos + 1, 3 + offset, suffix, REF, self.divider - 6 - offset)
            self.hits.append((pos, 1, pos + 1, self.divider - 2, i + self.offset))
        if not self.items:
            put(start, 2, "Nothing here yet", MUTED)
        px = self.divider + 2 if split else 2
        py = start if split else list_end + 1
        self.preview_top = py
        if split:
            for line in range(start, end):
                put(line, self.divider, "│", PANEL)
        lines = []
        for index, line in enumerate(self.preview.expandtabs(4).splitlines()):
            color, bold = preview_style(self.tab, self.preview_diff, index, line)
            if (
                self.tab == "Tools"
                and self.selected()
                and self.selected()[0].startswith("theme ")
                and index in (4, 5, 6)
            ):
                color = (WAIT, WORK, OK)[index - 4]
            parts = textwrap.wrap(line, max(10, w - px - 2), replace_whitespace=False) or [""]
            lines.extend((part, color, bold) for part in parts)
        self.scroll = min(self.scroll, max(0, len(lines) - (end - py)))
        for n, (line, color, bold) in enumerate(lines[self.scroll : self.scroll + max(0, end - py)]):
            put(py + n, px, line, color, bold=bold)
            if self.tab == "Git" and not self.preview_diff:
                commit = re.match(r"^([0-9a-f]{7,40})\b( \([^)]*\)?)?", line)
                if commit:
                    put(py + n, px, commit[1], WORK, bold=True)
                    if commit[2]:
                        put(py + n, px + len(commit[1]), commit[2], REF)
        for i, row in enumerate(action_rows):
            x = 1
            for action in row:
                x = button(end + 1 + i, x, action, action, action == actions[0])
        if self.pending:
            put(h - 1, 1, " " * w)
            button(h - 1, 1, "Confirm", "Confirm", True)
            button(h - 1, 11, "Cancel", "Cancel")
            put(h - 1, 21, self.pending[0], WORK)
        else:
            put(
                h - 1,
                1,
                self.notice or "Click to select · Double-click to open · Wheel to scroll",
                WORK if self.notice else MUTED,
            )
        self.screen.refresh()

    def prompt(self, label):
        h, w = self.screen.getmaxyx()
        self.screen.move(h - 1, 0)
        self.screen.clrtoeol()
        prefix = fit(label + " › ", w // 2)
        self.screen.addstr(h - 1, 0, prefix)
        self.screen.timeout(-1)
        c.curs_set(1)
        value = ""
        try:
            while True:
                self.screen.move(h - 1, len(prefix))
                self.screen.clrtoeol()
                self.screen.addstr(value[-max(1, w - len(prefix) - 4) :])
                key = self.screen.get_wch()
                if key in ("\n", "\r", c.KEY_ENTER):
                    return value.strip()
                if key in ("\x1b", c.KEY_RESIZE):
                    return ""
                if key in ("\b", "\x7f", c.KEY_BACKSPACE):
                    value = value[:-1]
                elif isinstance(key, str) and key.isprintable():
                    value += key
        finally:
            c.curs_set(0)
            self.screen.timeout(1400)

    def change(self, tab):
        self.tab = tab
        self.idx = self.offset = self.scroll = 0
        self.preview_diff = False
        self.query = ""
        self.items = []
        self.refresh()

    def act(self, action):
        self.notice = ""
        pending, self.pending = self.pending, None
        if action == "Close":
            self.stop = True
            return
        if action == "Confirm" and pending:
            pending[1]()
        elif action == "Cancel":
            return
        elif action.startswith("tab:") or action == "Tools":
            self.change(action.split(":")[-1])
            return
        elif action in ("Find", "Clear"):
            self.query = self.prompt("Search") if action == "Find" else ""
            self.scroll = self.idx = 0
        elif action in ("Diff", "Screen", "Log"):
            self.preview_diff = action == "Diff"
            self.scroll = 0
        elif action == "Save layout":
            name = self.prompt("Save all sessions as")
            if name:

                def save():
                    workspace.snapshot(name)
                    self.change("Layouts")
                    self.notice = "Layout saved"

                if workspace.named(STATE / "layouts", name).exists():
                    self.pending = ("Replace " + name + "?", save)
                else:
                    save()
        elif action == "New session":
            name = self.prompt("Session name")
            if name:
                tm("new-session", "-d", "-s", name, "-c", self.here["cwd"])
                self.change("Sessions")
        elif action == "New worktree":
            root = self.selected()[4]["root"] if self.tab in ("Sessions", "Agents") else self.here["root"]
            if not root:
                raise ValueError("Open from a Git repository")
            branch = self.prompt("New branch")
            base = "refs/heads/" + self.selected()[0] if self.tab == "Git" else "HEAD"
            if branch:

                def create():
                    path = team.worktree(root, branch, base)
                    workspace.project_session(path)
                    self.change("Sessions")
                    self.notice = "Created " + str(path)

                self.pending = (f"Create {branch} from {base}?", create)
        elif action != "Refresh" and self.selected():
            key, title, _, _, data = self.selected()
            if action in ("Open", "Review"):
                team.jump(data)
                self.stop = True
                return
            if action == "Open tab":
                self.change(data)
                return
            if action in ("Split right", "Split down", "Zoom"):
                team.jump(data)
                if action == "Zoom":
                    tm("resize-pane", "-Z", "-t", key)
                else:
                    tm(
                        "split-window",
                        "-h" if action == "Split right" else "-v",
                        "-t",
                        key,
                        "-c",
                        data["cwd"],
                    )
                self.stop = True
                return
            if action in ("Assign", "Reply"):
                if action == "Assign" and data["shared"]:
                    raise ValueError("Shared worktree. Choose New worktree before assigning.")
                text = self.prompt(action + " to " + title)
                if text:

                    def post():
                        item = team.deliver(data, text, action == "Assign")
                        self.notice = "Assigned " + item["id"] if item else "Message sent"

                    self.pending = (f"{action} {key} · {text}", post)
            elif action == "Finish":
                text = self.prompt("Result and checks")
                if text:
                    team.complete(data, text)
                    self.notice = "Result recorded"
            elif action == "Copy":
                self.notice = copy_text(
                    self.preview if self.tab == "Tasks" else "\n".join(team.capture(key).splitlines()[-60:])
                )
            elif action in ("Restore", "Open project"):
                name = (
                    workspace.open_profile(data) if action == "Restore" else workspace.project_session(data)
                )
                if action == "Open project":
                    tm("switch-client", "-t", "=" + name)
                    self.stop = True
                    return
                self.change("Sessions")
                self.notice = "Restored missing sessions"
            elif action == "Switch":
                root, head = self.here["root"], self.head
                self.pending = ("Switch to " + key + "?", lambda: team.switch_branch(root, key, head))
            elif action == "Apply theme":
                team.write(CONFIG / "theme.json", data)
                apply_theme(data)
                self.setup()
                self.notice = "Theme applied"
            elif action == "Launch":
                target, cwd = self.here["sid"], self.here["cwd"]

                def launch():
                    tm("new-window", "-t", target + ":", "-c", cwd, data)
                    self.stop = True

                self.pending = ("Start " + data + " in " + cwd + "?", launch)
        if not self.stop:
            self.refresh()

    def loop(self):
        while not self.stop:
            self.draw()
            try:
                try:
                    key = self.screen.get_wch()
                except c.error:
                    if not self.pending and self.tab in ("Sessions", "Agents", "Tasks"):
                        self.refresh()
                    continue
                if key == c.KEY_MOUSE:
                    _, x, y, _, mask = c.getmouse()
                    if mask & (c.BUTTON4_PRESSED | getattr(c, "BUTTON5_PRESSED", 0)):
                        delta = -1 if mask & c.BUTTON4_PRESSED else 1
                        if x >= self.divider or (
                            self.divider == self.screen.getmaxyx()[1] and y >= self.preview_top
                        ):
                            self.scroll = max(0, self.scroll + delta * 3)
                            continue
                        key = c.KEY_UP if delta < 0 else c.KEY_DOWN
                    elif mask & (c.BUTTON1_CLICKED | c.BUTTON1_DOUBLE_CLICKED | c.BUTTON1_PRESSED):
                        for y1, x1, y2, x2, action in reversed(self.hits):
                            if y1 <= y <= y2 and x1 <= x <= x2:
                                if isinstance(action, int):
                                    self.pending = None
                                    self.idx = action
                                    self.scroll = 0
                                    self.preview = self.details()
                                    if mask & c.BUTTON1_DOUBLE_CLICKED and self.actions()[0] in (
                                        "Open",
                                        "Review",
                                        "Open project",
                                        "Open tab",
                                    ):
                                        self.act(self.actions()[0])
                                else:
                                    self.act(action)
                                break
                        continue
                    else:
                        continue
                if key in ("\x1b", "q"):
                    self.act("Cancel" if self.pending else "Close")
                elif key in ("\n", "\r", c.KEY_ENTER):
                    self.act("Confirm" if self.pending else self.actions()[0])
                elif key in (c.KEY_DOWN, c.KEY_UP, "j", "k"):
                    self.idx = max(
                        0, min(len(self.items) - 1, self.idx + (1 if key in (c.KEY_DOWN, "j") else -1))
                    )
                    self.scroll = 0
                    self.pending = None
                    self.preview = self.details()
                elif key in (c.KEY_NPAGE, c.KEY_PPAGE):
                    self.scroll = max(0, self.scroll + (8 if key == c.KEY_NPAGE else -8))
                elif key in (c.KEY_LEFT, c.KEY_RIGHT):
                    self.act(
                        "tab:" + TABS[(TABS.index(self.tab) + (1 if key == c.KEY_RIGHT else -1)) % len(TABS)]
                    )
                elif key in ("/", "r", "\t", "\x0f", "\x0b"):
                    action = {
                        "/": "Find",
                        "r": "Refresh",
                        "\t": "Screen" if self.preview_diff else "Diff",
                        "\x0f": "Reply",
                        "\x0b": "Copy",
                    }[key]
                    if key == "\t" and self.tab == "Git" and self.preview_diff:
                        action = "Log"
                    if action in self.actions() or action in ("Find", "Refresh"):
                        self.act(action)
            except (ValueError, OSError, RuntimeError, KeyError, c.error) as exc:
                self.pending = None
                self.notice = str(exc)


def open_dashboard(tab):
    if tab not in TABS:
        raise ValueError("Choose " + ", ".join(TABS))
    c.wrapper(lambda screen: Dashboard(screen, tab).loop())
