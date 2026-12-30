import os
import unittest

from aralto import config as config_mod


class ConfigTest(unittest.TestCase):
    def test_default_shell_allow_matches_the_platform(self):
        allow = config_mod.default_shell_allow()
        expected = config_mod.SHELL_ALLOW["nt" if os.name == "nt" else "posix"]
        self.assertEqual(allow, expected)

    def test_windows_list_has_no_posix_only_commands(self):
        windows = config_mod.SHELL_ALLOW["nt"]
        for posix_only in ("ls", "df", "uptime", "free", "uname"):
            self.assertNotIn(posix_only, windows)
        for cmd in ("dir", "where", "hostname", "systeminfo", "tasklist", "ver", "whoami"):
            self.assertIn(cmd, windows)

    def test_posix_list_is_unchanged(self):
        self.assertEqual(
            config_mod.SHELL_ALLOW["posix"],
            ["ls", "df", "uptime", "free", "date", "uname", "whoami", "echo"],
        )

    def test_loaded_config_uses_platform_defaults(self):
        config = config_mod.load("/nonexistent")
        self.assertEqual(config.shell_allow, config_mod.default_shell_allow())

    def test_paths_expand_on_both_platforms(self):
        config = config_mod.load("/nonexistent")
        self.assertTrue(os.path.isabs(config.db_file))
        self.assertNotIn("~", config.workspace_dir)


if __name__ == "__main__":
    unittest.main()
