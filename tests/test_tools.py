import os
import tempfile
import unittest
from datetime import datetime, timedelta

from aralto import config as config_mod
from aralto.memory import Memory
from aralto.tools import Tools, allowed, parse_tool_call, parse_when


class ToolsTest(unittest.TestCase):
    def setUp(self):
        self.config = config_mod.load("/nonexistent")
        self.config.db_path = os.path.join(tempfile.mkdtemp(), "t.db")
        self.config.workspace = tempfile.mkdtemp()
        self.memory = Memory(self.config.db_file)
        self.tools = Tools(self.config, self.memory)

    def tearDown(self):
        self.memory.close()

    def test_allowlisted_command_runs(self):
        # echo exists on every platform the project supports
        result = self.tools.call("shell", {"cmd": "echo aralto"})
        self.assertTrue(result.ok, result.output)
        self.assertIn("aralto", result.output)

    def test_command_outside_allowlist_is_refused(self):
        result = self.tools.call("shell", {"cmd": "rm -rf /"})
        self.assertFalse(result.ok)
        self.assertIn("not on shell_allow", result.output)

    def test_allowlist_matches_on_word_boundary(self):
        self.assertTrue(allowed("dir /b", ["dir"], case_insensitive=True))
        self.assertFalse(allowed("dirty", ["dir"], case_insensitive=True))
        self.assertTrue(allowed("ls -la", ["ls"], case_insensitive=False))
        self.assertFalse(allowed("lsof", ["ls"], case_insensitive=False))

    def test_allowlist_is_case_insensitive_on_windows(self):
        self.assertTrue(allowed("DIR C:\\", ["dir"], case_insensitive=True))
        self.assertFalse(allowed("DIR C:\\", ["dir"], case_insensitive=False))

    def test_unknown_tool(self):
        self.assertFalse(self.tools.call("teleport", {}).ok)

    def test_remember_and_recall(self):
        self.tools.call("remember", {"text": "prefere café sem açúcar"})
        self.assertIn("café", self.tools.call("recall", {"query": "cafe"}).output)

    def test_reminder_is_listed(self):
        self.tools.call("remind", {"text": "revisar contrato", "when": "+30m"})
        self.assertIn("revisar contrato", self.tools.call("agenda").output)

    def test_read_file_inside_and_outside_workspace(self):
        path = os.path.join(self.config.workspace, "nota.txt")
        with open(path, "w") as fh:
            fh.write("conteudo")
        self.assertTrue(self.tools.call("read_file", {"path": path}).ok)
        self.assertFalse(self.tools.call("read_file", {"path": "/etc/passwd"}).ok)

    def test_home_without_bridge_fails_cleanly(self):
        result = self.tools.call("home", {"device": "luz", "action": "on"})
        self.assertFalse(result.ok)
        self.assertIn("not configured", result.output)

    def test_parse_when(self):
        now = datetime(2026, 1, 1, 12, 0)
        self.assertAlmostEqual(parse_when("+10m", now), (now + timedelta(minutes=10)).timestamp())
        self.assertAlmostEqual(parse_when("2h", now), (now + timedelta(hours=2)).timestamp())
        with self.assertRaises(ValueError):
            parse_when("quinta que vem", now)

    def test_parse_tool_call(self):
        self.assertEqual(parse_tool_call('{"tool":"shell","arguments":{"cmd":"df -h"}}'),
                         ("shell", {"cmd": "df -h"}))
        self.assertEqual(parse_tool_call('vou usar {"tool": "agenda", "arguments": {}} agora'),
                         ("agenda", {}))
        self.assertIsNone(parse_tool_call("sem ferramenta aqui"))


if __name__ == "__main__":
    unittest.main()
