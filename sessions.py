"""Command line and status-bar entry point."""

import argparse
import json
import os
import shutil
import subprocess
import sys
import time
from pathlib import Path

import team
import workspace
from team import CONFIG, STATE, THEMES, agents, find_agent, panes, read, tm, write


def tmux_colors(name):
    return THEMES[name] if name == "Terminal" else tuple("#" + value for value in THEMES[name])


def badge(rows):
    waiting = [r for r in rows if r["state"] == "waiting"]
    names = {r["pane_id"]: r["session"] for r in rows if r["state"] == "waiting" or r.get("question")}
    path = STATE / ("wait-" + team.server() + ".json")
    old = read(path, {})
    if old != names:
        write(path, names)
        new = [name for pid, name in names.items() if pid not in old]
        if new and not os.environ.get("TMUX_SESSIONS_QUIET"):
            message = ", ".join(new) + " needs input"
            cmd = []
            if shutil.which("notify-send"):
                cmd = ["notify-send", "-a", "tmux-sessions", "Agent waiting", "--", message]
            elif shutil.which("osascript"):
                cmd = [
                    "osascript",
                    "-e",
                    "on run argv",
                    "-e",
                    'display notification (item 1 of argv) with title "tmux-sessions"',
                    "-e",
                    "end run",
                    message,
                ]
            if cmd:
                subprocess.Popen(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    colors = tmux_colors(team.theme())
    out = []
    for state, label, color in [
        ("waiting", "WAIT", 7),
        ("working", "RUN", 5),
        ("idle", "IDLE", 6),
        ("unknown", "?", 3),
    ]:
        n = sum(r["state"] == state for r in rows)
        if n:
            text = f"{n} {label}"
            if state == "waiting":
                text = (
                    "WAIT " + waiting[0]["session"][:12].replace("#", "##") + (f" +{n - 1}" if n > 1 else "")
                )
            out.append(f"#[fg={colors[color]},bold]{text}#[default]")
    return " ".join(out)


def apply_theme(name):
    bg, panel, fg, muted, focus, _work, idle, wait = tmux_colors(name)
    active = f"fg={focus},reverse,bold" if name == "Terminal" else f"fg={bg},bg={focus},bold"
    for option, value in {
        "status-style": f"bg={bg},fg={fg}",
        "popup-style": f"bg={bg},fg={fg}",
        "popup-border-style": f"fg={focus}",
        "window-status-bell-style": f"fg={bg},bg={wait},bold",
        "pane-border-style": f"fg={panel}",
        "pane-active-border-style": f"fg={focus}",
        "status-left": f"#[{active}] ☰ #S #[default] ",
        "window-status-current-format": f"#[{active}] #I:#W #[default]",
        "@accent": focus,
        "@dim": muted,
        "@git": idle,
    }.items():
        tm("set", "-g", option, value)
    tm("refresh-client", "-S", check=False)


def main(argv):
    cmd, *args = argv
    if cmd == "ui":
        from dashboard import open_dashboard

        open_dashboard(args[0] if args else "Sessions")
    elif cmd == "doctor":
        print("\n".join(workspace.doctor()))
    elif cmd == "badge":
        print(badge(agents(panes(False))))
    elif cmd == "git-label":
        _, branch, counts = team.repo_info(args[0])
        print(("⎇ " + branch[:24] + " " + counts).strip().replace("#", "##") if branch else "Git")
    elif cmd == "theme":
        name = args[0] if args else team.theme()
        if name not in THEMES:
            raise ValueError("Choose " + ", ".join(THEMES))
        if args:
            write(CONFIG / "theme.json", name)
        apply_theme(name)
    elif cmd in ("agents", "--list", "--json", "--next"):
        rows = agents(panes())
        if cmd in ("agents", "--json"):
            tasks = team.history()
            for row in rows:
                task = next(
                    (
                        t
                        for t in tasks
                        if t["pane_id"] == row["pane_id"]
                        and t["status"] == "assigned"
                        # A task whose agent has since exited no longer holds the pane.
                        and t.get("process", row["process"]) == row["process"]
                    ),
                    None,
                )
                row["task_id"] = task["id"] if task else None
                row["task_started"] = task["started"] if task else None
        if cmd == "--json" or "--json" in args:
            print(json.dumps(rows, ensure_ascii=False, indent=2))
        elif cmd == "--next":
            current = tm("display-message", "-p", "#{pane_id}")
            for row in rows:
                if row["pane_id"] != current and row["state"] in ("waiting", "idle"):
                    team.jump(row)
                    return
            tm("display-message", "No other waiting or idle agents")
        else:
            for p in rows:
                print(
                    f"{p['pane_id']:5} {p['agent']:10} {p['state']:9} {p['session']:16} {p['branch']}  {p['cwd']}"
                )
                for q in p.get("question", {}).get("questions", []):
                    print("      asks: " + " ".join(q["title"].split()))
    elif cmd in ("assign", "send"):
        parser = argparse.ArgumentParser(prog="tmux-sessions " + cmd)
        parser.add_argument("target")
        group = parser.add_mutually_exclusive_group(required=True)
        group.add_argument("--task", type=Path)
        group.add_argument("message", nargs="?")
        parser.add_argument("--process", help="refuse unless the agent still has this process ID")
        options = parser.parse_args(args)
        text = options.task.read_text() if options.task else options.message
        one = options.target if cmd == "send" and options.target.startswith("%") else None
        row = find_agent(options.target, panes(only=one))
        if options.process and options.process != row["process"]:
            raise ValueError("Agent or worktree changed")
        item = team.deliver(row, text, cmd == "assign")
        if item:
            print(item["id"])
    elif cmd == "launch":
        parser = argparse.ArgumentParser(prog="tmux-sessions launch")
        parser.add_argument("agent", choices=sorted(team.LAUNCH))
        parser.add_argument("--cwd")
        parser.add_argument("--session", help="existing session (default: the current one)")
        opts = parser.parse_args(args)
        print(team.launch(opts.agent, opts.cwd, opts.session))
    elif cmd == "finish":
        if len(args) < 2:
            raise ValueError("finish TASK_ID 'summary and checks'")
        item = team.task_for(args[0])
        if args[0] != item["id"]:
            raise ValueError("Use the task ID to finish")
        team.complete(item, " ".join(args[1:]))
    elif cmd in ("wait", "result"):
        parser = argparse.ArgumentParser(prog="tmux-sessions " + cmd)
        parser.add_argument("task")
        parser.add_argument("--timeout", type=int, default=3600)
        opts = parser.parse_args(args)
        task = team.task_for(opts.task)
        until = time.monotonic() + opts.timeout
        asking = 0
        while cmd == "wait" and task["status"] == "assigned":
            if time.monotonic() >= until:
                raise ValueError("Timed out. Task still open.")
            time.sleep(1)
            asking = asking + 1 if team.needs_answer(task) else 0
            if asking == 5:
                raise ValueError(f"{task['pane_id']} asks for an approval. Answer it there, then wait again.")
            task = team.task_for(task["id"])
        print(task.get("result", task["status"]))
        if task["status"] != "done":
            return 1
    elif cmd == "history":
        for task in team.history(True):
            print(
                task["id"], task["status"], task["agent"], task["session"], task["text"].splitlines()[0][:65]
            )
    elif cmd in ("open", "restore", "save", "project", "worktree"):
        if not args:
            raise ValueError(cmd + " requires a name or path")
        if cmd == "save":
            print(workspace.snapshot(args[0]))
            return
        if cmd == "project":
            name = workspace.project_session(args[0])
        elif cmd == "worktree":
            name = workspace.project_session(team.worktree(team.repo_info(os.getcwd())[0], args[0]))
        else:
            name = workspace.open_profile(
                workspace.named(STATE / "layouts", args[0]) if cmd == "restore" else args[0]
            )
        if "--attach" in args:
            if os.environ.get("TMUX"):
                tm("switch-client", "-t", "=" + name)
            else:
                os.execlp("tmux", "tmux", "attach-session", "-t", "=" + name)
        print(name)
    elif cmd == "--preview" and args:
        pid = args[0]
        if len(args) > 1 and Path(args[1]).read_text().strip() == "diff":
            print(team.diff(tm("display-message", "-p", "-t", pid, "#{pane_current_path}")))
        else:
            print(team.capture(pid))
    elif cmd == "--approve":
        if not args:
            raise ValueError("Missing target")
        p = find_agent(args[0], panes(False))
        if p["state"] != "waiting":
            raise ValueError("No active approval prompt")
        team.jump(p)
    else:
        raise ValueError("Unknown command. See tmux-sessions --help")


if __name__ == "__main__":
    try:
        sys.exit(main(sys.argv[1:]))
    except (OSError, ValueError, KeyError, RuntimeError, IndexError) as exc:
        print(str(exc), file=sys.stderr)
        sys.exit(2)
    except KeyboardInterrupt:
        sys.exit(130)
