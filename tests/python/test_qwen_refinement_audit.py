"""CPU failures for nonempty dtype-exact restored trajectory evidence."""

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
