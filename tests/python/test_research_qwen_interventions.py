"""CPU synthetic qualification of reversible source-lab interventions."""

from __future__ import annotations

import importlib.util
import unittest
from pathlib import Path
from typing import Any
from unittest.mock import patch

try:
    import torch as torch_module  # type: ignore[import-not-found]
except ModuleNotFoundError:  # pragma: no cover
    torch_module = None

torch: Any = torch_module


def load_module() -> Any:
    path = Path(__file__).parents[2] / "scripts" / "research_qwen_interventions.py"
    spec = importlib.util.spec_from_file_location("research_qwen_interventions", path)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def make_talker() -> Any:
    """Match Qwen's Tensor-first tuple outputs and gated MLP hook boundaries."""
    class Attention(torch.nn.Module):
        def __init__(self: Any) -> None:
            super().__init__()
            self.proj = torch.nn.Linear(4, 4, bias=False)

        def forward(self: Any, hidden_states: Any) -> Any:
            return self.proj(hidden_states), "preserved-attention-metadata"

    class Mlp(torch.nn.Module):
        def __init__(self: Any) -> None:
            super().__init__()
            self.gate_proj = torch.nn.Linear(4, 6, bias=False)
            self.up_proj = torch.nn.Linear(4, 6, bias=False)
            self.down_proj = torch.nn.Linear(6, 4, bias=False)

        def forward(self: Any, hidden_states: Any) -> Any:
            gated = self.gate_proj(hidden_states).sigmoid() * self.up_proj(
                hidden_states
            )
            return self.down_proj(gated)

    class Layer(torch.nn.Module):
        def __init__(self: Any) -> None:
            super().__init__()
            self.self_attn = Attention()
            self.mlp = Mlp()
            self.input_layernorm = torch.nn.RMSNorm(4, eps=1e-5)
            self.post_attention_layernorm = torch.nn.RMSNorm(4, eps=1e-5)

        def forward(self: Any, hidden_states: Any) -> Any:
            attention, metadata = self.self_attn(self.input_layernorm(hidden_states))
            residual = hidden_states + attention
            result = residual + self.mlp(self.post_attention_layernorm(residual))
            return result, metadata

    class Decoder(torch.nn.Module):
        def __init__(self: Any) -> None:
            super().__init__()
            self.layers = torch.nn.ModuleList([Layer(), Layer()])
            self.norm = torch.nn.RMSNorm(4, eps=0.125)

        def forward(self: Any, hidden_states: Any) -> Any:
            for layer in self.layers:
                hidden_states = layer(hidden_states)[0]
            return self.norm(hidden_states)

    class Talker(torch.nn.Module):
        def __init__(self: Any) -> None:
            super().__init__()
            self.model = Decoder()
            self.codec_head = torch.nn.Linear(4, 7, bias=False)

        def forward(self: Any, hidden_states: Any) -> Any:
            return self.codec_head(self.model(hidden_states))

    talker = Talker().eval()
    with torch.no_grad():
        for _name, parameter in talker.named_parameters():
            if parameter.ndim == 1:
                parameter.copy_(torch.tensor([0.75, 1.25, 1.5, 2.0]))
            else:
                values = torch.arange(parameter.numel(), dtype=torch.float32)
                parameter.copy_((values.reshape(parameter.shape) % 9 - 4) / 13)
    return talker


class InterventionConfigurationTests(unittest.TestCase):
    def setUp(self) -> None:
        self.module = load_module()

    def test_exact_layer_and_component_validation(self) -> None:
        for layer, component in [(-1, "mlp"), (True, "mlp"), (0, "guess")]:
            with self.subTest(layer=layer, component=component):
                with self.assertRaises(ValueError):
                    self.module.ActivationTarget(layer, component)

    def test_selective_lora_strength_precedence_and_validation(self) -> None:
        names = [
            "talker.model.layers.0.self_attn.q_proj.weight",
            "talker.model.layers.0.mlp.down_proj.weight",
            "talker.model.layers.1.mlp.up_proj.weight",
        ]
        resolved = self.module.resolve_lora_strengths(
            names, default=0.25, layer_strengths={0: 0.35},
            target_strengths={names[0]: 0.5},
        )
        self.assertEqual(list(resolved.values()), [0.5, 0.35, 0.25])
        for kwargs in [
            {"default": float("nan")}, {"default": -0.1},
            {"layer_strengths": {2: 0.5}}, {"layer_strengths": {True: 0.5}},
            {"target_strengths": {"unknown": 0.5}},
        ]:
            with self.subTest(kwargs=kwargs), self.assertRaises(ValueError):
                self.module.resolve_lora_strengths(names, **kwargs)


