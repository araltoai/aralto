import unittest

from aralto.router import route


class RouterTest(unittest.TestCase):
    def test_short_message_is_chat(self):
        self.assertEqual(route("oi").mode, "chat")

    def test_decision_goes_to_debate(self):
        self.assertEqual(route("devo migrar o banco para postgres?").mode, "debate")
        self.assertEqual(route("should I rewrite this in rust?").mode, "debate")

    def test_action_goes_to_tools(self):
        self.assertEqual(route("roda df -h").mode, "tools")
        self.assertEqual(route("liste os arquivos").mode, "tools")

    def test_explicit_prefixes_win(self):
        self.assertEqual(route("!uptime").mode, "tools")
        self.assertEqual(route("!uptime").question, "uptime")
        self.assertEqual(route("?debate vale trocar de banco").mode, "debate")
        self.assertEqual(route("?chat oi").mode, "chat")

    def test_plain_question_stays_chat(self):
        self.assertEqual(route("o que é um índice no sqlite?").mode, "chat")


if __name__ == "__main__":
    unittest.main()
