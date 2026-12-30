"""Shared tmux snapshot, task handoffs and git safety checks."""

import hashlib
import json
import os
import re
import shlex
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import time
import uuid
from pathlib import Path

HOME = Path.home()
CONFIG = Path(os.getenv("XDG_CONFIG_HOME") or HOME / ".config") / "tmux-sessions"
STATE = Path(os.getenv("XDG_STATE_HOME") or HOME / ".local/state") / "tmux-sessions"
AGENTS = {"codex", "claude", "qwen", "agy", "gemini", "opencode", "aider"}
# Start each CLI in its own guarded auto mode. OpenCode has none: --auto approves all that its config does not deny.
LAUNCH = {
    "agy": ["agy", "--mode", "auto"],
    "claude": ["claude"],
    "codex": ["codex"],
    "opencode": ["opencode", "--auto"],
    "qwen": ["qwen", "--approval-mode", "auto"],
}
WAIT = re.compile(
    r"waiting for user confirmation|allow execution|^\s*[❯›>]?\s*1\. (yes|allow)\b|"
    r"enter (to )?(select|save|continue)\b|do you want to (proceed|make|create|allow)|"
    r"^\s*[❯›>]?\s*(1\. )?yes, i trust\b|enter (to )?confirm\b|press enter to continue|"
    r"would you like to run|[\[(]y/n[\])]|action required",
    re.IGNORECASE | re.MULTILINE,
)
# The footer of Agy's command list under a typed "/". It offers completions and asks nothing.
SUGGEST = re.compile(r"^.*\benter select\b.*\btab complete\b.*$", re.IGNORECASE | re.MULTILINE)
WORK = re.compile(
    r"esc to (interrupt|cancel|stop)|\besc (again to )?interrupt\b|ctrl.c to interrupt|^\W*initializing\.\.\."
    r"|^\s*[⠀-⣿]\s+\S",
    re.IGNORECASE | re.MULTILINE,
)
# The prompt sign of an input line. Qwen shows "*" in YOLO mode.
INPUT = re.compile(r"\s*[>❯›*]\s+")
FIELDS = [
    "session_id",
    "session_name",
    "window_id",
    "pane_id",
    "pane_current_command",
    "pane_current_path",
    "pane_pid",
    "pane_in_mode",
    "pane_title",
]
THEMES = {
    # background, panel, text, muted, focus, working, idle, waiting
    "Terminal": ("default", "colour8", "default", "colour8", "cyan", "yellow", "green", "red"),
    "Catppuccin": ("1e1e2e", "313244", "cdd6f4", "a6adc8", "89b4fa", "f9e2af", "a6e3a1", "f38ba8"),
    "Gruvbox": ("282828", "3c3836", "ebdbb2", "bdae93", "83a598", "fabd2f", "b8bb26", "fb4934"),
    "Nord": ("2e3440", "434c5e", "eceff4", "d8dee9", "88c0d0", "ebcb8b", "a3be8c", "bf616a"),
    "Tokyo Night": ("1a1b26", "292e42", "c0caf5", "a9b1d6", "7aa2f7", "e0af68", "9ece6a", "f7768e"),
}


def run(*args, check=True, data=None):
    p = subprocess.run(args, text=True, input=data, capture_output=True, errors="replace", check=False)
    if check and p.returncode:
        raise ValueError(p.stderr.strip() or f"{args[0]} failed")
    return p.stdout.rstrip("\n")


def tm(*args, **kw):
    return run("tmux", *args, **kw)


def git(cwd, *args, check=False):
    return run("git", "-C", cwd, *args, check=check) if shutil.which("git") else ""


def write(path, data):
    path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    with tempfile.NamedTemporaryFile(mode="w", dir=path.parent, delete=False) as out:
        json.dump(data, out, ensure_ascii=False, indent=2)
    os.replace(out.name, path)


def read(path, default=None):
    try:
        return json.loads(path.read_text())
    except (FileNotFoundError, json.JSONDecodeError):
        return default


def theme():
    name = read(CONFIG / "theme.json")
    return name if name in THEMES else "Terminal"


def server():
    identity = tm("display-message", "-p", "#{socket_path}:#{pid}:#{start_time}")
    return hashlib.sha256(identity.encode()).hexdigest()[:16]