@unittest.skipUnless(torch is not None, "research PyTorch stack is unavailable")
class ActivationInterventionTests(unittest.TestCase):
    def setUp(self) -> None:
        self.module = load_module()
        self.talker = make_talker()
        self.input = torch.tensor([[[0.2, -0.5, 0.7, 1.1], [1.3, 0.2, -0.6, 0.4]]])
        self.baseline = self.talker(self.input).detach().clone()
        self.attention = self.module.ActivationTarget(0, "attention")
        self.mlp = self.module.ActivationTarget(0, "mlp")

    def assert_clean(self) -> None:
        for module in self.talker.modules():
            self.assertFalse(module._forward_hooks)
            self.assertFalse(module._forward_pre_hooks)
        self.assertTrue(torch.equal(self.talker(self.input), self.baseline))

    def test_collection_noop_all_sites_owned_snapshots_and_summary(self) -> None:
        targets = [
            self.module.ActivationTarget(layer, component)
            for layer in range(2)
            for component in [
                "residual_input", "residual", "attention", "mlp", "mlp_intermediate"
            ]
        ]
        with self.module.ActivationCollector(self.talker, targets) as collector:
            self.assertTrue(torch.equal(self.talker(self.input), self.baseline))
        self.assertEqual(len(collector.records), 10)
        self.assertEqual(collector.bytes_recorded, 352)
        self.assertTrue(all(row["finite"] for row in collector.summary()))
        for record in collector.records:
            self.assertFalse(record.tensor.requires_grad)
            self.assertEqual(record.tensor.device.type, "cpu")
        snapshot = collector.records[0].tensor.clone()
        self.input.add_(1)
        self.assertTrue(torch.equal(collector.records[0].tensor, snapshot))
        self.input.sub_(1)
        # Floating-point add/sub is not necessarily bit-exact: restore exact input.
        self.input.copy_(snapshot)
        self.assert_clean()

    def test_limits_fail_before_snapshot_and_remove_hooks(self) -> None:
        collector = self.module.ActivationCollector(
            self.talker, [self.attention], max_bytes=1
        )
        with self.assertRaisesRegex(RuntimeError, "byte budget"):
            with collector:
                self.talker(self.input)
        self.assertEqual(collector.records, [])
        self.assert_clean()
        collector = self.module.ActivationCollector(
            self.talker, [self.attention, self.mlp], max_records=1
        )
        with self.assertRaisesRegex(RuntimeError, "record budget"):
            with collector:
                self.talker(self.input)
        self.assertEqual(len(collector.records), 1)
        self.assert_clean()

    def test_collection_token_selection_and_context_reuse(self) -> None:
        collector = self.module.ActivationCollector(
            self.talker, [self.attention], token_positions=[1], max_bytes=16
        )
        for _ in range(2):
            with collector:
                self.talker(self.input)
            self.assertEqual(len(collector.records), 1)
            self.assertEqual(collector.records[0].tensor.shape, (1, 1, 4))
            self.assertEqual(collector.bytes_recorded, 16)
        self.assert_clean()

    def test_invalid_sites_and_hook_registration_failure_leave_no_hooks(self) -> None:
        targets = [self.attention, self.module.ActivationTarget(99, "mlp")]
        with self.assertRaises(ValueError):
            with self.module.ActivationCollector(self.talker, targets):
                self.fail("invalid sites must fail during entry")
        with patch.object(
            self.talker.model.layers[0].mlp, "register_forward_hook",
            side_effect=RuntimeError("registration failed"),
        ):
            with self.assertRaisesRegex(RuntimeError, "registration failed"):
                with self.module.ActivationCollector(
                    self.talker, [self.attention, self.mlp]
                ):
                    self.fail("registration must fail during entry")
        self.assert_clean()

    def test_noop_activation_patch_reproduces_two_call_trajectory(self) -> None:
        with self.module.ActivationCollector(
            self.talker, [self.attention, self.mlp]
        ) as source:
            self.talker(self.input)
            self.talker(self.input)
        with self.module.ActivationPatch(self.talker, source.patches()) as intervention:
            for _ in range(2):
                self.assertTrue(torch.equal(self.talker(self.input), self.baseline))
        self.assertEqual(len(intervention.applied), 4)
        self.assert_clean()

    def test_patch_between_weight_states_recovers_source_at_exact_component(
        self,
    ) -> None:
        with self.module.ActivationCollector(self.talker, [self.mlp]) as source:
            self.talker(self.input)
        name = "model.layers.0.mlp.down_proj.weight"
        delta = torch.full_like(self.talker.state_dict()[name], 0.4)
        with self.module.ReversibleWeightEdit(self.talker, {name: delta}):
            self.assertFalse(torch.equal(self.talker(self.input), self.baseline))
            with self.module.ActivationPatch(self.talker, source.patches()):
                self.assertTrue(torch.equal(self.talker(self.input), self.baseline))
            self.assertFalse(torch.equal(self.talker(self.input), self.baseline))
        self.assert_clean()

    def test_patch_preserves_unselected_positions_and_attention_metadata(self) -> None:
        with self.module.ActivationCollector(self.talker, [self.attention]) as source:
            self.talker(self.input)
        replacement = torch.zeros((1, 1, 4))
        with self.module.ActivationPatch(
            self.talker, {self.attention: {0: replacement}}, token_positions=[1]
        ):
            with self.module.ActivationCollector(
                self.talker, [self.attention]
            ) as changed:
                _, metadata = self.talker.model.layers[0](hidden_states=self.input)
                self.assertEqual(metadata, "preserved-attention-metadata")
        before = source.records[0].tensor
        after = changed.records[0].tensor
        self.assertTrue(torch.equal(before[:, :1], after[:, :1]))
        self.assertTrue(torch.equal(after[:, 1:], replacement))
        self.assert_clean()

    def test_patch_validation_and_missing_calls_are_not_silent_success(self) -> None:
        for replacement in [torch.zeros(1, 1, 4), torch.zeros(1, 2, 4).double()]:
            with self.subTest(shape=replacement.shape, dtype=replacement.dtype):
                with self.assertRaises(ValueError):
                    with self.module.ActivationPatch(
                        self.talker, {self.attention: {0: replacement}}
                    ):
                        self.talker(self.input)
                self.assert_clean()
        with self.assertRaisesRegex(RuntimeError, "not all requested"):
            with self.module.ActivationPatch(
                self.talker, {self.attention: {1: torch.zeros(1, 2, 4)}}
            ):
                self.talker(self.input)
        self.assert_clean()

    def test_neuron_ablation_targets_gated_intermediate_not_mlp_output(self) -> None:
        target = self.module.ActivationTarget(0, "mlp_intermediate")
        with self.module.ActivationCollector(self.talker, [target]) as source:
            self.talker(self.input)
        with self.module.NeuronAblation(
            self.talker, [target], [1, 4], token_positions=[1]
        ):
            with self.module.ActivationCollector(self.talker, [target]) as changed:
                self.assertFalse(torch.equal(self.talker(self.input), self.baseline))
        expected = source.records[0].tensor.clone()
        expected[:, 1, [1, 4]] = 0
        self.assertTrue(torch.equal(changed.records[0].tensor, expected))
        self.assertEqual(expected.shape[-1], 6)
        self.assert_clean()

    def test_direction_ablation_local_projection_and_exact_noop(self) -> None:
        direction = torch.tensor([0.0, 1.0, 0.0, 0.0])
        with self.module.ActivationCollector(self.talker, [self.attention]) as source:
            self.talker(self.input)
        with self.module.DirectionAblation(
            self.talker, [self.attention], direction, token_positions=[0]
        ):
            with self.module.ActivationCollector(
                self.talker, [self.attention]
            ) as changed:
                self.talker(self.input)
        expected = source.records[0].tensor.clone()
        expected[:, 0, 1] = 0
        self.assertTrue(torch.equal(changed.records[0].tensor, expected))
        with self.module.DirectionAblation(
            self.talker, [self.attention], direction, strength=0
        ):
            self.assertTrue(torch.equal(self.talker(self.input), self.baseline))
        self.assert_clean()

    def test_real_final_norm_and_codec_head_lens_not_surrogate(self) -> None:
        target = self.module.ActivationTarget(1, "residual")
        with self.module.ActivationCollector(self.talker, [target]) as collector:
            self.talker(self.input)
        residual = collector.records[0].tensor
        actual = self.module.logit_lens(self.talker, residual)
        self.assertTrue(torch.equal(actual, self.baseline))
        self.assertFalse(torch.equal(self.talker.codec_head(residual), actual))
        self.assertFalse(actual.requires_grad)
        self.assert_clean()

    def test_hook_exceptions_cleanup_and_repeat_baseline_parity(self) -> None:
        contexts = [
            self.module.ActivationCollector(self.talker, [self.attention]),
            self.module.NeuronAblation(self.talker, [self.mlp], [0]),
            self.module.DirectionAblation(
                self.talker, [self.attention], torch.ones(4)
            ),
        ]
        for context in contexts:
            with self.subTest(context=type(context).__name__):
                with self.assertRaisesRegex(RuntimeError, "deliberate"):
                    with context:
                        self.talker(self.input)
                        raise RuntimeError("deliberate")
                self.assert_clean()

    def test_invalid_direction_neurons_and_positions_fail_closed(self) -> None:
        for vector in [torch.zeros(4), torch.ones(2, 2), torch.tensor([float("nan")])]:
            with self.subTest(vector=vector), self.assertRaises(ValueError):
                self.module.DirectionAblation(self.talker, [self.attention], vector)
        for context in [
            self.module.NeuronAblation(self.talker, [self.mlp], [99]),
            self.module.DirectionAblation(self.talker, [self.attention], torch.ones(3)),
            self.module.ActivationCollector(
                self.talker, [self.attention], token_positions=[99]
            ),
        ]:
            with self.subTest(context=type(context).__name__):
                with self.assertRaises(ValueError):
                    with context:
                        self.talker(self.input)
                self.assert_clean()


