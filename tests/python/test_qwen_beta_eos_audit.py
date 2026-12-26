"""CPU-only synthetic histories for the archived EOS analysis."""

import importlib.util
import json
import unittest
from typing import Any

from test_qwen_adaptive_beta import RESEARCH, load_script

audit: Any = (
    load_script("analyze-qwen-beta-shortlist")
    if importlib.util.find_spec("numpy")
    else None
)


@unittest.skipIf(audit is None, "optional NumPy for source-lab score arrays")
class EOSAuditTests(unittest.TestCase):
    def test_book_zero_alone_is_not_matched_history(self):
        a = audit.np.zeros((4, 16), dtype=int)
        b = a.copy()
        b[0, 8] = 123
        result = audit.difference(a, b)
        self.assertEqual(result["first_frame_book_left_right"], [0, 8, 0, 123])
        self.assertIsNone(result["first_cb0_frame"])
        b[1, 0] = 17
        self.assertEqual(audit.difference(a, b)["first_cb0_frame"], 1)
        with self.assertRaises(ValueError):
            audit.difference(a[:, :1], b[:, :1])
        with self.assertRaises(ValueError):
            audit.difference(a[:0], b)

    def test_two_masks_then_rank_one_and_ties_at_top_k(self):
        np = audit.np
        raw = np.zeros(3072, dtype=np.float32)
        raw[2049] = 20
        raw[audit.EOS] = 10
        raw[3] = 5
        raw[2] = -1
        self.assertEqual(audit.eos(raw)[1:], (2, 5))
        for past in ([], [3]):
            scores, _ = audit.processors(raw, np.array(past, dtype=int))
            self.assertEqual(audit.eos(scores), (0, None, None))
        scores, _ = audit.processors(raw, np.array([3, 3]))
        self.assertEqual(audit.eos(scores)[1], 1)
        self.assertTrue(np.isneginf(scores[2049]))
        self.assertAlmostEqual(float(scores[3]), 5 / 1.05 / 0.9, places=5)
        self.assertGreater(int(np.isfinite(scores).sum()), 50)

    def test_terminal_eos_is_a_decision_not_a_frame(self):
        np = audit.np
        codes = np.zeros((4, 16), dtype=int)
        raw = np.zeros((5, 3072), dtype=np.float32)
        effective = np.stack(
            [audit.processors(row, codes[:i, 0])[0] for i, row in enumerate(raw)]
        )
        trace = {
            "stop": {
                "observation_enabled": True,
                "stop_reason": "EOS",
                "token_frame_alignment": "verified",
                "complete_audio_frames": 4,
                "code_groups": 16,
                "eos_token_id": audit.EOS,
                "codec_frame_token_ids": [0] * 4,
                "selected_token_ids": [0] * 4 + [audit.EOS],
            },
            "replay": None,
            "metrics": [
                {
                    "raw_eos_rank": 1,
                    "raw_eos_margin": 0,
                    "raw_eos_probability": 1 / 3072,
                    "effective_eos_probability": 0 if i < 2 else 1 / 2049,
                }
                for i in range(5)
            ],
        }
        self.assertEqual(len(audit.decisions(trace, codes, raw, effective)), 5)
        with self.assertRaisesRegex(ValueError, "alignment"):
            audit.decisions(trace, codes, raw[:-1], effective)
        with self.assertRaisesRegex(ValueError, "processor"):
            audit.decisions(trace, codes, raw, raw)
        codes[0, 0] = 1
        with self.assertRaisesRegex(ValueError, "alignment"):
            audit.decisions(trace, codes, raw, effective)


class PublishedSummaryTests(unittest.TestCase):
    def test_categories_and_decision_alignment(self):
        path = RESEARCH / "astra-adaptive-beta-eos-20261226.json"
        summary = json.loads(path.read_bytes())
        labels = summary["listening"]
        self.assertEqual(labels["post_hoc"], [18, 1, 1])
        self.assertEqual(labels["pairs"]["sentence"], [0, 7, 5])
        self.assertEqual(labels["pairs"]["short_reply"], [2, 0, 6])
        records = summary["free_traces"]
        self.assertEqual(len(records), 6)
        for label, item in records.items():
            decisions = item["decisions"]
            self.assertEqual(len(decisions), item["frames"] + 1)
            self.assertEqual(decisions[-1][:2], [item["frames"], 2150])
            self.assertEqual(decisions[4][1] == 2150, label in ("30", "0.50/64"))
            self.assertTrue(all(len(r) == len(summary["columns"]) for r in decisions))