def agy_state(pid):
    """Authoritative run state from Agy's open conversation SQLite DB, or '' when unavailable."""
    cid = ""
    if os.path.isdir("/proc/self/fd"):
        try:
            for fd in os.scandir(f"/proc/{pid}/fd"):
                try:
                    target = os.readlink(fd.path)
                except OSError:
                    continue
                m = re.search(r"/(?:presence|conversations)/([0-9a-f-]{36})\.(?:lock|db)$", target)
                if m:
                    cid = m.group(1)
                    break
        except OSError:
            pass
    else:
        raw = run("lsof", "-a", "-p", str(pid), "-Fn", check=False)
        m = re.search(r"^n.*/(?:presence|conversations)/([0-9a-f-]{36})\.(?:lock|db)$", raw, re.MULTILINE)
        if m:
            cid = m.group(1)
    if not cid:
        return ""
    db = HOME / ".gemini" / "antigravity-cli" / "conversations" / f"{cid}.db"
    if not db.is_file():
        return ""
    try:
        con = sqlite3.connect(f"file:{db}?mode=ro", uri=True, timeout=0.5)
        try:
            statuses = {row[0] for row in con.execute("SELECT DISTINCT status FROM steps WHERE status IN (1, 2, 8, 9, 11)")}
        finally:
            con.close()
    except sqlite3.Error:
        return ""
    if 9 in statuses:
        return "waiting"
    return "working" if statuses else "idle"


def codex_question(pid):
    """What Codex asked without stopping: {"at", "questions": [{"title", "options"}]}, or None.

    Its request_user_input_async returns at once and the turn goes on, so the screen says working, later idle.
    The question counts as open until the next message of the user in the session file, which Codex holds open.
    """
    found = []
    fd = Path(f"/proc/{pid}/fd")
    if fd.is_dir():
        for link in fd.glob("*"):
            try:
                found.append(os.readlink(link))
            except OSError:
                pass
    else:
        raw = run("lsof", "-a", "-p", str(pid), "-Fn", check=False)
        found = [line[1:] for line in raw.splitlines() if line.startswith("n")]
    files = {Path(x) for x in found if re.search(r"/sessions/.*/rollout-[^/]+\.jsonl$", x)}
    try:
        path = max(files, key=lambda p: p.stat().st_mtime, default=None)
        if not path:
            return None
        with path.open("rb") as f:
            f.seek(max(0, path.stat().st_size - 2_000_000))
            data = f.read()
    except OSError:
        return None
    if b"request_user_input_async" not in data:
        return None
    asked, at = [], ""
    for raw in reversed(data.split(b"\n")):
        if b"request_user_input_async" not in raw and b'"user"' not in raw:
            continue
        try:
            line = json.loads(raw)
            item = line["payload"]
            if item.get("type") == "message" and item.get("role") == "user":
                kinds = (item.get("internal_chat_message_metadata_passthrough") or {}).get("content_item_kinds")
                text = item["content"][0].get("text", "") if item.get("content") else ""
                # AGENTS.md and the environment are written as messages of the user too.
                if any(k.startswith("user.") for k in kinds) if kinds else not text.startswith(("<", "# AGENTS.md")):
                    break
            elif item.get("type") == "function_call" and item.get("name") == "request_user_input_async":
                new = [{"title": str(q["title"]), "options": [str(o) for o in q.get("options") or []]}
                       for q in json.loads(item["arguments"])["questions"]]
                asked, at = new + asked, at or line["timestamp"]
        except (ValueError, KeyError, TypeError, AttributeError, IndexError):
            continue
    return {"at": at, "questions": asked} if asked else None


def state_of(screen, title):
    tail = "\n".join([line for line in screen.splitlines() if line.strip()][-15:])
    if WAIT.search(SUGGEST.sub("", tail)):
        return "waiting"
    if WORK.search(tail) or re.match("[⠀-⣿]", title):
        return "working"
    return "idle" if tail else "unknown"


