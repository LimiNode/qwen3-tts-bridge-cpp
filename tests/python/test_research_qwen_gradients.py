"""Synthetic CPU qualification; does not qualify Qwen's real differentiable path."""

import importlib.util
import sys
import unittest
from pathlib import Path
from types import SimpleNamespace
from typing import Any
from unittest.mock import patch

try:
    import torch as torch_module  # type: ignore[import-not-found]
except ModuleNotFoundError:
    torch_module = None

torch: Any = torch_module


def load(name="research_qwen_gradients") -> Any:
    path = Path(__file__).parents[2] / "scripts" / (name + ".py")
    spec = importlib.util.spec_from_file_location(name, path)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def fixture() -> Any:
    class Cache:
        def __init__(self, value):
            self.value = value

        def get_seq_length(self):
            return self.value.shape[1]

    class Decoder(torch.nn.Module):
        def __init__(self):
            super().__init__()
            self.proj = torch.nn.Linear(4, 4, bias=False)
            self.norm = torch.nn.RMSNorm(4, eps=0.125)

        def forward(self, *, inputs_embeds, past_key_values=None, **kwargs):
            del kwargs
            hidden = self.proj(inputs_embeds)
            if past_key_values is not None:
                # Cache keeps autograd ancestry and conditions future decisions.
                hidden = hidden + past_key_values.value.mean(1, keepdim=True)
                values = torch.cat((past_key_values.value, hidden), dim=1)
            else:
                values = hidden
            return SimpleNamespace(last_hidden_state=self.norm(hidden),
                                   past_key_values=Cache(values))

    class Talker(torch.nn.Module):
        def __init__(self):
            super().__init__()
            self.model = Decoder()
            self.codec_head = torch.nn.Linear(4, 7, bias=False)

    wrapper = torch.nn.Module()
    wrapper.talker = Talker().eval()
    with torch.no_grad():
        for parameter in wrapper.parameters():
            if parameter.ndim == 1:
                parameter.fill_(1.0)
            else:
                parameter.copy_((torch.arange(parameter.numel()).reshape(
                    parameter.shape
                ) % 9 - 4).float() / 13)
    return wrapper


