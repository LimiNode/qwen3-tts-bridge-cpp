"""CPU tests for book alignment, gradients and actual pinned inference replay."""

import importlib.util
import unittest
from pathlib import Path
from types import SimpleNamespace
from typing import Any

try:
    import torch as torch_module  # type: ignore[import-not-found]
except ModuleNotFoundError:
    torch_module = None

torch: Any = torch_module
path = Path(__file__).resolve().parents[2] / "scripts/qwen_predictor_probe.py"
spec = importlib.util.spec_from_file_location("qwen_predictor_probe", path)
assert spec and spec.loader
probe = importlib.util.module_from_spec(spec)
spec.loader.exec_module(probe)


@unittest.skipIf(torch is None, "optional research Torch unavailable")
class ResidualMetricTests(unittest.TestCase):
    def test_bookwise_nll_scores_c1_through_c15_without_shift(self):
        codes = torch.arange(16).unsqueeze(0)
        rows = torch.zeros(1, 15, 16)
        rows.scatter_(2, codes[:, 1:, None], 6.0)
        loss = probe.residual_nll(rows, codes)
        self.assertEqual(loss.shape, (1, 15))
        torch.testing.assert_close(loss, torch.log1p(torch.full_like(loss, 15)
                                                     * torch.exp(torch.tensor(-6.0))))
        codes[0, -1] = 0
        torch.testing.assert_close(probe.residual_nll(rows, codes)[0, -1],
                                   loss[0, -1] + 6.0)

    def test_kl_is_directional_and_only_candidate_gets_gradient(self):
        donor = torch.zeros(1, 15, 4, requires_grad=True)
        candidate = torch.tensor([4., 1., 0., 0.]).repeat(1, 15, 1).requires_grad_()
        kl = probe.residual_kl(donor, candidate)
        self.assertTrue((kl > 0).all())
        self.assertFalse(torch.allclose(kl, probe.residual_kl(candidate, donor)))
        self.assertTrue((probe.residual_kl(candidate, candidate) == 0).all())
        kl.mean().backward()
        self.assertIsNone(donor.grad)
        self.assertGreater(candidate.grad.abs().max().item(), 0)

    def test_rejects_nonfinite_empty_or_mismatched_frames(self):
        logits = torch.zeros(1, 15, 8)
        for codes in (torch.zeros(1, 15, dtype=torch.long),
                      torch.zeros(0, 16, dtype=torch.long),
                      torch.full((1, 16), 8, dtype=torch.long),
                      torch.zeros(1, 16, dtype=torch.float)):
            with self.assertRaises(ValueError):
                probe.residual_nll(logits, codes)
        with self.assertRaises(ValueError):
            probe.predictor_parity(logits + float("nan"), logits)
        with self.assertRaises(ValueError):
            probe.residual_kl(logits, logits.repeat(2, 1, 1))


@unittest.skipUnless(torch is not None and importlib.util.find_spec("qwen_tts"),
                     "optional research Qwen unavailable")
class PinnedPredictorTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from qwen_tts.core.models.configuration_qwen3_tts import (  # type: ignore
            Qwen3TTSTalkerCodePredictorConfig,
            Qwen3TTSTalkerConfig,
        )
        from qwen_tts.core.models.modeling_qwen3_tts import (  # type: ignore
            Qwen3TTSTalkerCodePredictorModelForConditionalGeneration,
        )

        config = Qwen3TTSTalkerCodePredictorConfig(
            hidden_size=16, vocab_size=32, intermediate_size=24, num_hidden_layers=1,
            num_attention_heads=4, num_key_value_heads=2, head_dim=4,
            num_code_groups=16, attn_implementation="eager",
        )
        talker_config = Qwen3TTSTalkerConfig(hidden_size=12)
        with torch.random.fork_rng(devices=[]):
            torch.random.default_generator.manual_seed(24)
            predictor = Qwen3TTSTalkerCodePredictorModelForConditionalGeneration(
                config, talker_config
            ).eval().requires_grad_(False)
            embedding = torch.nn.Embedding(32, 12).requires_grad_(False)
        cls.talker = SimpleNamespace(config=talker_config, code_predictor=predictor,
                                     get_input_embeddings=lambda: embedding)
        cls.codes = torch.arange(32).view(2, 16)
        cls.hidden = torch.linspace(-1, 1, 24).view(2, 12)

    def test_real_heads_match_fresh_incremental_cache_all_books(self):
        fast = probe.predictor_logits(self.talker, self.hidden, self.codes)
        ref = probe.predictor_logits(self.talker, self.hidden, self.codes,
                                     sequential=True)
        torch.testing.assert_close(fast, ref, rtol=2e-5, atol=1e-6)
        report = probe.predictor_parity(fast, ref)
        self.assertEqual(report["book_rows"], 30)
        self.assertEqual(len(report["max_abs_logits_by_book"]), 15)
        self.assertLess(report["max_abs_log_probs"], 1e-5)
        repeated = probe.predictor_logits(self.talker, self.hidden, self.codes,
                                          sequential=True)
        self.assertTrue(torch.equal(ref, repeated))

    def test_no_future_code_leaks_into_target(self):
        fast = probe.predictor_logits(self.talker, self.hidden, self.codes)
        tail_edit = self.codes.clone()
        tail_edit[:, 15] ^= 1
        self.assertTrue(torch.equal(
            probe.predictor_logits(self.talker, self.hidden, tail_edit), fast))
        prefix_edit = self.codes.clone()
        prefix_edit[:, 7] ^= 1
        changed = probe.predictor_logits(self.talker, self.hidden, prefix_edit)
        self.assertTrue(torch.equal(changed[:, :7], fast[:, :7]))
        self.assertFalse(torch.equal(changed[:, 7], fast[:, 7]))

    def test_hidden_swap_and_frozen_predictor_backward(self):
        forward = probe.predictor_logits
        hidden = self.hidden.clone().requires_grad_()
        parallel = forward(self.talker, hidden, self.codes)
        ref = forward(self.talker, hidden, self.codes, sequential=True)
        grad, = torch.autograd.grad(probe.residual_nll(parallel, self.codes).mean(),
                                    hidden)
        grad_ref, = torch.autograd.grad(probe.residual_nll(ref, self.codes).mean(),
                                        hidden)
        self.assertGreater(grad.abs().max().item(), 0)
        torch.testing.assert_close(grad, grad_ref, atol=1e-6, rtol=2e-5)
        swapped = forward(self.talker, self.hidden.flip(0), self.codes)
        self.assertFalse(torch.equal(swapped, parallel))
        self.assertTrue(all(param.grad is None and not param.requires_grad
                            for param in self.talker.code_predictor.parameters()))


if __name__ == "__main__":
    unittest.main()