@unittest.skipUnless(torch is not None, "research PyTorch stack is unavailable")
class ReversibleWeightEditTests(unittest.TestCase):
    def setUp(self) -> None:
        self.module = load_module()
        self.talker = make_talker()
        self.name = "model.layers.0.mlp.down_proj.weight"
        self.state = {
            name: value.clone() for name, value in self.talker.state_dict().items()
        }

    def assert_restored(self) -> None:
        for name, tensor in self.talker.state_dict().items():
            self.assertTrue(torch.equal(tensor, self.state[name]), name)

    def test_edit_only_selected_tensor_and_verify_restore(self) -> None:
        delta = torch.full_like(self.state[self.name], 0.25)
        intervention = self.module.ReversibleWeightEdit(
            self.talker, {self.name: delta}, strengths={self.name: 0.35}
        )
        with intervention:
            for name, tensor in self.talker.state_dict().items():
                expected = (
                    self.state[name] + delta * 0.35
                    if name == self.name
                    else self.state[name]
                )
                self.assertTrue(torch.equal(tensor, expected), name)
        self.assertTrue(intervention.restored)
        self.assertEqual(
            intervention.backup_bytes, delta.numel() * delta.element_size()
        )
        self.assert_restored()

    def test_exception_restore_and_second_baseline_exact(self) -> None:
        inputs = torch.ones(1, 2, 4)
        baseline = self.talker(inputs).detach().clone()
        intervention = self.module.ReversibleWeightEdit(
            self.talker, {self.name: torch.ones_like(self.state[self.name])}
        )
        with self.assertRaisesRegex(RuntimeError, "deliberate"):
            with intervention:
                self.assertFalse(torch.equal(self.talker(inputs), baseline))
                raise RuntimeError("deliberate")
        self.assertTrue(intervention.restored)
        self.assert_restored()
        self.assertTrue(torch.equal(self.talker(inputs), baseline))

    def test_zero_strength_and_exact_replacement(self) -> None:
        delta = torch.ones_like(self.state[self.name])
        with self.module.ReversibleWeightEdit(
            self.talker, {self.name: delta}, strengths={self.name: 0}
        ):
            self.assert_restored()
        with self.module.ReversibleWeightEdit(
            self.talker, {self.name: delta}, mode="replace"
        ):
            self.assertTrue(torch.equal(self.talker.state_dict()[self.name], delta))
        self.assert_restored()

    def test_invalid_edits_budget_and_reentry_do_not_mutate_weights(self) -> None:
        for edits, kwargs in [
            ({"unknown": torch.ones(1)}, {}),
            ({self.name: torch.ones(1)}, {}),
            (
                {self.name: torch.zeros_like(self.state[self.name]).double()},
                {"mode": "replace"},
            ),
            (
                {self.name: torch.ones_like(self.state[self.name])},
                {"max_backup_bytes": 1},
            ),
        ]:
            with self.subTest(kwargs=kwargs), self.assertRaises(
                (ValueError, RuntimeError)
            ):
                with self.module.ReversibleWeightEdit(self.talker, edits, **kwargs):
                    self.fail("invalid edit must fail before application")
            self.assert_restored()
        intervention = self.module.ReversibleWeightEdit(
            self.talker, {self.name: torch.ones_like(self.state[self.name])}
        )
        with intervention:
            with self.assertRaisesRegex(RuntimeError, "already active"):
                intervention.__enter__()
        self.assert_restored()


if __name__ == "__main__":
    unittest.main()