def process_table():
    # Keep only process identity and resource totals. Never persist command arguments.
    table = {}
    # Darwin truncates comm to the first 16 characters of the executable path.
    command = "ucomm" if sys.platform == "darwin" else "comm"
    fields = f"pid=,ppid=,pgid=,tpgid=,pcpu=,rss=,{command}=,args="
    for line in run("ps", "-Ao", fields, check=False).splitlines():
        parts = line.split(None, 7)
        if len(parts) != 8:
            continue
        pid, parent, group, foreground, cpu, rss, comm, argv = parts
        name = Path(comm).name
        if name in ("node", "nodejs", "bun", "python", "python3", "Python"):
            script = next((x for x in argv.split()[1:] if not x.startswith("-")), "")
            if Path(script).stem in AGENTS:
                name = Path(script).stem
            elif "/@qwen-code/qwen-code/" in script:
                name = "qwen"
            elif "/@anthropic-ai/claude-code/" in script:
                name = "claude"
        try:
            table[pid] = (parent, group, foreground, float(cpu.replace(",", ".")), int(rss), name)
        except ValueError:
            continue
    return table


def resources(table, pid, cmd):
    cpu = rss = 0
    agent = cmd if cmd in AGENTS else ""
    leader = pid
    children = [pid]
    seen = set()
    foreground = table.get(pid, (None, None, None))[2]
    while children:
        child = children.pop()
        if child in seen or child not in table:
            continue
        seen.add(child)
        _, group, _, pcpu, kb, name = table[child]
        cpu += pcpu
        rss += kb
        if group == foreground and name in AGENTS:
            agent, leader = name, child
        children.extend(k for k, v in table.items() if v[0] == child)
    return agent, leader, round(cpu, 1), round(rss / 1024, 1)


def capture(pid):
    return tm("capture-pane", "-p", "-t", pid, check=False)


def repo_info(path):
    root = git(path, "rev-parse", "--show-toplevel")
    if not root:
        return "", "", ""
    lines = git(root, "--no-optional-locks", "status", "--porcelain", "--branch").splitlines()
    branch = git(root, "symbolic-ref", "--short", "-q", "HEAD") or git(root, "rev-parse", "--short", "HEAD")
    ahead = re.findall(r"(ahead|behind) (\d+)", lines[0] if lines else "")
    info = " ".join(("↑" if k == "ahead" else "↓") + n for k, n in ahead)
    return root, branch, (info + (f" Δ{len(lines) - 1}" if len(lines) > 1 else "")).strip()


def panes(detail=True, only=None):
    """All panes, or just one: reading every screen and repository takes about a second."""
    fmt = "\t".join("#{" + k + "}" for k in FIELDS)
    raw = tm("list-panes", "-a", "-F", fmt, check=False)
    table = process_table()
    rows = []
    repos = {}
    for line in raw.splitlines():
        fields = line.split("\t", len(FIELDS) - 1)
        if len(fields) != len(FIELDS):
            continue
        sid, session, wid, pid, cmd, cwd, shell, mode, title = fields
        if only and pid != only:
            continue
        agent, leader, cpu, ram = resources(table, shell, cmd)
        state = state_of(capture(pid), title) if agent else "terminal"
        if agent == "agy":
            db_state = agy_state(leader)
            if db_state == "waiting" or (db_state == "working" and state != "waiting"):
                state = db_state
        row = {
            "sid": sid,
            "session": session,
            "wid": wid,
            "pane_id": pid,
            "command": cmd,
            "cwd": cwd,
            "agent": agent,
            "process": leader,
            "title": title,
            "state": state,
            "cpu": cpu,
            "memory_mb": ram,
            "blocked": mode != "0",
        }
        if agent == "codex" and (question := codex_question(leader)):
            row["question"] = question  # beside the state: an answer goes to a working agent as a message
        if detail:
            if cwd not in repos:
                repos[cwd] = repo_info(cwd)
            row["root"], row["branch"], row["git"] = repos[cwd]
        rows.append(row)
    if detail:
        for row in rows:
            row["shared"] = [
                p["pane_id"]
                for p in rows
                if row["root"] and p["root"] == row["root"] and p["pane_id"] != row["pane_id"] and p["agent"]
            ]
    return rows


def agents(rows):
    priority = ["waiting", "working", "idle", "unknown"]
    return sorted([p for p in rows if p["agent"]], key=lambda p: priority.index(p["state"]))


def find_agent(target, rows):
    hits = [p for p in agents(rows) if target in (p["pane_id"], p["session"], p["agent"])]
    if len(hits) != 1:
        raise ValueError("Choose one active agent by pane ID (%N)")
    return hits[0]


def jump(row):
    tm("switch-client", "-t", row["sid"])
    tm("select-window", "-t", row["wid"])
    tm("select-pane", "-t", row["pane_id"])


