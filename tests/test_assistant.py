import os
import tempfile
import unittest

from aralto import config as config_mod
from aralto.assistant import Assistant


class AssistantTest(unittest.TestCase):
    def setUp(self):
        base = config_mod.load("/nonexistent")
        self.config = config_mod.offline(
            type(base)(**{**base.__dict__, "db_path": os.path.join(tempfile.mkdtemp(), "a.db")})
        )
        self.assistant = Assistant(self.config, session="test")

    def tearDown(self):
        self.assistant.close()

    def test_chat_route(self):
        answer = self.assistant.ask("oi")
        self.assertEqual(answer.mode, "chat")
        self.assertTrue(answer.text)

    def test_debate_route_carries_transcript(self):
        answer = self.assistant.ask("devo migrar o banco?")
        self.assertEqual(answer.mode, "debate")
        self.assertEqual(len(answer.debate.positions), 3)

    def test_tool_route_executes_and_answers(self):
        # a tool that behaves the same on Linux, macOS and Windows
        answer = self.assistant.ask("!lembra que o deploy é sexta")
        self.assertEqual(answer.mode, "tools")
        self.assertTrue(answer.tool_calls)
        self.assertTrue(answer.tool_calls[0]["ok"])

    def test_memory_is_written_and_recalled(self):
        self.assistant.ask("lembra que o deploy é sexta")
        hits = self.assistant.memory.recall("deploy sexta")
        self.assertTrue(hits)

    def test_explicit_mode_overrides_router(self):
        answer = self.assistant.ask("oi", mode="debate")
        self.assertEqual(answer.mode, "debate")


if __name__ == "__main__":
    unittest.main()