@unittest.skipIf(torch is None, "optional research Torch unavailable")
class DifferentiableResearchTests(unittest.TestCase):
    def setUp(self):
        self.module = load()
        self.model = fixture()
        self.key = "talker.model.proj.weight"
        self.factors = {self.key: (torch.eye(4) * 0.1, torch.eye(4))}
        self.tape = self.module.DecoderInputTape(self.model.talker)
        self.logits = []
        with torch.inference_mode(), self.tape:
            cache = None
            for index in range(3):
                size = 2 if index == 0 else 1
                offset = 0 if cache is None else cache.get_seq_length()
                output = self.model.talker.model(
                    inputs_embeds=(
                        torch.arange(4 * size).reshape(1, size, 4).float() / 5
                    ),
                    attention_mask=torch.ones(1, offset + size, dtype=torch.long),
                    position_ids=torch.arange(offset, offset + size).view(1, 1, -1),
                    cache_position=torch.arange(offset, offset + size),
                    past_key_values=cache, use_cache=True,
                )
                cache = output.past_key_values
                self.logits.append(self.model.talker.codec_head(
                    output.last_hidden_state
                )[0, -1].float().clone())

    def forward(self):
        return self.module.forward_tape(self.model.talker, self.tape, 2)

    def test_exact_zero_gate_and_fresh_cache_repeated_replay(self):
        original = {
            key: value.clone() for key, value in self.model.state_dict().items()
        }
        flags = [p.requires_grad for p in self.model.parameters()]
        with self.module.LoRAGates(self.model, self.factors, scale=2) as scope:
            self.assertTrue(torch.equal(self.forward(), self.logits[2]))
            self.assertTrue(torch.equal(self.forward(), self.forward()))
            self.assertFalse(any(p.requires_grad for p in self.model.parameters()))
            metric = self.module.eos_log_odds(self.forward(), 6, range(6))
            gradient, = torch.autograd.grad(metric, scope.gates)
            self.assertTrue(torch.isfinite(gradient).all())
            self.assertGreater(float(gradient.abs().max()), 0)
        self.assertEqual([p.requires_grad for p in self.model.parameters()], flags)
        self.assertTrue(torch.equal(self.forward(), self.logits[2]))
        for key, value in self.model.state_dict().items():
            self.assertTrue(torch.equal(value, original[key]))

    def test_gate_gradient_matches_finite_difference_on_full_cache_path(self):
        with self.module.LoRAGates(self.model, self.factors, scale=2) as scope:
            def evaluate():
                return self.module.eos_log_odds(self.forward(), 6, range(6))
            derivative, = torch.autograd.grad(evaluate(), scope.gates)
            with torch.no_grad():
                scope.gates.fill_(0.01)
                positive = float(evaluate())
                scope.gates.fill_(-0.01)
                negative = float(evaluate())
            self.assertAlmostEqual(float(derivative[0]), (positive - negative) / 0.02,
                                   delta=1e-3)

    def test_multirow_tape_uses_one_kv_chain_and_exact_individual_jacobians(self):
        decisions = {0, 1, 2}
        with self.module.LoRAGates(self.model, self.factors, scale=2) as scope:
            calls = []
            observer = self.model.talker.model.register_forward_hook(
                lambda _module, _args, _out: calls.append(1)
            )
            try:
                shared = self.module.forward_tape_rows(
                    self.model.talker, self.tape, decisions
                )
            finally:
                observer.remove()
            self.assertEqual(len(calls), 3)
            for idx in sorted(decisions):
                row, hidden = shared[idx]
                single = self.module.forward_tape(self.model.talker, self.tape, idx)
                self.assertTrue(torch.equal(row, single))
                self.assertEqual(tuple(hidden.shape), (1, 1, 4))
                joint, = torch.autograd.grad(
                    row.logsumexp(0), scope.gates, retain_graph=idx < 2
                )
                separate, = torch.autograd.grad(single.logsumexp(0), scope.gates)
                self.assertTrue(torch.equal(joint, separate))

    def test_scoring_shared_tape_keeps_all_short_terms_and_terminal_separate(self):
        campaign = load("qwen_codebook_campaign")
        probe = load("qwen_predictor_probe")
        talker = self.model.talker
        talker.config = SimpleNamespace(
            codec_eos_token_id=6, code_predictor_config=SimpleNamespace(vocab_size=4)
        )
        decisions = {0, 1, 2}
        codes = torch.arange(32).view(2, 16) % 4
        with torch.no_grad():
            saved = self.module.forward_tape_rows(talker, self.tape, decisions)
            hidden = torch.cat([saved[i][1] for i in sorted(decisions)], dim=0)

        # A small deterministic residual head exercises the real aligned loss,
        # donor KL, multi-position backwards and EOS branch (no residual label).
        def sub(_talker, h, frame, **_):
            return (h + 0.1 * frame[:, :1, None]).expand(-1, 15, -1)

        with (
            patch.dict(sys.modules, {"research_qwen_gradients": self.module,
                                     "qwen_predictor_probe": probe}),
            patch.object(probe, "predictor_logits", new=sub),
            self.module.LoRAGates(self.model, self.factors, scale=2) as gates,
        ):
            limits = {
                "parity_max_abs_logit": 0.5, "parity_max_abs_target_logprob": 0.25
            }
            args = (talker, codes, {"logits": self.logits}, hidden, limits)
            _, donor = campaign._score(
                *args, None, set(), None, None, float("inf"), check_fd=False
            )
            result, _ = campaign._score(
                *args, donor, decisions, gates, self.tape, float("inf"), check_fd=False
            )
        self.assertEqual(len(result["frames"]), 3)
        self.assertEqual(len(result["frames"][0]["residual_nll_by_book"]), 15)
        for i in ("0", "1"):
            self.assertEqual(set(result["derivatives"][i]), {
                "continue_nll", "talker_audio_nll", "residual_nll", "residual_kl",
                "audio_kl",
            })
            self.assertNotEqual(result["derivatives"][i]["residual_nll"]["signed"], [0])
        self.assertEqual(set(result["derivatives"]["2"]), {"end_eos_nll"})

    def test_exceptions_restore_flags_hooks_and_baseline(self):
        flags = [p.requires_grad for p in self.model.parameters()]
        with self.assertRaisesRegex(RuntimeError, "synthetic failure"):
            with self.module.LoRAGates(self.model, self.factors, scale=2) as scope:
                with torch.no_grad():
                    scope.gates.fill_(0.4)
                raise RuntimeError("synthetic failure")
        self.assertEqual([p.requires_grad for p in self.model.parameters()], flags)
        self.assertFalse(self.model.talker.model.proj._forward_hooks)
        self.assertTrue(torch.equal(self.forward(), self.logits[2]))
        with self.assertRaises(ValueError):
            with self.module.LoRAGates(
                self.model, {"bad.weight": self.factors[self.key]}, scale=2
            ):
                pass
        self.assertEqual([p.requires_grad for p in self.model.parameters()], flags)

    def test_ig_exposes_saturation_and_restores_gates_after_error(self):
        gates = torch.tensor([4.0], requires_grad=True)
        start, end = torch.tensor([-4.0]), torch.tensor([4.0])
        result = self.module.integrated_gate_attribution(
            lambda: gates.tanh().sum(), gates, start, end, steps=64
        )
        self.assertLess(abs(result["completeness_residual"]), 1e-4)
        self.assertGreater(float(result["attribution"][0]), 1.99)
        self.assertTrue(torch.equal(gates, end))

        def fail():
            raise RuntimeError("IG failure")
        with self.assertRaises(RuntimeError):
            self.module.integrated_gate_attribution(fail, gates, start, end)
        self.assertTrue(torch.equal(gates, end))

    def test_invalid_budget_ids_and_inference_mode_rejected(self):
        for ids in ([], [6], [-1], [1, 1], [100]):
            with self.assertRaises(ValueError):
                self.module.eos_log_odds(torch.ones(7), 6, ids)
        with torch.inference_mode(), self.assertRaises(RuntimeError):
            self.forward()
        with self.assertRaises(ValueError):
            self.module.LoRAGates(self.model, self.factors, scale=2, max_targets=0)
        with self.assertRaises(ValueError):
            self.module.forward_tape(self.model.talker, self.tape, 8)

    def test_tape_budget_failure_removes_capture_hook(self):
        tape = self.module.DecoderInputTape(self.model.talker, max_bytes=1)
        with self.assertRaisesRegex(RuntimeError, "byte budget"):
            with tape:
                self.model.talker.model(**self.tape.steps[0])
        self.assertFalse(self.model.talker.model._forward_pre_hooks)

    def test_selected_neuron_derivatives_do_not_sever_upstream_gate(self):
        projection = torch.nn.Linear(4, 3, bias=False)
        projection.weight.requires_grad_(False)
        talker = SimpleNamespace(model=SimpleNamespace(layers=[SimpleNamespace(
            mlp=SimpleNamespace(down_proj=projection)
        )]))
        gate = torch.tensor(0.7, requires_grad=True)
        value = torch.arange(4).reshape(1, 1, 4).float() * gate
        expected = projection(value).sum()
        with self.module.MLPActivationGradients(talker, [0]) as collector:
            metric = projection(value).sum()
            self.assertTrue(torch.equal(metric, expected))
            upstream, neurons = torch.autograd.grad(
                metric, (gate, collector.records[0][1])
            )
            self.assertGreater(float(upstream.abs()), 0)
            self.assertEqual(neurons.shape[-1], 4)
        self.assertFalse(projection._forward_pre_hooks)

    def test_dynamic_delta_is_not_assumed_materialized_bf16_equivalent(self):
        self.model.to(torch.bfloat16)
        source = torch.arange(8).reshape(1, 2, 4).to(torch.bfloat16) / 7
        projection = self.model.talker.model.proj
        baseline = projection(source)
        with self.module.LoRAGates(self.model, self.factors, scale=2) as scope:
            self.assertTrue(torch.equal(projection(source), baseline))
            with torch.no_grad():
                scope.gates.fill_(0.35)
                dynamic = projection(source).clone()
        b, a = self.factors[self.key]
        weight = (projection.weight.float() + ((b @ a) * 2) * 0.35).to(
            torch.bfloat16
        )
        materialized = torch.nn.functional.linear(source, weight)
        self.assertFalse(torch.equal(dynamic, materialized))

    def test_audio_kl_excludes_eos_and_service_tokens_and_detaches_donor(self):
        donor = torch.tensor([1., 2., 3., 40., -7.], requires_grad=True)
        edited = torch.tensor([3., 2., 1., -50., 9.], requires_grad=True)
        value = self.module.audio_kl(donor, edited, 3, range(3))
        log_p = donor[:3].detach().log_softmax(0)
        expected = (log_p.exp() * (log_p - edited[:3].log_softmax(0))).sum()
        self.assertTrue(torch.equal(value, expected))
        actual_gradient, = torch.autograd.grad(value, edited)
        self.assertGreater(float(actual_gradient[:3].abs().sum()), 0)
        self.assertTrue(torch.equal(actual_gradient[3:], torch.zeros(2)))
        self.assertIsNone(donor.grad)
        moved = edited.detach().clone()
        moved[3:] = torch.tensor([100., -200.])
        self.assertTrue(torch.equal(
            value, self.module.audio_kl(donor, moved, 3, range(3))
        ))
        self.assertAlmostEqual(float(self.module.audio_kl(
            donor, donor, 3, range(3)
        ).detach()), 0.)

    def test_audio_kl_gradient_matches_fd_and_rejects_mismatched_vocab(self):
        donor = torch.tensor([1., 2., 3., 4.])
        edited = torch.tensor([2., 1., 3., 4.], requires_grad=True)
        loss = self.module.audio_kl(donor, edited, 3, range(3))
        gradient, = torch.autograd.grad(loss, edited)
        plus, minus = edited.detach().clone(), edited.detach().clone()
        plus[0] += .001
        minus[0] -= .001
        fd = (self.module.audio_kl(donor, plus, 3, range(3))
              - self.module.audio_kl(donor, minus, 3, range(3))) / .002
        self.assertAlmostEqual(float(gradient[0]), float(fd), delta=1e-4)
        for source, target, ids in (
            (donor, edited, []), (donor, edited, [3]),
            (donor, edited, [0, 0]), (donor, torch.ones(5), [0, 1]),
            (donor * float('nan'), edited, [0, 1]),
        ):
            with self.subTest(ids=ids), self.assertRaises(ValueError):
                self.module.audio_kl(source, target, 3, ids)
