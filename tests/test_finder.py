from unittest.mock import patch
import subprocess
import tempfile
import unittest
from pathlib import Path

from brush_bridge.core import system


@patch.object(system, "IS_WINDOWS", False)
@patch.object(system.sys, "platform", "darwin")
@patch.object(system.subprocess, "run")
class FinderTests(unittest.TestCase):
    def test_reveal_export_and_fallback(self, run):
        run.return_value = subprocess.CompletedProcess([], 0)
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "Ink & Wash 笔.abr"
            path.touch()
            system.open_in_explorer(path)
            self.assertEqual(run.call_args.args[0], ["/usr/bin/open", "-R", str(path)])
            path.unlink()
            system.open_in_explorer(path)
            self.assertEqual(run.call_args.args[0], ["/usr/bin/open", folder])

    def test_finder_error(self, run):
        run.return_value = subprocess.CompletedProcess([], 1, stderr="Finder unavailable")
        with self.assertRaisesRegex(OSError, "Finder unavailable"):
            system.open_in_explorer(Path("brush.abr"))
