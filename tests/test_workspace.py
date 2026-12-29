"""Functional checks use only private sockets and synthetic terminals."""

import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
import dashboard
import team
import workspace


class State(unittest.TestCase):
    def test_git_preview_colors(self):
        for text, expected in (
            ("+added", dashboard.OK),
            ("-removed", dashboard.WAIT),
            ("+++ b/test.py", dashboard.FOCUS),
            ("@@ -1 +2 @@", dashboard.FOCUS),
            ("## main...origin/main", dashboard.REF),
            (" M file", dashboard.WORK),
            ("A  added", dashboard.OK),
            (" D deleted", dashboard.WAIT),
        ):
            with self.subTest(text=text):
                self.assertEqual(dashboard.preview_style("Git", True, 3, text)[0], expected)
        self.assertEqual(dashboard.preview_style("Projects", False, 2, "## dev")[0], dashboard.REF)
        self.assertEqual(dashboard.preview_style("Agents", False, 4, "- a note")[0], dashboard.TEXT)

    def test_portable_project_roots(self):
        with tempfile.TemporaryDirectory() as folder:
            cfg = Path(folder)
            root = cfg / "Örnek Projeler"
            project = root / "first"
            project.mkdir(parents=True)
            (cfg / "projects").write_text(f"# local search roots\n{root}\n{root}\n")
            with patch.object(workspace, "CONFIG", cfg), patch.dict(os.environ, {"TMUX_PROJECTS": ""}):
                self.assertEqual(list(workspace.project_dirs()), [project])
                with patch.dict(os.environ, {"TMUX_PROJECTS": str(project)}):
                    self.assertEqual(list(workspace.project_dirs()), [])

    def test_snapshot_paths_use_home(self):
        self.assertEqual(workspace.portable_path(str(Path.home() / "Code" / "repo")), "~/Code/repo")
        self.assertEqual(workspace.portable_path(str(Path.home())), "~")

    def test_states(self):
        self.assertEqual(team.state_of("Allow execution", ""), "waiting")
        self.assertEqual(team.state_of("ESC to interrupt", ""), "working")
        self.assertEqual(team.state_of("  ⬝⬝■■ esc interrupt      19.1K (4%)  ctrl+p commands", ""), "working")  # OpenCode
        self.assertEqual(team.state_of("Ready", ""), "idle")
        self.assertEqual(
            team.state_of("Do you trust it?\n> Yes, I trust this folder\n  No, exit", ""), "waiting"
        )
        self.assertEqual(team.state_of("  .  Initializing...", ""), "working")
        self.assertEqual(team.state_of("> 1. Sign in\n  Press enter to continue", ""), "waiting")
        menu = "Switch model\n> Wait until quota resets 2:04 PM\nKeyboard: ↑/↓ Navigate  enter Select  esc Close"
        self.assertEqual(team.state_of(menu, ""), "waiting")
        self.assertEqual(team.state_of("Select Model\n› 1. A\n  enter select · esc back", ""), "waiting")
        folder = "Trust this folder?\n\u203a 1. Trust and continue\n  2. Back\n\n  enter continue \u00b7 esc back \u00b7 ^c quit"  # Codex
        self.assertEqual(team.state_of(folder, ""), "waiting")
        typed = "> /model\n> /model  Set a model\n  ↑/↓ Navigate · enter Select · tab Complete"
        self.assertEqual(team.state_of(typed, ""), "idle")
        self.assertEqual(team.state_of("Do you want to proceed?\n" + typed, ""), "waiting")
        self.assertEqual(team.state_of("", ""), "unknown")

    def test_safe_targets(self):
        items = [{"agent": "qwen", "state": "idle", "session": "test", "pane_id": p} for p in ("%1", "%2")]
        with self.assertRaises(ValueError):
            team.find_agent("qwen", items)
        self.assertEqual(team.find_agent("%2", items), items[1])

    def test_foreground(self):
        table = {
            "1": ("0", "1", "2", 1, 1024, "bash"),
            "2": ("1", "2", "2", 2, 1024, "qwen"),
            "3": ("1", "3", "2", 0, 1024, "agy"),
        }
        self.assertEqual(team.resources(table, "1", "node"), ("qwen", "2", 3, 3))

    def test_refuse_stale(self):
        row = {
            "pane_id": "%7",
            "session": "x",
            "agent": "qwen",
            "state": "idle",
            "process": "2",
            "branch": "dev",
            "cwd": "/",
            "blocked": False,
            "shared": [],
        }
        for change in [{"process": "3"}, {"state": "waiting"}, {"state": "working"}, {"blocked": True}]:
            with (
                patch.object(team, "panes", return_value=[{**row, **change}]),
                patch.object(team, "tm") as tm,
            ):
                with self.assertRaises(ValueError):
                    team.deliver(row, "task", True)
                tm.assert_not_called()

    def test_message_reaches_working_agent_but_not_a_prompt(self):
        row = dict.fromkeys(("session", "branch", "cwd", "process"), "x")
        row.update(pane_id="%7", agent="agy", blocked=False, shared=["%8"], state="working")
        with (
            patch.object(team, "panes", return_value=[row]),
            patch.object(team, "draft", return_value=""),
            patch.object(team, "tm") as tm,
        ):
            self.assertIsNone(team.deliver(row, "hello"))
            self.assertEqual(tm.call_args.args, ("send-keys", "-t", "%7", "Enter"))
        with (
            patch.object(team, "panes", return_value=[{**row, "state": "waiting"}]),
            patch.object(team, "tm") as tm,
            self.assertRaisesRegex(ValueError, "waiting"),
        ):
            team.deliver(row, "hello")
        tm.assert_not_called()

    def test_unsent_text(self):
        self.assertEqual(team.typed("  >   Type your message or @path/to/file", 4), "")
        self.assertEqual(team.typed('❯\xa0Try "write a test"', 2), "")
        self.assertEqual(team.typed("  > yarim yazi", 14), "yarim yazi")
        self.assertEqual(team.typed("plain output", 5), "")
        self.assertEqual(team.typed("  * yarim", 9), "yarim")

    def test_draft_when_the_cursor_is_parked_below_the_box(self):
        rule = "  " + "─" * 40
        for text, want in (
            ("  * s \u200b", "s"),
            ("  *   Type your message or @path/to/file", ""),
            ("  > ilk\n    ikinci", "ilk\n    ikinci"),
        ):
            screen = f"output\n{rule}\n{text}\n{rule} YOLO mode\n  Enter to steer"
            below = len(screen.splitlines()) - 1
            with patch.object(team, "capture", return_value=screen), patch.object(team, "tm", return_value=f"5 {below}"):
                self.assertEqual(team.draft("%1"), want)

    def test_launch_keeps_approvals_on(self):
        flags = str(team.LAUNCH)
        self.assertNotRegex(flags, "yolo|dangerous|bypass|skip")