def diff(path):
    if not git(path, "rev-parse", "--show-toplevel"):
        return "Outside a Git repository"
    lines = [git(path, "--no-optional-locks", "status", "-sb")]
    for label, opts in [("Staged", ["--cached"]), ("Unstaged", [])]:
        result = git(path, "diff", "--no-ext-diff", "--no-textconv", *opts)
        lines.extend(["", label, "\n".join(result.splitlines()[:120]) or "No changes"])
    return "\n".join(lines)


def switch_branch(root, branch, current):
    if not root:
        raise ValueError("Outside a Git repository")
    others = [p["pane_id"] for p in agents(panes()) if p["root"] == root]
    if others:
        raise ValueError("Agent on this worktree: " + ", ".join(others) + ". Use New worktree.")
    if git(root, "status", "--porcelain", check=True):
        raise ValueError("Uncommitted changes. Use New worktree or commit first.")
    if git(root, "rev-parse", "HEAD", check=True) != current:
        raise ValueError("HEAD changed. Refresh first.")
    git(root, "switch", "--", branch, check=True)


def worktree(root, branch, base="HEAD"):
    if not root or not re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9_./-]*", branch):
        raise ValueError("Choose a valid repository and branch name")
    git(root, "check-ref-format", "--branch", branch, check=True)
    dest = Path(root).parent / (Path(root).name + "-" + branch.replace("/", "-"))
    if dest.exists():
        raise ValueError("Destination already exists: " + str(dest))
    git(root, "worktree", "add", "-b", branch, str(dest), base, check=True)
    return dest


def task_dir():
    return STATE / "tasks" / server()


def history(all_servers=False):
    files = (STATE / "tasks").glob("*/*.json") if all_servers else task_dir().glob("*.json")
    return sorted([v for f in files if (v := read(f))], key=lambda item: item["started"], reverse=True)


def task_for(target):
    if re.fullmatch(r"[a-f0-9]{12}", target):
        for item in history(True):
            if item["id"] == target:
                return item
    tasks = history()
    hits = [item for item in tasks if target in (item["pane_id"], item["agent"], item["session"])]
    if not hits or len({t["pane_id"] for t in hits}) != 1:
        raise ValueError("Choose a task ID or an unambiguous pane")
    return hits[0]


def complete(item, result):
    if not result.strip():
        raise ValueError("Result cannot be empty")
    if not re.fullmatch("[a-f0-9]{16}", item["server"]) or not re.fullmatch("[a-f0-9]{12}", item["id"]):
        raise ValueError("Invalid task record")
    path = STATE / "tasks" / item["server"] / (item["id"] + ".json")
    if not path.exists() or read(path)["status"] != "assigned":
        raise ValueError("Task already closed")
    write(path, dict(item, result=result, status="done", finished=time.time()))


def typed(line, cursor):
    """Text between the input prompt and the cursor. Placeholders sit after the cursor."""
    prompt = INPUT.match(line)
    return line[prompt.end() : cursor].strip() if prompt else ""


def boxed(lines):
    """Text in the input box, for when the cursor is elsewhere: Qwen hides it and parks it below the box."""
    rules = [i for i, line in enumerate(lines) if re.match(r"\s*─{20,}", line)][-2:]
    box = lines[rules[0] + 1 : rules[1]] if len(rules) == 2 else []
    prompt = INPUT.match(box[0] + " ") if box else None
    if not prompt:
        return ""
    text = "\n".join([box[0][prompt.end() :], *box[1:]]).strip(" \n\xa0\u200b")
    return "" if text.startswith("Type your message") else text


def draft(pid):
    x, y = map(int, tm("display-message", "-p", "-t", pid, "#{cursor_x} #{cursor_y}").split())
    lines = capture(pid).splitlines()
    if y < len(lines) and INPUT.match(lines[y] + " "):
        return typed(lines[y], x)
    return boxed(lines)


def needs_answer(task):
    """True when the task's agent sits at an approval prompt on this tmux server."""
    if task["server"] != server():
        return False
    row = next((p for p in panes(False) if p["pane_id"] == task["pane_id"]), None)
    return bool(row and row["agent"] and row["state"] == "waiting")


