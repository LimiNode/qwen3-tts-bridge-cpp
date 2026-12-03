"""Model-free signed selection and optional CPU factor/materialization checks."""

import hashlib
import importlib.util
import json
import subprocess
import sys
import tempfile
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
path = Path(__file__).resolve().parents[2] / "scripts/qwen_codebook_candidate.py"
spec = importlib.util.spec_from_file_location("qwen_codebook_candidate", path)
assert spec and spec.loader
m = importlib.util.module_from_spec(spec)
spec.loader.exec_module(m)


def fixture() -> dict:
    names = ["left", "right"]
    scores = {}
    for name, end in zip(m.SHORT, (11, 12), strict=True):
        steps = {
            str(i): {
                k: {"signed": [-1.0, -0.5]}
                for k in ("talker_audio_nll", "residual_nll", "continue_nll")
            }
            for i in range(3)
        }
        steps[str(end)] = {"end_eos_nll": {"signed": [-0.3, -0.1]}}
        scores["beta035/" + name] = {"derivatives": steps}
    margins = {
        name: {
            key + "_signed_margin": [0.4, -0.4]
            for key in ("talker_audio_nll", "residual_nll")
        }
        for name in m.MARKS
    }
    return {
        "status": "pass",
        "hooks_and_flags_restored": True,
        "signed_gate_order": names,
        "scores": scores,
        "stress_margin_wrong_minus_correct": margins,
    }


class SelectionTests(unittest.TestCase):
    def test_hash_bound_plan_and_no_promotion_from_unqualified_evidence(self):
        baseline = (
            path.parents[1]
            / "docs/cmp50hx-research"
            / "astra-codebook-window1-plan-20261203.json"
        )
        previous = fixture()
        names = sorted(
            f"talker.model.layers.{layer}.{proj}.weight"
            for layer in range(28)
            for proj in ("self_attn.o_proj",)
        )
        previous["signed_gate_order"] = names
        for score in previous["scores"].values():
            for step in score["derivatives"].values():
                for metric in step.values():
                    metric["signed"] = [metric["signed"][0]] + [metric["signed"][1]] * (
                        len(names) - 1
                    )
        for margins in previous["stress_margin_wrong_minus_correct"].values():
            for key, values in margins.items():
                margins[key] = [values[0]] + [values[1]] * (len(names) - 1)
        source = {
            "status": "completed_hybrid_lora_campaign_not_speech_acceptance",
            "plan": {
                "path": str(baseline),
                "sha256": hashlib.sha256(baseline.read_bytes()).hexdigest(),
            },
            "base_restored": True,
            "baseline_after_restore_exact": True,
            "codebooks": previous,
        }
        with tempfile.TemporaryDirectory() as work:
            root = Path(work)
            bound = root / ".tmp/base-acceptance/w1/campaign/results.json"
            bound.parent.mkdir(parents=True)

            def invoke():
                bound.write_text(json.dumps(source), encoding="utf-8")
                return subprocess.run(
                    [
                        sys.executable,
                        str(path),
                        "--workspace",
                        work,
                        "--window1",
                        str(bound),
                    ],
                    capture_output=True,
                    check=False,
                )

            process = invoke()
            self.assertEqual(process.returncode, 0, process.stderr)
            plan = json.loads(process.stdout)
            self.assertEqual(plan["codebook_followup"]["mode"], "materialize")
            self.assertEqual(
                plan["codebook_followup"]["window1"]["sha256"],
                hashlib.sha256(bound.read_bytes()).hexdigest(),
            )
            for margins in previous["stress_margin_wrong_minus_correct"].values():
                for values in margins.values():
                    # Stress exactly opposes short-speech improvement on both
                    # teachers; each minimum grid move exceeds allowed slack.
                    values[:] = [-2.0] * len(names)
            for score in previous["scores"].values():
                for step in score["derivatives"].values():
                    for metric in step.values():
                        metric["signed"] = [-1.0] * len(names)
            process = invoke()
            self.assertEqual(process.returncode, 0, process.stderr)
            self.assertEqual(
                json.loads(process.stdout)["codebook_followup"]["mode"], "spectral"
            )
            source["base_restored"] = False
            self.assertNotEqual(invoke().returncode, 0)

    def test_signed_noncompensating_choice_and_numerical_rejection(self):
        sample = fixture()
        result = m.select(sample)
        self.assertEqual(
            (result["selected"]["name"], result["selected"]["sign"]), ("left", 1)
        )
        sample["scores"]["beta035/ru-no"]["derivatives"]["11"]["end_eos_nll"]["signed"][
            0
        ] = 2.0
        revised = m.select(sample)
        self.assertIsNone(revised["strict_single_pareto"])
        if revised["selected"] is not None:
            self.assertGreaterEqual(
                revised["selected"]["predicted_gains"]["ru-no/end_eos_nll"], -0.01
            )
        sample["scores"]["beta035/ru-no"]["derivatives"]["0"]["residual_nll"]["signed"][
            0
        ] = float("nan")
        with self.assertRaises(ValueError):
            m.select(sample)

    def test_conflict_fallback_or_stop_if_no_signal(self):
        sample = fixture()
        for case in m.MARKS:
            for values in sample["stress_margin_wrong_minus_correct"][case].values():
                values[:] = [-2.0, -1.0]
        report = m.select(sample)
        self.assertIsNone(report["selected"])
        self.assertIn(report["fallback_projection"], ("left", "right"))
        for case in m.MARKS:
            for values in sample["stress_margin_wrong_minus_correct"][case].values():
                values[:] = [0.0, 0.0]
        report = m.select(sample)
        self.assertIsNone(report["selected"])
        self.assertIsNone(report["fallback_projection"])

    def test_combine_conflicted_columns_without_sacrificing_short_ending(self):
        axes = {
            "stress/a": [1.0, -0.1],
            "stress/b": [-0.2, 1.0],
            "short/end_eos_nll": [0.5, -0.4],
        }
        result = m.optimize(["left", "right"], axes)
        chosen = result["selected"]
        self.assertEqual(set(chosen["movements"]), {"left", "right"})
        self.assertGreater(
            min(chosen["predicted_gains"][k] for k in ("stress/a", "stress/b")), 0
        )
        self.assertGreaterEqual(chosen["predicted_gains"]["short/end_eos_nll"], -0.01)
        self.assertLessEqual(sum(map(abs, chosen["movements"].values())), 0.25)