class PrivateServer(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.base = Path(temp.name).resolve()
        self.socket = self.base / "isolated"
        self.env = dict(
            os.environ,
            TMUX=str(self.socket) + ",0,0",
            TMUX_PANE="%0",
            XDG_CONFIG_HOME=str(self.base),
            XDG_STATE_HOME=str(self.base),
            TMUX_SESSIONS_QUIET="1",
            SHELL=shutil.which("sh"),
            PREFIX_BIN=str(self.base / "bin with spaces"),
            HOME=str(self.base),
        )
        self.tmux("new-session", "-d", "-s", "seed", "-x", "125", "-y", "32", "sleep 90")
        # Only stop a named fixture process on this test's private socket.
        self.addCleanup(self.cleanup_sessions)

    def cleanup_sessions(self):
        for sid in self.tmux("list-sessions", "-F", "#{session_id}", check=False).splitlines():
            self.tmux("kill-session", "-t", sid, check=False)

    def cmd(self, *args, check=True):
        p = subprocess.run(
            args, env=self.env, cwd=self.base, check=False, capture_output=True, text=True, timeout=10
        )
        if check:
            self.assertEqual(p.returncode, 0, p.stderr)
        return p.stdout.strip()

    def tmux(self, *args, **kw):
        return self.cmd("tmux", "-S", str(self.socket), "-f", "/dev/null", *args, **kw)

    def cli(self, *args, **kw):
        return self.cmd(str(ROOT / "tmux-sessions.sh"), *args, **kw)

    def test_profile_and_restore(self):
        path = self.base / "my project"
        path.mkdir()
        profile = self.base / "dev.json"
        profile.write_text(
            json.dumps(
                {
                    "sessions": [
                        {
                            "name": "qa",
                            "windows": [
                                {"name": "editor", "panes": [str(path), str(self.base)]},
                                {"name": "runner", "panes": [str(path)]},
                            ],
                        }
                    ]
                }
            )
        )
        self.cli("open", str(profile))
        self.cli("open", str(profile))
        self.assertEqual(self.tmux("list-windows", "-t", "qa", "-F", "#{window_panes}"), "2\n1")
        self.tmux("select-layout", "-t", "qa:editor", "even-vertical")
        self.cli("save", "saved")
        self.tmux("kill-session", "-t", "qa")
        self.cli("restore", "saved")
        self.assertEqual(
            self.tmux("list-panes", "-t", "qa:editor", "-F", "#{pane_current_path}").splitlines(),
            [str(path), str(self.base)],
        )
        self.assertEqual(self.tmux("list-panes", "-t", "qa:editor", "-F", "#{pane_left}"), "0\n0")

    def test_link_and_project_reuse(self):
        self.cmd(str(ROOT / "install.sh"))
        executable = str(Path(self.env["PREFIX_BIN"]) / "tmux-sessions")
        project = self.base / "my project"
        project.mkdir()
        self.assertEqual(self.cmd(executable, "project", str(project)), "my project")
        self.assertEqual(self.cmd(executable, "project", str(project)), "my project")
        self.assertEqual(
            self.tmux("list-sessions", "-F", "#{session_name}").splitlines(), ["my project", "seed"]
        )
        self.assertIn("Profiles", self.cmd(executable, "doctor"))

    def test_invalid_profile_before_creation(self):
        p = self.base / "bad.json"
        p.write_text(
            json.dumps({"sessions": [{"name": "first"}, {"name": "second", "cwd": "missing-for-test"}]})
        )
        self.cli("open", str(p), check=False)
        self.assertEqual(self.tmux("list-sessions", "-F", "#{session_name}"), "seed")

    def test_agent_roundtrip(self):
        # A synthetic process called codex with no model or network access.
        fake = self.base / "codex.py"
        fake.write_text("import sys\nfor line in sys.stdin: print(line, flush=True)\n")
        pane = self.tmux("new-window", "-d", "-P", "-F", "#{pane_id}", "python3", str(fake))
        self.tmux("send-keys", "-t", pane, "ready", "Enter")
        time.sleep(0.15)
        rows = json.loads(self.cli("agents", "--json"))
        self.assertEqual([r["agent"] for r in rows], ["codex"])
        task = self.base / "test.md"
        task.write_text("Review file A\nReport checks")
        key = self.cli("assign", pane, "--task", str(task))
        self.assertEqual(json.loads(self.cli("agents", "--json"))[0]["task_id"], key)
        self.assertIn(key, self.tmux("capture-pane", "-p", "-t", pane))
        self.cli("finish", key, "All checks passed")
        self.assertEqual(self.cli("wait", "codex", "--timeout", "1"), "All checks passed")
        self.assertEqual(self.cli("result", key), "All checks passed")
        self.assertIn("done", self.cli("history"))
        self.assertIsNone(json.loads(self.cli("agents", "--json"))[0]["task_id"])

    def test_launch_and_assign_in_a_shared_tree(self):
        repo = self.base / "repo"
        self.cmd("git", "init", "-q", "-b", "main", str(repo))
        fakes = self.base / "fakes"
        fakes.mkdir()
        fake = fakes / "qwen"
        fake.write_text(
            f"#!{sys.executable}\nimport sys\nprint('ready', flush=True)\n"
            "for line in sys.stdin: print(line, flush=True)\n"
        )
        fake.chmod(0o755)
        self.env["PATH"] = f"{fakes}:{self.env['PATH']}"
        first = self.cli("launch", "qwen", "--cwd", str(repo))
        second = self.cli("launch", "qwen", "--cwd", str(repo), "--session", "seed")
        task = self.base / "task.md"
        task.write_text("Edit file A")
        self.cli("assign", second, "--task", str(task))
        screen = self.tmux("capture-pane", "-p", "-J", "-t", second)
        self.assertIn(f"working tree open ({first})", screen)
        again = self.cmd(str(ROOT / "tmux-sessions.sh"), "assign", second, "--task", str(task), check=False)
        self.assertEqual(again, "")
        self.assertEqual(self.tmux("display-message", "-p", "-t", "seed", "#{pane_id}"), second)
        # The agent stops at a prompt: wait must say so well before its timeout.
        self.tmux("send-keys", "-t", second, "1. Yes, run command", "Enter")
        started = time.monotonic()
        self.cli("wait", second, "--timeout", "30", check=False)
        self.assertLess(time.monotonic() - started, 9)
        # A restarted agent gets new work although the old task never finished.
        self.tmux("respawn-pane", "-k", "-t", second, str(fake))
        time.sleep(0.5)
        self.assertTrue(self.cli("assign", second, "--task", str(task)))

    def test_git_and_worktree(self):
        repo = self.base / "my repo"
        self.cmd("git", "init", "-q", "-b", "main", str(repo))
        self.cmd(
            "git",
            "-C",
            str(repo),
            "-c",
            "user.name=Fixture",
            "-c",
            "user.email=test@example.org",
            "commit",
            "--allow-empty",
            "-qm",
            "test",
        )
        path = team.worktree(str(repo), "review")
        self.assertEqual(team.repo_info(str(path))[1], "review")
        (repo / "readme").write_text("staged")
        self.cmd("git", "-C", str(repo), "add", "readme")
        self.assertIn("+staged", team.diff(str(repo)))
        with patch.object(team, "panes", return_value=[]), self.assertRaisesRegex(ValueError, "Uncommitted"):
            team.switch_branch(str(repo), "review", "main")
        with (
            patch.object(
                team,
                "panes",
                return_value=[{"state": "idle", "agent": "codex", "root": str(repo), "pane_id": "%5"}],
            ),
            self.assertRaisesRegex(ValueError, "Agent on"),
        ):
            team.switch_branch(str(repo), "review", "main")

    def test_agent_mouse_selection_and_split(self):
        socket = str(self.base / "mouse")

        def inner(*args):
            return self.cmd("tmux", "-S", socket, *args)

        def click(event):
            self.tmux("send-keys", "-t", "seed:host", "-l", event)
            time.sleep(0.15)

        self.tmux(
            "new-window",
            "-d",
            "-n",
            "host",
            "-t",
            "seed:",
            "env",
            "-u",
            "TMUX",
            "TERM=xterm-256color",
            "tmux",
            "-S",
            socket,
            "-f",
            "/dev/null",
            "new-session",
            "-s",
            "inside",
            r"printf '\033[?1002h\033[?1006hSAMPLE text\n'; exec sleep 40",
        )
        for _ in range(40):
            if "SAMPLE" in self.tmux("capture-pane", "-pt", "seed:host"):
                break
            time.sleep(0.05)
        self.addCleanup(inner, "kill-session", "-t", "=inside")
        inner("source-file", str(ROOT / "mouse.conf"))
        inner("set", "-s", "copy-command", 'cat > "$HOME/clipboard"')
        inner("set", "-s", "set-clipboard", "off")
        self.assertEqual(inner("display", "-p", "#{mouse_any_flag}"), "1")
        rule = inner("show", "-gv", "@app_mouse")
        for command in ("codex", "claude", "qwen", "agy", "opencode", "node", "bun"):
            self.assertEqual(inner("display", "-p", rule.replace("#{pane_current_command}", command)), "0")
        self.assertEqual(inner("display", "-p", rule.replace("#{pane_current_command}", "vim")), "1")
        inner("set", "-p", "@terminal_mouse", "0")
        self.assertEqual(inner("display", "-p", rule.replace("#{pane_current_command}", "node")), "1")
        # Simulate an agent without launching a real model.
        inner("set", "-p", "@terminal_mouse", "1")
        click("\033[<0;1;1M\033[<32;6;1M\033[<0;6;1m")
        self.assertEqual(inner("display", "-p", "#{pane_in_mode}"), "1")
        self.assertIn("SAMPL", inner("show-buffer"))
        self.assertIn("SAMPL", (self.base / "clipboard").read_text())
        click("\033[<2;5;1M\033[<2;5;1m")
        self.assertIn("Split right", self.tmux("capture-pane", "-pt", "seed:host"))
        click("|")
        self.assertEqual(inner("display", "-p", "#{window_panes}"), "2")
        click("\033[<2;5;1M\033[<2;5;1m")
        self.assertIn("Split down", self.tmux("capture-pane", "-pt", "seed:host"))

    def test_mouse_dashboard(self):
        self.tmux(
            "new-window",
            "-d",
            "-n",
            "dashboard",
            "-t",
            "seed:",
            "env",
            "TERM=xterm-256color",
            "python3",
            "-B",
            str(ROOT / "sessions.py"),
            "ui",
            "Sessions",
        )

        def frame(needle):
            for _ in range(30):
                screen = self.tmux("capture-pane", "-p", "-t", "seed:dashboard")
                if needle in screen:
                    return screen
                time.sleep(0.08)
            self.fail("Missing " + needle + " in " + screen[-650:])

        def click(screen, label):
            for n, line in enumerate(screen.splitlines()):
                if label in line:
                    x, y = line.index(label) + 2, n + 1
                    sgr = self.tmux("display", "-pt", "seed:dashboard", "#{mouse_sgr_flag}")
                    event = f"\033[<0;{x};{y}M\033[<0;{x};{y}m"
                    if sgr == "0":
                        pos = chr(x + 32) + chr(y + 32)
                        event = f"\033[M {pos}\033[M#{pos}"
                    self.tmux("send-keys", "-t", "seed:dashboard", "-l", event)
                    return
            self.fail(label)

        click(frame("Live preview"), "Diff")
        click(frame("Working tree"), "Tools")
        frame("Environment and dependencies")
        self.tmux("resize-window", "-t", "seed:dashboard", "-x", "68", "-y", "24")
        time.sleep(0.25)
        click(frame("Doctor"), "Layouts")
        frame("Save layout")

    def test_theme_and_status(self):
        self.tmux("source-file", str(ROOT / "status.conf"))
        time.sleep(0.15)
        self.cli("theme")
        self.assertEqual(self.tmux("show", "-gv", "status-style"), "bg=default,fg=default")
        self.assertEqual(self.tmux("show", "-gv", "@accent"), "cyan")
        self.cli("theme", "Nord")
        self.cli("theme")
        self.assertIn("2e3440", self.tmux("show", "-gv", "status-style"))
        self.cli("theme", "Terminal")
        self.assertEqual(self.tmux("show", "-gv", "popup-style"), "bg=default,fg=default")
        self.assertEqual(self.tmux("show", "-gv", "mouse"), "on")
        self.assertIn("Workspace", self.tmux("list-keys", "-T", "root", "MouseDown1Status"))

    def test_agy_working_state_from_spinner_and_db(self):
        import sqlite3

        self.assertEqual(team.state_of("⣻ 0/5 steps · Running command...\n>\nauto · Gemini Neon", "karaca"), "working")
        self.assertEqual(team.state_of("Ready\n>\n? for shortcuts", "karaca"), "idle")
        with tempfile.TemporaryDirectory() as tmp:
            cid = "11111111-2222-3333-4444-555555555555"
            db_dir = Path(tmp) / ".gemini" / "antigravity-cli" / "conversations"
            db_dir.mkdir(parents=True)
            db = db_dir / f"{cid}.db"
            con = sqlite3.connect(db)
            con.execute("CREATE TABLE steps (idx INT, step_type INT, status INT)")
            con.execute("INSERT INTO steps VALUES (1, 15, 3), (2, 132, 2)")
            con.commit()
            con.close()
            fake_fd = type("E", (), {"path": "/proc/1/fd/9"})()
            with (
                patch.object(team, "HOME", Path(tmp)),
                patch("os.path.isdir", return_value=True),
                patch("os.scandir", return_value=[fake_fd]),
                patch("os.readlink", return_value=str(db)),
            ):
                self.assertEqual(team.agy_state("1"), "working")
                con = sqlite3.connect(db)
                con.execute("UPDATE steps SET status = 9 WHERE idx = 2")
                con.commit()
                con.close()
                self.assertEqual(team.agy_state("1"), "waiting")
                con = sqlite3.connect(db)
                con.execute("UPDATE steps SET status = 3 WHERE idx = 2")
                con.commit()
                con.close()
                self.assertEqual(team.agy_state("1"), "idle")
