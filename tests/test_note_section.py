"""note_section.py 入口契约测试。"""
import subprocess
import sys
import unittest
from pathlib import Path

import pytest

_PAPERGATE = Path(__file__).resolve().parent.parent
_TOOLS = _PAPERGATE / "tools"

pytestmark = pytest.mark.skills


class TestNoteCliContract(unittest.TestCase):
    def _run(self, *args):
        return subprocess.run(
            [sys.executable, str(_TOOLS / "note_section.py"), *args],
            capture_output=True, text=True,
        )

    def test_no_args_exits_2(self):
        p = self._run()
        self.assertEqual(p.returncode, 2)
        self.assertIn("子命令", p.stdout)

    def test_help_exits_0_without_legacy_section(self):
        p = self._run("--help")
        self.assertEqual(p.returncode, 0)
        self.assertNotIn("低层兼容模式", p.stdout)
        self.assertNotIn("--abstract", p.stdout)

    def test_legacy_flags_exit_2(self):
        for flag in ("--at", "--abstract", "--list", "--search"):
            p = self._run(flag)
            self.assertEqual(p.returncode, 2)
            self.assertIn("未知子命令", p.stderr)
