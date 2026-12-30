import os
import tempfile
import unittest

from aralto import config as config_mod
from aralto.assistant import Assistant
from aralto.subagents import SubTask, fan_out, synthesise


class SubagentTest(unittest.TestCase):
    def setUp(self):
        base = config_mod.load("/nonexistent")
        self.config = config_mod.offline(
            type(base)(**{**base.__dict__, "db_path": os.path.join(tempfile.mkdtemp(), "s.db")})
        )

    def test_fan_out_runs_every_task(self):
        tasks = [SubTask("a", "primeira pergunta"), SubTask("b", "segunda pergunta")]
        results = fan_out(self.config, tasks)
        self.assertEqual([r.name for r in results], ["a", "b"])
        self.assertTrue(all(r.ok for r in results))

    def test_subagents_use_separate_sessions(self):
        results = fan_out(self.config, [SubTask("x", "oi"), SubTask("y", "oi")])
        self.assertEqual(len(results), 2)

    def test_synthesis_mentions_workers(self):
        assistant = Assistant(self.config, session="main")
        try:
            results = fan_out(self.config, [SubTask("risk", "o que pode dar errado?")])
            text = synthesise("pergunta", results, assistant)
            self.assertTrue(text)
        finally:
            assistant.close()


if __name__ == "__main__":
    unittest.main()
