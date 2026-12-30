import os
import tempfile
import unittest

from aralto.memory import Memory


class MemoryTest(unittest.TestCase):
    def setUp(self):
        self.memory = Memory(os.path.join(tempfile.mkdtemp(), "m.db"))

    def tearDown(self):
        self.memory.close()

    def test_messages_are_per_session(self):
        self.memory.add_message("cli", "user", "primeira")
        self.memory.add_message("web", "user", "outra sessão")
        self.assertEqual([m["content"] for m in self.memory.history("cli")], ["primeira"])

    def test_history_keeps_order(self):
        for text in ("um", "dois", "tres"):
            self.memory.add_message("cli", "user", text)
        self.assertEqual([m["content"] for m in self.memory.history("cli")], ["um", "dois", "tres"])

    def test_recall_finds_facts_and_messages(self):
        self.memory.remember("prefere respostas curtas", topic="preference")
        self.memory.add_message("phone", "user", "reunião com o fornecedor quinta")
        self.assertTrue(self.memory.recall("respostas curtas"))
        self.assertTrue(self.memory.recall("fornecedor"))
        self.assertFalse(self.memory.recall("xilofone"))

    def test_recall_survives_fts_syntax(self):
        self.memory.remember("teste de aspas e * asteriscos")
        self.assertIsInstance(self.memory.recall('aspas " *'), list)

    def test_events_round_trip(self):
        event = self.memory.add_event("reminder", "revisar contrato", when_ts=1.0)
        self.assertEqual(len(self.memory.pending_events()), 1)
        self.assertTrue(self.memory.complete_event(event))
        self.assertEqual(self.memory.pending_events(), [])

    def test_stats(self):
        self.memory.add_message("cli", "user", "oi")
        self.memory.remember("algo")
        self.assertEqual(self.memory.stats(), {"messages": 1, "facts": 1, "events": 0})


if __name__ == "__main__":
    unittest.main()
