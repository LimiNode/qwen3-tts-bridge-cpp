"""Focused tests for the bounded source-lab memory guard."""

from __future__ import annotations

import importlib.util
import unittest
from pathlib import Path
from typing import Any
from unittest.mock import patch

try:
    import psutil  # type: ignore[import-not-found]  # noqa: F401
except ModuleNotFoundError:  # pragma: no cover - environment-specific
    psutil = None  # type: ignore[assignment]


def load_module():
    path = Path(__file__).parents[2] / "scripts" / "run-source-lab-window.py"
    spec = importlib.util.spec_from_file_location("run_source_lab_window", path)
    if spec is None or spec.loader is None:
        raise RuntimeError("could not load source-lab window runner")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


module: Any = load_module() if psutil is not None else None


@unittest.skipUnless(psutil is not None, "source-lab window guard requires psutil")
class CommitGuardTests(unittest.TestCase):
    def test_windows_commit_uses_performance_info_pages(self) -> None:
        class FakeFunction:
            def __init__(self) -> None:
                self.argtypes = None
                self.restype = None

            def __call__(self, pointer, size):
                self.assert_size = size
                info = pointer._obj
                info.PageSize = 4096
                info.CommitTotal = 100
                info.CommitLimit = 250
                info.CommitPeak = 125
                return 1

        class FakePsapi:
            def __init__(self) -> None:
                self.GetPerformanceInfo = FakeFunction()

        with (
            patch.object(module.os, "name", "nt"),
            patch.object(
                module.ctypes, "WinDLL", return_value=FakePsapi(), create=True
            ),
        ):
            snapshot = module._windows_commit_snapshot()

        self.assertEqual(snapshot["commit_used_bytes"], 100 * 4096)
        self.assertEqual(snapshot["commit_limit_bytes"], 250 * 4096)
        self.assertEqual(snapshot["commit_peak_bytes"], 125 * 4096)
        self.assertEqual(snapshot["commit_source"], "GetPerformanceInfo")

    def test_non_windows_snapshot_marks_physical_memory_fallback(self) -> None:
        with patch.object(module.os, "name", "posix"):
            snapshot = module.host_memory_snapshot()
        self.assertEqual(
            snapshot["commit_source"], "psutil_virtual_memory_fallback"
        )


if __name__ == "__main__":
    unittest.main()
