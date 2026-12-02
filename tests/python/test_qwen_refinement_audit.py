"""CPU failures for nonempty dtype-exact restored trajectory evidence."""

import copy
import importlib.util
import json
import tempfile
import unittest
from pathlib import Path
from typing import Any

try:
    import numpy as numpy_module  # type: ignore[import-not-found]
except ModuleNotFoundError:
    numpy_module = None

np: Any = numpy_module
ROOT = Path(__file__).parents[2]


@unittest.skipIf(np is None, "optional NumPy unavailable")
class RefinementAuditTests(unittest.TestCase):
    def setUp(self):
        path = ROOT / "scripts" / "audit-qwen-lora-refinement.py"
        spec = importlib.util.spec_from_file_location("refinement_audit", path)
        assert spec is not None and spec.loader is not None
        self.module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(self.module)
        temporary_root = ROOT / ".tmp" / "refinement-audit-tests"
        temporary_root.mkdir(parents=True, exist_ok=True)
        temporary = tempfile.TemporaryDirectory(dir=temporary_root)
        self.addCleanup(temporary.cleanup)
        self.paths = [Path(temporary.name) / label for label in ("left", "right")]
        for directory in self.paths:
            directory.mkdir()
            np.save(directory / "complete-codes.npy", np.ones((2, 16), dtype=np.int64))
            np.save(directory / "pcm.npy", np.ones(8, dtype=np.float32))
            np.savez(directory / "scores.npz", raw_logits=np.ones((3, 5)),
                     effective_scores=np.ones((3, 5)),
                     normalized_hidden=np.ones((3, 8), dtype=np.uint8))
            (directory / "trace.json").write_text(json.dumps({
                "inputs": [{"exact": "input-hash"}]
            }), encoding="utf-8")

    def test_equal_nonempty_evidence_passes(self):
        self.module.same_saved_trajectory(*self.paths)

    def test_changed_dtype_empty_or_corrupt_arrays_fail(self):
        path = self.paths[1] / "pcm.npy"
        for value in (np.ones(8, dtype=np.float64), np.array([]), np.zeros(8)):
            np.save(path, value)
            with self.subTest(value=value), self.assertRaises(ValueError):
                self.module.same_saved_trajectory(*self.paths)

    def test_changed_or_empty_conditioning_fails(self):
        for value in ([], [{"exact": "other-input"}]):
            (self.paths[1] / "trace.json").write_text(
                json.dumps({"inputs": value}), encoding="utf-8"
            )
            with self.subTest(value=value), self.assertRaises(ValueError):
                self.module.same_saved_trajectory(*self.paths)

    def test_d_integrity_does_not_promote_failed_gradient_qualification(self):
        plan = {"campaign": "attention-localization-v1", "states": ["hybrid-d"],
                "development_cases": [{"name": str(i)} for i in range(10)]}
        result = {"status": "incomplete_gradient_qualification",
                  "expected_counts": {"development": 10}, "free": [],
                  "development": [{"state": "hybrid-d", "case": str(i)}
                                  for i in range(10)],
                  "base_restored": True, "baseline_after_restore_exact": True,
                  "weight_checks": [{}],
                  "gradient_qualification": {"status": "failed_qualification"}}
        schedule = self.module.campaign_schedule(result, plan)
        self.assertEqual(len(schedule["development"]), 10)
        self.assertEqual(result["gradient_qualification"]["status"],
                         "failed_qualification")
        completed = "completed_hybrid_lora_campaign_not_speech_acceptance"
        for field, value in (("status", completed),
                             ("base_restored", False), ("development", []),
                             ("free", [{"state": "base", "case": "unexpected"}])):
            broken = copy.deepcopy(result)
            broken[field] = value
            with self.subTest(field=field), self.assertRaises(ValueError):
                self.module.campaign_schedule(broken, plan)
        result["gradient_qualification"]["status"] = "pass"
        with self.assertRaises(ValueError):
            self.module.campaign_schedule(result, plan)
        result["status"] = "completed_hybrid_lora_campaign_not_speech_acceptance"
        self.module.campaign_schedule(result, plan)

    def test_original_refinement_schedule_still_requires_all_thirty_cases(self):
        plan = {"states": [str(i) for i in range(5)], "cases": ["no", "ladno"],
                "development_cases": [{"name": str(i)} for i in range(10)]}
        result = {"status": "completed_hybrid_lora_campaign_not_speech_acceptance",
                  "expected_counts": {"free": 10, "development": 20},
                  "free": [{"state": s, "case": c}
                           for s in plan["states"] for c in plan["cases"]],
                  "development": [{"state": s, "case": str(i)}
                                  for s in ("hybrid-a", "beta035") for i in range(10)],
                  "base_restored": True, "baseline_after_restore_exact": True,
                  "weight_checks": [{}] * 7}
        self.module.campaign_schedule(result, plan)
        result["development"].reverse()
        with self.assertRaises(ValueError):
            self.module.campaign_schedule(result, plan)