@unittest.skipIf(torch is None, "optional research Torch unavailable")
class SpectralTests(unittest.TestCase):
    def setUp(self):
        gen = torch.Generator(device="cpu").manual_seed(751)
        self.b = torch.randn(19, 4, generator=gen)
        self.a = torch.randn(4, 17, generator=gen)
        self.base = torch.randn(19, 17, generator=gen).bfloat16()
        self.scale = 1.7
        self.basis = m.spectral_basis(self.b, self.a, self.scale)

    def test_small_core_reconstructs_full_delta_and_rounded_edit(self):
        u, s, vh = self.basis
        full = (self.b @ self.a) * self.scale
        torch.testing.assert_close((u * s) @ vh, full, rtol=2e-5, atol=1e-5)
        params = (self.base, self.b, self.a, self.scale)
        self.assertTrue(
            torch.equal(
                m.materialize(*params, 0, self.basis, 1),
                (self.base.float() + 0.35 * full).bfloat16(),
            )
        )
        expected = (
            self.base.float() + 0.35 * full + 0.15 * s[1] * torch.outer(u[:, 1], vh[1])
        )
        self.assertTrue(
            torch.equal(
                m.materialize(*params, 0.15, self.basis, 1), expected.bfloat16()
            )
        )
        self.assertTrue(
            torch.equal(
                m.materialize(*params, -0.15, None, None),
                (self.base.float() + 0.20 * full).bfloat16(),
            )
        )
        with self.assertRaises(ValueError):
            m.spectral_basis(torch.eye(4), torch.eye(4), 1.0)

    def test_multi_tensor_and_multi_direction_controls_are_actual_rounded_edits(self):
        source = importlib.util.spec_from_file_location(
            "source_lab_identity", path.with_name("source_lab_identity.py")
        )
        assert source and source.loader
        identities = importlib.util.module_from_spec(source)
        source.loader.exec_module(identities)
        names = ["left.weight", "right.weight"]
        pilot = SimpleNamespace(
            _originals=dict.fromkeys(names, self.base),
            provenance={"scale": self.scale},
            _factors=dict.fromkeys(names, (self.b, self.a)),
        )
        anchor = m.materialize(self.base, self.b, self.a, self.scale, 0, None, None)
        manifest = dict.fromkeys(names, identities.resident_tensor_identity(anchor))
        with patch.dict(sys.modules, {"source_lab_identity": identities}):
            for moves, basis in (
                (dict(zip(names, (0.10, -0.15), strict=True)), None),
                ({"left.weight#s00": 0.1, "left.weight#s01": -0.05}, self.basis),
            ):
                expected_keys = {k.split("#")[0] for k in moves}
                noop, _ = m._weight_values(pilot, moves, basis, "no-op", manifest)
                chosen, info = m._weight_values(
                    pilot, moves, basis, "selected", manifest
                )
                reverse, _ = m._weight_values(pilot, moves, basis, "reverse", manifest)
                random, controls = m._weight_values(
                    pilot, moves, basis, "matched-random", manifest
                )
                self.assertEqual(set(noop), expected_keys)
                for k, w in chosen.items():
                    self.assertTrue(torch.equal(noop[k], anchor))
                    self.assertFalse(torch.equal(w, reverse[k]))
                    self.assertFalse(torch.equal(w, random[k]))
                    self.assertLessEqual(controls[k]["relative_norm_error"], 0.03)
                    self.assertEqual(
                        controls[k]["algebraic_design_rank_bound"], 2 if basis else 4
                    )
                    self.assertGreater(info[k]["cosine_realized_vs_requested"], 0)
                    if basis is None:
                        expected = m.materialize(
                            self.base, self.b, self.a, self.scale, moves[k], None, None
                        )
                    else:
                        u, s, vh = basis
                        expected = (
                            self.base.float()
                            + 0.35 * ((self.b @ self.a) * self.scale)
                            + (
                                0.1 * s[0] * torch.outer(u[:, 0], vh[0])
                                - 0.05 * s[1] * torch.outer(u[:, 1], vh[1])
                            )
                        ).bfloat16()
                    self.assertTrue(torch.equal(w, expected))

    def test_live_singular_gates_have_correct_gradient_and_restore_on_exception(self):
        model = torch.nn.Sequential(torch.nn.Linear(17, 19, bias=False))
        x = torch.linspace(-1, 1, 17).reshape(1, -1)
        initial = model(x).detach()
        u, s, vh = self.basis
        with self.assertRaisesRegex(RuntimeError, "test-interruption"):
            with m.directional_gates(model, "0.weight", self.basis) as g:
                self.assertTrue(torch.equal(initial, model(x)))
                (grad,) = torch.autograd.grad(model(x).sum(), g.gates)
                expected = s * u.sum(0) * (x @ vh.T)[0]
                torch.testing.assert_close(grad, expected, rtol=2e-5, atol=1e-5)
                with torch.no_grad():
                    g.gates[1] = 0.15
                torch.testing.assert_close(
                    model(x),
                    initial + 0.15 * s[1] * (x @ vh[1]) * u[:, 1],
                    rtol=1e-5,
                    atol=1e-6,
                )
                raise RuntimeError("test-interruption")
        self.assertTrue(model[0].weight.requires_grad)
        self.assertFalse(model[0]._forward_hooks)
        self.assertTrue(torch.equal(initial, model(x)))
