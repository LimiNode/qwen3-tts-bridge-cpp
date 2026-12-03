"""Model-free tests for fixed-history score semantics and campaign admission."""

import importlib.util
import sys
import unittest
from pathlib import Path
from unittest.mock import patch

try:
    import torch  # type: ignore[import-not-found]
except ImportError:
    torch = None


def load(name):
    path = Path(__file__).parents[2] / "scripts" / (name + ".py")
    spec = importlib.util.spec_from_file_location(name, path)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class CodebookCampaignTests(unittest.TestCase):
    def test_population_contrast_averages_only_emitted_frames(self):
        helper = load("qwen_codebook_campaign")

        def result(nll):
            return {
                "history": {"sha256": "same complete teacher codes"},
                "frames": [
                    {
                        "talker_audio_nll": x,
                        "continue_nll": 0.1,
                        "residual_nll_by_book": [x] * 15,
                    }
                    for x in nll
                ]
                + [{"end_eos_nll": 40}],
                "derivatives": {
                    "1": {
                        k: {"signed": [nll[0], -nll[0]]}
                        for k in ("talker_audio_nll", "continue_nll", "residual_nll")
                    }
                },
            }

        good, bad = result([1.0, 3.0]), result([3.0, 4.0])
        diff = helper.stress_margin(good, bad)
        self.assertEqual(diff["gradient_decisions"], [1])
        self.assertEqual(diff["residual_nll_by_book"], 1.5)
        self.assertEqual(diff["continue_nll"], 0)
        self.assertEqual(diff["residual_nll_signed_margin"], [2, -2])
        with self.assertRaises(ValueError):
            helper.stress_margin(good, result([2.0]))
        with self.assertRaisesRegex(ValueError, "different target audio"):
            helper.stress_margin(good, {**bad, "history": {"sha256": "other"}})

    def test_tail_sample_signed_means_and_disagreeing_gate_rank(self):
        helper = load("qwen_codebook_campaign")
        self.assertEqual(helper.stress_indices(30), {22, 25, 28})
        with self.assertRaises(ValueError):
            helper.stress_indices(7)
        names = ("talker_audio_nll", "residual_nll", "continue_nll")

        def score(vectors):
            return {
                "history": {"frames": 30, "sha256": "same"},
                "frames": [
                    {
                        "talker_audio_nll": 1.0,
                        "residual_nll_by_book": [1.0] * 15,
                        "continue_nll": 1.0,
                    }
                ]
                * 30
                + [{"end_eos_nll": 2.0}],
                "derivatives": {
                    str(i): {k: {"signed": v} for k in names}
                    for i, v in zip((22, 25, 28), vectors, strict=True)
                },
            }

        good = score([[0, 0, 0]] * 3)
        bad = score([[3, 2, 1], [1, 2, 3], [0, 0, 0]])
        margin = helper.stress_margin(good, bad)
        self.assertEqual(margin["gradient_decisions"], [22, 25, 28])
        self.assertEqual(margin["end_eos_nll"], 0)
        self.assertEqual(margin["residual_nll_signed_margin"], [4 / 3] * 3)
        agreement = [p["signed_spearman"] for p in margin["pairwise_position_ranking"]]
        self.assertAlmostEqual(agreement[0], -1.0)
        self.assertEqual(agreement[1:], [None, None])

    def test_swapping_mark_is_not_permission_to_change_icl_geometry(self):
        helper = load("qwen_codebook_campaign")
        original = {
            "attention_mask": "a",
            "position_ids": "p",
            "cache_position": "c",
            "cache_length_before": 0,
            "inputs_embeds": {"shape": [1, 3, 5], "sha256": "original"},
        }
        changed = {**original, "inputs_embeds": {"shape": [1, 3, 5], "sha256": "swap"}}
        self.assertEqual(helper._compare_geometry([original], [changed]), [0])
        self.assertEqual(
            helper._compare_geometry([original], [original], mark_changed=False), []
        )
        with self.assertRaisesRegex(ValueError, "conditioning change"):
            helper._compare_geometry([original], [original])
        with self.assertRaisesRegex(ValueError, "geometry"):
            helper._compare_geometry([original], [{**changed, "position_ids": "other"}])

    @unittest.skipIf(torch is None, "optional Torch unavailable")
    def test_continuation_and_token_terms_recover_joint_code0_nll(self):
        helper = load("qwen_codebook_campaign")
        gradients = load("research_qwen_gradients")
        assert torch is not None
        raw = torch.tensor([1.0, 0.0, -0.75, 4.0, 0.24], requires_grad=True)
        # Index 3 is not a valid audio code or EOS. A full-vocab softmax is wrong.
        joint = raw[[0, 1, 2, 4]].log_softmax(-1)
        with patch.dict(sys.modules, {"research_qwen_gradients": gradients}):
            cont = helper._nll_terms(raw, 4, 3, 1)
            end = helper._nll_terms(raw, 4, 3, None)
            self.assertTrue(
                torch.allclose(
                    cont["continue_nll"] + cont["talker_audio_nll"], -joint[1]
                )
            )
            self.assertTrue(torch.allclose(end["end_eos_nll"], -joint[-1]))
            with self.assertRaises(ValueError):
                helper._nll_terms(raw, 4, 3, 3)

    def test_partial_or_failed_diagnostics_cannot_complete(self):
        legacy = load("run-qwen-lora-hybrids")
        base = {
            "expected_counts": {"free": 0},
            "base_restored": True,
            "baseline_after_restore_exact": True,
        }
        for status in ("not_run", "partial_soft_deadline", "predictor_fd_discrepancy"):
            self.assertFalse(
                legacy.completion_status(
                    {**base, "codebooks": {"status": status}}
                ).startswith("completed")
            )
            self.assertFalse(
                legacy.completion_status(
                    {**base, "codebook_dynamic": {"status": status}}
                ).startswith("completed")
            )


if __name__ == "__main__":
    unittest.main()
