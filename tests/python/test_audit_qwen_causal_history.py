"""CPU artifact checks for the saved own-history replay audit."""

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


@unittest.skipIf(np is None, "requires optional research NumPy")
class HistoryAuditTests(unittest.TestCase):
    def setUp(self) -> None:
        root = Path(__file__).parents[2]
        spec = importlib.util.spec_from_file_location(
            "audit_qwen_causal_history", root / "scripts/audit-qwen-causal-history.py"
        )
        assert spec is not None and spec.loader is not None
        self.module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(self.module)
        temporary_root = root / ".tmp" / "history-audit-tests"
        temporary_root.mkdir(parents=True, exist_ok=True)
        self.directory = tempfile.TemporaryDirectory(dir=temporary_root)
        self.addCleanup(self.directory.cleanup)
        self.free = Path(self.directory.name) / "free"
        self.replay = Path(self.directory.name) / "replay"
        self.inputs = [{"step": i, "inputs_embeds": str(i)} for i in range(4)]
        self.codes = np.arange(48, dtype=np.int64).reshape(3, 16)
        self.scores = {
            "raw_logits": np.arange(28, dtype=np.float32).reshape(4, 7),
            "effective_scores": np.arange(28, dtype=np.float32).reshape(4, 7),
            "normalized_hidden": np.arange(24, dtype=np.uint8).reshape(4, 6),
        }
        self.write(self.free, self.codes, self.inputs, self.scores)
        self.write(
            self.replay,
            self.codes[:2],
            self.inputs[:3],
            {key: value[:3] for key, value in self.scores.items()},
        )

    def write(self, path: Path, codes: Any, inputs: list, scores: dict) -> None:
        path.mkdir(exist_ok=True)
        (path / "trace.json").write_text(
            json.dumps({"inputs": inputs}), encoding="utf-8"
        )
        np.save(path / "complete-codes.npy", codes, allow_pickle=False)
        np.savez(path / "scores.npz", **scores)

    def test_exact_nonempty_prefix_and_hashes(self) -> None:
        result = self.module.audit_pair(self.free, self.replay)
        self.assertEqual((result["frames"], result["decisions"]), (2, 3))
        self.assertTrue(result["all_16_codes_exact"])
        self.assertEqual(len(result["inputs"]), 6)
        self.assertTrue(all(len(item["sha256"]) == 64 for item in result["inputs"]))
        self.assertEqual(
            result["pcm_prefix_comparison"],
            "not_applicable_full_decode_vs_prefix_decode",
        )

    def test_reject_changed_codebook_and_empty_history(self) -> None:
        changed = self.codes[:2].copy()
        changed[1, 15] += 1
        for codes in (
            changed,
            self.codes[:0],
            self.codes[:2, :15],
            self.codes[:2].astype(np.float64),
        ):
            with self.subTest(shape=codes.shape):
                np.save(self.replay / "complete-codes.npy", codes, allow_pickle=False)
                with self.assertRaises(ValueError):
                    self.module.audit_pair(self.free, self.replay)

    def test_reject_changed_or_missing_decoder_inputs(self) -> None:
        for inputs in ([], self.inputs[:2], [{"step": -1}] + self.inputs[1:3]):
            with self.subTest(inputs=inputs):
                (self.replay / "trace.json").write_text(
                    json.dumps({"inputs": inputs}), encoding="utf-8"
                )
                with self.assertRaisesRegex(ValueError, "decoder inputs"):
                    self.module.audit_pair(self.free, self.replay)

    def test_reject_changed_empty_or_short_scores(self) -> None:
        for key in self.scores:
            for mode in ("changed", "empty", "short", "dtype"):
                with self.subTest(key=key, mode=mode):
                    scores = {
                        name: value[:3].copy() for name, value in self.scores.items()
                    }
                    if mode == "changed":
                        scores[key][-1, -1] += 1
                    elif mode == "dtype":
                        scores[key] = scores[key].astype(np.float64)
                    else:
                        scores[key] = scores[key][: 0 if mode == "empty" else 2]
                    np.savez(self.replay / "scores.npz", **scores)
                    with self.assertRaisesRegex(ValueError, key):
                        self.module.audit_pair(self.free, self.replay)

    def test_reject_both_empty_decoder_input_lists(self) -> None:
        for path in (self.free, self.replay):
            (path / "trace.json").write_text('{"inputs": []}', encoding="utf-8")
        with self.assertRaisesRegex(ValueError, "decoder inputs"):
            self.module.audit_pair(self.free, self.replay)

    def early_module(self) -> Any:
        path = Path(__file__).parents[2] / "scripts/audit-qwen-causal-early.py"
        spec = importlib.util.spec_from_file_location("audit_causal_early", path)
        assert spec is not None and spec.loader is not None
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        return module

    def test_early_score_prefix_checks_scope_and_dtype(self) -> None:
        module = self.early_module()
        module.exact_scores(self.free, self.replay, prefix=3)
        with self.assertRaises(ValueError):
            module.exact_scores(self.free, self.replay)
        for prefix in (0, 4):
            with self.assertRaises(ValueError):
                module.exact_scores(self.free, self.replay, prefix=prefix)
        scores = {key: value[:3].copy() for key, value in self.scores.items()}
        scores["normalized_hidden"][-1, -1] += 1
        np.savez(self.replay / "scores.npz", **scores)
        with self.assertRaisesRegex(ValueError, "normalized_hidden"):
            module.exact_scores(self.free, self.replay, prefix=3)

    def test_early_audit_rejects_partial_and_empty_completion(self) -> None:
        module = self.early_module()
        for status in (
            "running",
            "partial_soft_deadline",
            "completed_controlled_early_layer_campaign",
        ):
            (self.free / "results.json").write_text(
                json.dumps({"status": status, "patches": []}), encoding="utf-8"
            )
            with self.assertRaises(ValueError):
                module.audit(self.free)

    def test_early_audit_rejects_duplicate_or_corrupt_trace(self) -> None:
        module = self.early_module()
        row = {
            "label": "early",
            "source": "base",
            "recipient": "ru-stress",
            "case": "ru-no",
            "layer": 0,
            "component": "residual",
            "phase": "all",
            "kind": "donor",
            "trace": self.module.artifact(self.free / "trace.json"),
        }
        for rows, error in (
            ([row, row], "duplicate"),
            ([{**row, "trace": {**row["trace"], "sha256": "0" * 64}}], "digest"),
        ):
            (self.free / "results.json").write_text(
                json.dumps(
                    {
                        "status": "completed_controlled_early_layer_campaign",
                        "patches": rows,
                    }
                ),
                encoding="utf-8",
            )
            with self.assertRaisesRegex(ValueError, error):
                module.audit(self.free)


if __name__ == "__main__":
    unittest.main()
