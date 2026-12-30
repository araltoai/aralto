import unittest

from aralto.debate import run_debate
from aralto.providers import MockProvider


class DebateTest(unittest.TestCase):
    def setUp(self):
        self.panel = [MockProvider("alpha"), MockProvider("beta"), MockProvider("gamma")]
        self.judge = MockProvider("judge")

    def test_every_panelist_answers(self):
        result = run_debate("devo migrar o banco?", self.panel, self.judge)
        self.assertEqual(sorted(result.positions), ["alpha", "beta", "gamma"])

    def test_judge_receives_every_position(self):
        result = run_debate("devo migrar o banco?", self.panel, self.judge)
        last_prompt = self.judge.calls[-1][-1]["content"]
        for name in ("alpha", "beta", "gamma"):
            self.assertIn(f"Answer from {name}", last_prompt)

    def test_second_round_adds_critiques(self):
        result = run_debate("devo migrar o banco?", self.panel, self.judge, rounds=2)
        self.assertEqual(len(result.critiques), 3)

    def test_verdict_exposes_decision(self):
        result = run_debate("devo migrar o banco?", self.panel, self.judge)
        self.assertTrue(result.decision())
        self.assertIn("decision", result.as_dict())

    def test_context_reaches_the_panel(self):
        run_debate("devo migrar?", self.panel, self.judge, context="[fact] usa sqlite")
        self.assertIn("usa sqlite", self.panel[0].calls[0][-1]["content"])


if __name__ == "__main__":
    unittest.main()
