"""Model-free checks for nonempty causal evidence and independent controls."""

import importlib.util
import unittest
from pathlib import Path
from types import SimpleNamespace
from typing import Any

try:
    import numpy as numpy_module  # type: ignore[import-not-found]
except ModuleNotFoundError:
    numpy_module = None

try:
    import torch as torch_module  # type: ignore[import-not-found]
except ModuleNotFoundError:
    torch_module = None

np: Any = numpy_module
torch: Any = torch_module


def load_module() -> Any:
    path = Path(__file__).parents[2] / "scripts" / "research_qwen_causal.py"
    spec = importlib.util.spec_from_file_location("research_qwen_causal", path)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@unittest.skipIf(
    torch is None or np is None, "requires optional research PyTorch/NumPy"
)
class CausalEvidenceTests(unittest.TestCase):
    def setUp(self) -> None:
        self.module = load_module()

    def test_metrics_use_explicit_continuation_tokens(self) -> None:
        result = self.module.eos_metrics(
            torch.tensor([100.0, 2.0, 4.0, 3.0]), 2, [1, 3]
        )
        self.assertEqual(result["raw_eos_rank"], 2)
        self.assertEqual(result["raw_eos_margin"], 1)
        self.assertEqual(result["best_continuation_id"], 3)
        with self.assertRaises(ValueError):
            self.module.eos_metrics(torch.zeros(4), 2, [2])

    def test_equality_rejects_empty_or_changed_evidence(self) -> None:
        value = {
            "codes": np.ones((2, 16)),
            "pcm": np.ones(40),
            "inputs": [{"input": "exact-hash"}],
            "logits": [torch.ones(4)],
        }
        self.module.require_trajectory_equal(value, value)
        for key, changed in (
            ("codes", np.zeros((2, 16))),
            ("pcm", np.array([])),
            ("inputs", []),
            ("logits", [torch.zeros(4)]),
        ):
            with self.subTest(key=key), self.assertRaises(ValueError):
                self.module.require_trajectory_equal(value, {**value, key: changed})

    def test_control_norm_and_rng_independence(self) -> None:
        recipient = torch.zeros(1, 3, 16)
        donor = torch.ones_like(recipient)
        state = torch.random.get_rng_state()
        result = self.module.norm_matched_control(recipient, donor, seed=73)
        self.assertTrue(torch.equal(state, torch.random.get_rng_state()))
        self.assertTrue(torch.allclose(result.norm(dim=-1), donor.norm(dim=-1)))
        self.assertFalse(torch.equal(result, donor))
        self.assertTrue(
            torch.equal(
                result, self.module.norm_matched_control(recipient, donor, seed=73)
            )
        )

    def test_bf16_signatures_bind_exact_bytes(self) -> None:
        value = torch.ones(1, 2, 3, dtype=torch.bfloat16)
        original = self.module.tensor_signature(value)
        self.assertEqual(original, self.module.tensor_signature(value.clone()))
        value[0, 0, 0] = 2
        self.assertNotEqual(original, self.module.tensor_signature(value))

    def test_phase_patch_calls_controls_and_no_aliasing(self) -> None:
        recipient = {i: torch.zeros(1, 3 if i == 0 else 1, 8) for i in range(4)}
        donor = {i: value + 1 for i, value in recipient.items()}
        rng = torch.random.get_rng_state()
        for phase, expected in (
            ("all", [0, 1, 2, 3]),
            ("prefill", [0]),
            ("decode", [1, 2, 3]),
            ("terminal", [3]),
        ):
            for kind in ("self", "donor", "random"):
                patches, summary = self.module.phase_patch(
                    recipient, donor, phase=phase, kind=kind, seed=100
                )
                self.assertEqual(list(patches), expected)
                self.assertEqual(summary["calls"], expected)
                for call, value in patches.items():
                    if kind == "self":
                        self.assertTrue(torch.equal(value, recipient[call]))
                    elif kind == "donor":
                        self.assertTrue(torch.equal(value, donor[call]))
                    else:
                        self.assertTrue(
                            torch.allclose(value.norm(dim=-1), donor[call].norm(dim=-1))
                        )
                    value.zero_()
        self.assertTrue(torch.equal(rng, torch.random.get_rng_state()))
        self.assertTrue(all(bool(value.eq(1).all()) for value in donor.values()))
        with self.assertRaises(ValueError):
            self.module.phase_patch(
                {1: recipient[1]}, donor, phase="all", kind="self", seed=1
            )

    def test_equal_donors_yield_exact_negative_controls(self) -> None:
        values = {i: torch.ones(1, 1, 8) for i in range(3)}
        for kind in ("self", "donor", "random"):
            patches, summary = self.module.phase_patch(
                values, values, phase="all", kind=kind, seed=123
            )
            self.assertTrue(all(torch.equal(patches[i], values[i]) for i in values))
            self.assertTrue(
                all(n["realized_delta_l2"] == 0 for n in summary["norms"].values())
            )

    def test_audit_observes_real_inputs_and_removes_hooks_on_exception(self) -> None:
        class Decoder(torch.nn.Module):
            def forward(self, **kwargs: Any) -> Any:
                return kwargs["inputs_embeds"]

        talker = SimpleNamespace(model=Decoder(), codec_head=torch.nn.Linear(4, 7))
        audit = self.module.ForwardAudit(talker)
        inputs = {
            "inputs_embeds": torch.ones(1, 2, 4),
            "cache_position": torch.arange(2),
            "position_ids": torch.arange(2).reshape(1, 2),
            "attention_mask": torch.ones(1, 2),
            "past_key_values": SimpleNamespace(get_seq_length=lambda: 0),
        }
        with self.assertRaisesRegex(RuntimeError, "injected"):
            with audit:
                talker.codec_head(talker.model(**inputs))
                raise RuntimeError("injected")
        self.assertEqual(len(audit.inputs), 1)
        self.assertEqual(len(audit.logits), 1)
        self.assertEqual(audit.logits[0].shape, (7,))
        self.assertFalse(talker.model._forward_pre_hooks)
        self.assertFalse(talker.codec_head._forward_hooks)
        inputs["past_key_values"] = SimpleNamespace(get_seq_length=lambda: 9)
        with self.assertRaisesRegex(RuntimeError, "fresh cache"):
            with audit:
                talker.model(**inputs)


if __name__ == "__main__":
    unittest.main()
