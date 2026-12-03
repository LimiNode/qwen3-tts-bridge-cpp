"""Model-free checks for the independent first-window numerical audit."""

import importlib.util
import unittest
from pathlib import Path

module = Path(__file__).parents[2] / "scripts/summarize-qwen-codebook-fit.py"
spec = importlib.util.spec_from_file_location("codebook_fit_summary", module)
assert spec is not None and spec.loader is not None
audit = importlib.util.module_from_spec(spec)
spec.loader.exec_module(audit)


class CodebookFitSummaryTests(unittest.TestCase):
    def test_tied_ranks_are_averaged_and_constant_is_uninformative(self):
        self.assertAlmostEqual(audit.spearman([1, 1, 3], [3, 3, 1]), -1)
        self.assertIsNone(audit.spearman([3, 3], [-1, 2]))

    def test_separate_terminal_and_all_residual_labels(self):
        row = {
            "talker_audio_nll": 1,
            "continue_nll": 2,
            "residual_nll_by_book": [0] * 15,
        }
        record = {
            "frames": [
                row,
                {**row, "residual_nll_by_book": list(range(15))},
                {"end_eos_nll": 300},
            ]
        }
        means = audit.term_means(record, [0, 1])
        self.assertEqual(
            means, {"talker_audio_nll": 1, "continue_nll": 2, "residual_nll": 3.5}
        )
        with self.assertRaisesRegex(ValueError, "incomplete residual"):
            audit.frame_value({"residual_nll_by_book": [0] * 14}, "residual_nll")

    def test_rejects_mismatched_derivative_and_divergent_reconstruction(self):
        with self.assertRaises(ValueError):
            audit.vector_mean([[1, 2], [6]])
        with self.assertRaises(ValueError):
            audit.require_close(float("nan"), 0)
        with self.assertRaises(ValueError):
            audit.require_close(1, 0)
