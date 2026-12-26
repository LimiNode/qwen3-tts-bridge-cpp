"""Focused tests for the bounded source-lab memory guard."""

from __future__ import annotations

import importlib.util
import json
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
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
    def run_window(
        self, *, memory: Any, limits: Any = None, gpu_bytes: int = 0,
        disk_free: int = 10 * 1024**3,
    ) -> tuple[Any, Any, Any]:
        temporary_root = Path(__file__).parents[2] / ".tmp"
        temporary_root.mkdir(exist_ok=True)
        with tempfile.TemporaryDirectory(dir=temporary_root) as directory:
            root = Path(directory)
            output = root / ".tmp" / "window"
            output.mkdir(parents=True)
            plan = root / "plan.json"
            plan.write_text(json.dumps({
                "workspace": str(root), "output": str(output),
                "gpu_uuid": "test-gpu", "limits": limits or {},
                "jobs": [{"name": "test", "command": ["never-launched"]}],
            }), encoding="utf-8")
            process = SimpleNamespace(poll=lambda: None, returncode=-1)
            with (
                patch("sys.argv", ["window", "--plan", str(plan)]),
                patch.object(module, "gpu_used", return_value=gpu_bytes),
                patch.object(module, "host_memory_snapshot", side_effect=memory),
                patch.object(module, "process_tree_rss", return_value=0),
                patch.object(module, "stop_owned_tree") as stop,
                patch.object(module.shutil, "disk_usage", return_value=SimpleNamespace(
                    free=disk_free,
                )),
                patch.object(
                    module.subprocess, "Popen", return_value=process
                ) as launch,
                patch.object(module.time, "monotonic", return_value=0),
                patch.object(module.time, "sleep"),
                self.assertRaises(SystemExit),
            ):
                module.main()
            return json.loads((output / "window.json").read_text()), launch, stop

    @staticmethod
    def snapshot(*, used: int = 100, limit: int = 250) -> dict[str, int | str]:
        return {
            "commit_source": "GetPerformanceInfo", "commit_used_bytes": used,
            "commit_limit_bytes": limit, "pagefile_used_bytes": 25,
        }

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

    def test_commit_headroom_is_limit_minus_used(self) -> None:
        snapshot = {
            "commit_source": "GetPerformanceInfo",
            "commit_used_bytes": 100,
            "commit_limit_bytes": 250,
        }
        self.assertEqual(module.commit_headroom_bytes(snapshot), 150)

    def test_commit_headroom_rejects_non_windows_measurement_by_default(self) -> None:
        snapshot = {
            "commit_source": "psutil_virtual_memory_fallback",
            "commit_used_bytes": 100,
            "commit_limit_bytes": 250,
        }
        with self.assertRaisesRegex(RuntimeError, "GetPerformanceInfo"):
            module.commit_headroom_bytes(snapshot)

    def test_commit_headroom_rejects_invalid_used_limit(self) -> None:
        snapshot = {
            "commit_source": "GetPerformanceInfo",
            "commit_used_bytes": 251,
            "commit_limit_bytes": 250,
        }
        with self.assertRaisesRegex(RuntimeError, "invalid commit measurement"):
            module.commit_headroom_bytes(snapshot)

    def test_prelaunch_headroom_rejects_model_launch_and_records_minimum(self) -> None:
        receipt, launch, stop = self.run_window(
            memory=[self.snapshot()], limits={"min_commit_headroom_bytes": 200},
        )
        launch.assert_not_called()
        stop.assert_not_called()
        self.assertEqual(receipt["jobs"][0]["stopped_by"], "commit_headroom_cap")
        self.assertEqual(receipt["minimum_commit_headroom_bytes"], 150)

    def test_runtime_headroom_stops_owned_process_and_records_minimum(self) -> None:
        receipt, launch, stop = self.run_window(
            memory=[self.snapshot(), self.snapshot(used=220)],
            limits={"min_commit_headroom_bytes": 100},
        )
        launch.assert_called_once()
        stop.assert_called_once()
        self.assertEqual(receipt["jobs"][0]["stopped_by"], "commit_headroom_cap")
        self.assertEqual(receipt["preflight_commit_headroom_bytes"], 150)
        self.assertEqual(receipt["minimum_commit_headroom_bytes"], 30)
        self.assertEqual(receipt["jobs"][0]["minimum_commit_headroom_bytes"], 30)

    def test_stricter_start_reserve_is_distinct_from_runtime_floor(self) -> None:
        limits = {
            "min_start_commit_headroom_bytes": 200, "min_commit_headroom_bytes": 40,
        }
        receipt, launch, _ = self.run_window(memory=[self.snapshot()], limits=limits)
        launch.assert_not_called()
        self.assertEqual(receipt["jobs"][0]["stopped_by"], "commit_start_headroom_cap")
        receipt, launch, stop = self.run_window(
            memory=[self.snapshot(used=50), self.snapshot(), self.snapshot(used=211)],
            limits=limits,
        )
        launch.assert_called_once()
        stop.assert_called_once()
        self.assertEqual(receipt["minimum_commit_headroom_bytes"], 39)
        self.assertEqual(receipt["jobs"][0]["stopped_by"], "commit_headroom_cap")

    def test_prelaunch_existing_caps_and_disk_gpu_are_enforced(self) -> None:
        cases: tuple[tuple[dict[str, Any], str], ...] = (
            ({"disk_free": 1024}, "disk_reserve"),
            ({"gpu_bytes": 1024**3}, "gpu_not_idle_before_launch"),
            ({"limits": {"max_commit_bytes": 50}}, "commit_cap"),
            ({"limits": {"max_pagefile_bytes": 20}}, "pagefile_cap"),
        )
        for options, reason in cases:
            with self.subTest(reason=reason):
                receipt, launch, _ = self.run_window(
                    memory=[self.snapshot()], **options,
                )
                launch.assert_not_called()
                self.assertEqual(receipt["jobs"][0]["stopped_by"], reason)

    def test_failed_measurement_does_not_launch(self) -> None:
        receipt, launch, _ = self.run_window(memory=OSError("probe failed"))
        launch.assert_not_called()
        self.assertEqual(receipt["jobs"][0]["stopped_by"], "monitor_or_launch_error")
        self.assertIn("probe failed", receipt["jobs"][0]["monitor_error"])


if __name__ == "__main__":
    unittest.main()
