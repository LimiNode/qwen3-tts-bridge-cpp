"""Model-free CPU checks of the independent realized spectral-edit audit."""

import importlib.util
import unittest
from pathlib import Path
from types import SimpleNamespace
from typing import Any

try:
    import torch  # type: ignore[import-not-found]
except ModuleNotFoundError:
    torch = None


def _load(stem: str) -> Any:
    path = Path(__file__).parents[2] / "scripts" / (stem + ".py")
    spec = importlib.util.spec_from_file_location(stem, path)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@unittest.skipIf(torch is None, "optional research PyTorch unavailable")
class SpectralAuditTests(unittest.TestCase):
    def setUp(self):
        assert torch is not None
        self.audit = _load("qwen_lora_spectrum")
        self.edits = _load("qwen_codebook_candidate")
        self.base = torch.tensor([[0.5, 1, 2], [1, 0.5, -1]]).to(torch.bfloat16)
        self.b = torch.diag(torch.tensor([2.0, 1.0]))
        self.a = torch.tensor([[1.0, 0, 0], [0, 1.0, 0]])

    def test_matched_design_norm_is_not_a_claim_of_equal_rounded_edits(self):
        result = self.audit.measure(
            self.base, self.b, self.a, 2, [4.0, 2.0], self.edits
        )
        self.assertTrue(result["anchor_tensor_exact"])
        self.assertEqual(result["rank_at_fp32_resolution"], 2)
        alternatives = result["alternatives"]
        self.assertAlmostEqual(alternatives["top"]["coefficient_change"], 0.05)
        self.assertAlmostEqual(alternatives["reverse"]["coefficient_change"], -0.05)
        for item in alternatives.values():
            self.assertAlmostEqual(item["fp32_design_norm"], 0.2)
            self.assertGreater(item["cosine_realized_vs_requested"], 0.99)
            self.assertEqual(item["elements_changed_vs_anchor"], 1)

    def test_rejects_reversed_realized_edit_even_when_spectrum_and_noop_pass(self):
        bad = SimpleNamespace(
            spectral_basis=self.edits.spectral_basis,
            materialize=lambda w, b, a, scale, step, basis, i: self.edits.materialize(
                w, b, a, scale, -step, basis, i
            ),
        )
        with self.assertRaisesRegex(ValueError, "signed direction"):
            self.audit.measure(self.base, self.b, self.a, 2, [4.0, 2.0], bad)
