"""Verify the signs, thresholds and restore requirements of the BF16 postflight."""

import hashlib
import runpy
import unittest
from math import log
from pathlib import Path

M = runpy.run_path(
    str(Path(__file__).parents[2] / "scripts/summarize-qwen-materialized.py")
)


class PostflightTests(unittest.TestCase):
    def test_raw_c0_and_eos_scope_and_terminal_are_independently_reconstructed(self):
        try:
            import numpy as np  # type: ignore[import-not-found]
        except ImportError:
            self.skipTest("optional research NumPy unavailable")
        # Audio tokens 0/1, EOS 2; 3 is an invalid/non-audio token with a large
        # logit. Only the terminal decision (second row) scores EOS as the target.
        raw = np.array([[0, log(3), log(4), 20], [log(2), log(2), log(8), -7]])
        ids = np.ones((1, 16), dtype=np.int64)
        hist = {
            "sha256": hashlib.sha256(ids.tobytes()).hexdigest(),
            "frames": 1,
            "codebooks": 16,
            "dtype": "torch.int64",
        }
        trace = {
            "case": "fixture",
            "stop": {"eos_token_id": 2},
            "metrics": [{"continuation_token_count": 2}] * 2,
            "replay": {"history": hist, "all_codebooks_exact": True},
        }
        run = {"raw": raw, "codes": ids, "trace": trace}
        values = {
            "talker_audio_nll": log(4 / 3),
            "continue_nll": log(2),
            "end_eos_nll": log(1.5),
        }
        cell = {
            "forced_history": hist,
            "case": "fixture",
            "sampled_decisions": [0],
            "sampled": values,
            "full": values,
        }
        M["verify_raw"](run, cell)
        with self.assertRaisesRegex(ValueError, "unmatched quantities"):
            M["verify_raw"](run, {**cell, "sampled": {**values, "end_eos_nll": log(2)}})
        ids[0, 15] = 0
        with self.assertRaisesRegex(ValueError, "misaligned forced teacher"):
            M["verify_raw"](run, cell)

    def test_interrupted_or_unrestored_window_is_not_a_comparison(self):
        states = {k: {"beta_restored": True} for k in M["STATES"]}
        result = {
            "status": "completed_hybrid_lora_campaign_not_speech_acceptance",
            "base_restored": True,
            "baseline_after_restore_exact": True,
            "codebook_followup": {
                "states": states,
                "mode": "materialize",
                "status": "pass",
                "hooks_and_flags_restored": True,
            },
        }
        self.assertIs(M["qualified"](result), result["codebook_followup"])
        states["matched-random"]["beta_restored"] = False
        with self.assertRaises(ValueError):
            M["qualified"](result)
        del states["matched-random"]
        with self.assertRaises(ValueError):
            M["qualified"](result)

    def test_sampled_sign_flip_is_not_selected_minus_baseline_or_a_full_metric(self):
        axis = "stress/ru-muka-final"

        def metric(x, y):
            return {"sampled": {axis: x}, "full": {axis: y}}

        observed = {
            k: metric(x, y)
            for k, (x, y) in zip(
                M["STATES"],
                [(0.0, 0.0), (0.01, 0.02), (0.02, 0.01), (0.05, 0.05)],
                strict=True,
            )
        }
        block = {
            "states": {s: {"actual_gains": v} for s, v in observed.items()},
            "actual_central_half_difference_along_selected_vector": {axis: -0.005},
        }
        table, flips = M["comparisons"](observed, {axis: 0.01}, block)
        self.assertEqual(flips, [axis])
        self.assertEqual(table[axis]["sampled"]["selected"], 0.01)
        self.assertEqual(table[axis]["sampled_bf16_central_half_difference"], -0.005)
        self.assertFalse(M["comparisons"](observed, {axis: 0.0009}, block)[1])
