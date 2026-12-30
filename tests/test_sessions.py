import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


class CodexQuestion(unittest.TestCase):
    ASK = {"type": "function_call", "name": "request_user_input_async", "call_id": "c",
           "arguments": json.dumps({"questions": [{"title": "Which color?", "options": ["Red", "Blue"]}]})}

    @staticmethod
    def user(text, kind):
        return {"type": "message", "role": "user", "content": [{"type": "input_text", "text": text}],
                "internal_chat_message_metadata_passthrough": {"content_item_kinds": [kind]} if kind else None}

    def read(self, *items):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder, "sessions/2026/12/31/rollout-x.jsonl")
            path.parent.mkdir(parents=True)
            path.write_text("".join(json.dumps({"timestamp": f"2026-12-31T00:00:0{i}.000Z", "payload": x}) + "\n" for i, x in enumerate(items)))
            code = "import json, os, sys; sys.path.insert(0, sys.argv[1]); import team; f = open(sys.argv[2]); print(json.dumps(team.codex_question(os.getpid())))"
            return json.loads(subprocess.check_output([sys.executable, "-B", "-c", code, str(ROOT), str(path)], text=True))

    def test_open_until_the_user_writes(self):
        start = self.user("do it", "user.text")
        mention = {"type": "function_call_output", "output": 'grep: request_user_input_async "user"'}
        rules = self.user("# AGENTS.md instructions", "agents_md.instructions")
        got = self.read(start, self.ASK, {"type": "function_call_output", "output": "accepted"}, mention, rules, {"type": "task_complete"})
        self.assertEqual(got, {"at": "2026-12-31T00:00:01.000Z", "questions": [{"title": "Which color?", "options": ["Red", "Blue"]}]})
        self.assertEqual(len(self.read(start, self.ASK, self.ASK)["questions"]), 2)
        self.assertIsNone(self.read(start, self.ASK, self.user("Red", "user.text")))
        self.assertIsNone(self.read(start, self.ASK, self.user("Red", None)))
        self.assertIsNone(self.read(start, mention))


class Cli(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.home = Path(folder.name)
        self.log = self.home / "calls"
        self.env = dict(
            os.environ,
            PATH=str(self.home) + ":" + os.environ["PATH"],
            HOME=folder.name,
            TMUX="mock,1,1",
            XDG_STATE_HOME=folder.name,
            XDG_CONFIG_HOME=folder.name,
        )
        mock = self.home / "tmux"
        mock.write_text("""#!/usr/bin/env bash
echo "$*" >> "$HOME/calls"
case "$1" in
list-panes) printf '$1\tdev\t@1\t%%99\tnode\t%s\t0\t0\tVite dev server\n' "$HOME";;
capture-pane) echo 'Ready to serve';;
has-session) exit 1;;
new-session) echo '%100';;
esac
""")
        mock.chmod(0o700)

    def call(self, *args):
        return subprocess.run(args, env=self.env, cwd=ROOT, capture_output=True, text=True, check=False)

    def test_no_blind_approval(self):
        self.call("./agent-switcher.sh", "--approve", "%99")
        self.assertNotIn("send-keys", self.log.read_text() if self.log.exists() else "")

    def test_keep_another_installation(self):
        self.env["PREFIX_BIN"] = str(self.home)
        link = self.home / "tmux-sessions"
        other = self.home / "other"
        link.symlink_to(other)
        for args in [(), ("--uninstall",)]:
            result = self.call("./install.sh", *args)
            self.assertNotEqual(result.returncode, 0)
            self.assertEqual(link.readlink(), other)

    def test_node_server_is_not_an_agent(self):
        r = self.call("./agent-switcher.sh", "--json")
        self.assertEqual(json.loads(r.stdout), [])

    def test_attach_skips_missing(self):
        r = self.call(
            "./tmux-sessions.sh",
            "--attach",
            "missing=" + str(self.home / "absent"),
            "valid=" + str(self.home),
        )
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("switch-client -t =valid", self.log.read_text())