def launch(agent, cwd=None, session=None, timeout=60):
    """Open an agent in a new window and return its pane ID once it accepts input."""
    if agent not in LAUNCH:
        raise ValueError("Choose " + ", ".join(LAUNCH))
    if not shutil.which(agent):
        raise ValueError(agent + " is not on PATH")
    path = Path(cwd or os.getcwd()).expanduser().resolve()
    if not path.is_dir():
        raise ValueError("Folder not found: " + str(path))
    if session:
        target = "=" + session + ":"
    else:
        target = tm("display-message", "-p", "-t", os.getenv("TMUX_PANE", ""), "#{session_id}") + ":"
    # The tmux server can have an older PATH than the caller (nvm, ~/.local/bin).
    opts = ["-P", "-F", "#{pane_id}", "-n", agent, "-c", str(path), "-e", "PATH=" + os.environ["PATH"]]
    if not session:
        opts.append("-d")  # stay on the caller's window; a named session opens on its new agent
    pid = tm("new-window", *opts, "-t", target, shlex.join(LAUNCH[agent]))
    until = time.monotonic() + timeout
    ready = 0
    while time.monotonic() < until:
        time.sleep(1)
        rows = panes(False)
        if not any(p["pane_id"] == pid for p in rows):
            raise ValueError(agent + " exited at startup")
        row = next((p for p in agents(rows) if p["pane_id"] == pid), None)
        if row and row["state"] == "waiting":
            raise ValueError(f"{agent} opened in {pid} and asks a question. Answer it there.")
        # A splash screen also looks idle, so want three quiet reads in a row.
        ready = ready + 1 if row and row["state"] == "idle" else 0
        if ready == 3:
            return pid
    raise ValueError(f"{agent} opened in {pid} but is not ready yet. Check that pane.")


def deliver(row, text, assign=False):
    # Assign needs an idle agent. A message may also reach a working one, whose CLI takes it as
    # follow-up input. Never submit into an approval prompt: Enter would answer it.
    if not text.strip() or len(text) > 32000 or re.search(r"[\x00-\x08\x0b-\x1f\x7f]", text):
        raise ValueError("Use plain text, up to 32000 characters")
    pid = row["pane_id"]
    # Only a task needs to know who else has the tree open.
    fresh = find_agent(pid, panes(only=None if assign else pid))
    if any(fresh[k] != row[k] for k in ("process", "agent", "cwd", "branch")):
        raise ValueError("Agent or worktree changed")
    if fresh["blocked"]:
        raise ValueError(f"{pid} is in tmux copy mode. Leave it first.")
    if fresh["state"] not in (("idle",) if assign else ("idle", "working")):
        raise ValueError(f"{pid} is {fresh['state']}, not idle.")
    if draft(pid):
        raise ValueError(f"{pid} has unsent text in its input line. Send or clear it there first.")
    item = None
    if assign:
        for t in history():
            # A task whose agent has since exited no longer holds the pane.
            same = t.get("process", fresh["process"]) == fresh["process"]
            if t["pane_id"] == pid and t["status"] == "assigned" and same:
                raise ValueError(f"{pid} still has task {t['id']} open. Wait for it or finish it first.")
        key = uuid.uuid4().hex[:12]
        item = {k: fresh[k] for k in ("pane_id", "agent", "session", "cwd", "branch", "process")}
        item.update(id=key, text=text, started=time.time(), status="assigned", server=server())
        if fresh["shared"]:
            text += (
                f"\n\nOther agents have this working tree open ({', '.join(fresh['shared'])}). Change only the "
                "files this task names. Do not switch branches, stash, reset, clean or commit."
            )
        # Agy runs commands with a PATH that lacks ~/.local/bin.
        cli = shlex.quote(shutil.which("tmux-sessions") or str(Path(__file__).with_name("tmux-sessions.sh")))
        text += f"\n\nOn completion, report the result with: {cli} finish {key} 'summary and checks'"
        write(task_dir() / (key + ".json"), item)
    try:
        buf = "handoff-" + uuid.uuid4().hex
        tm("load-buffer", "-b", buf, "-", data=text)
        tm("paste-buffer", "-p", "-d", "-b", buf, "-t", pid)
        time.sleep(0.15)
        after = find_agent(pid, panes(False, pid))
        if (
            after["process"] != row["process"]
            or after["blocked"]
            or after["agent"] != row["agent"]
            or after["state"] not in ("idle", "working")
        ):
            raise ValueError("Agent changed during paste")
        tm("send-keys", "-t", pid, "Enter")
    except (ValueError, OSError):
        if item:
            write(task_dir() / (key + ".json"), dict(item, status="failed"))
        raise
    return item
