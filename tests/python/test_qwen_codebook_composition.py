"""CPU composition checks: preserve real history, margin and selection contracts."""

import importlib.util
import json
import sys
import tempfile
import unittest
from contextlib import ExitStack
from pathlib import Path
from types import SimpleNamespace
from typing import Any
from unittest.mock import Mock, patch

try:
    import torch  # type: ignore[import-not-found]
except ImportError:
    torch = None

SCRIPTS = Path(__file__).resolve().parents[2] / "scripts"


@unittest.skipIf(torch is None, "optional research Torch unavailable")
class FollowupTests(unittest.TestCase):
    def setUp(self):
        assert torch is not None
        self.stack = self.enterContext(ExitStack())
        self.stack.enter_context(patch.dict(sys.modules))
        for name in (
            "qwen_codebook_campaign",
            "qwen_codebook_candidate",
            "research_qwen_gradients",
            "research_qwen_replay",
            "qwen_predictor_probe",
            "qwen_targeted_interventions",
            "research_qwen_interventions",
            "lora_beta_pilot",
            "source_lab_identity",
        ):
            spec = importlib.util.spec_from_file_location(
                name, SCRIPTS / (name + ".py")
            )
            assert spec is not None and spec.loader is not None
            module = importlib.util.module_from_spec(spec)
            sys.modules[name] = module
            spec.loader.exec_module(module)
        self.camp = sys.modules["qwen_codebook_campaign"]
        self.follow = sys.modules["qwen_codebook_candidate"]
        self.temp = Path(self.stack.enter_context(tempfile.TemporaryDirectory()))
        self.model = torch.nn.Module()
        self.model.talker = torch.nn.Module()
        self.layer = torch.nn.Linear(16, 16, bias=False)
        self.model.talker.model = self.layer
        self.target = "talker.model.weight"
        self.basis = (torch.eye(16), torch.arange(16, 0, -1).float(), torch.eye(16))
        self.history = sys.modules["research_qwen_replay"].MatchedHistory
        self.histories = {
            name: self.history(torch.full((n, 16), i))
            for i, (name, n) in enumerate(
                zip(
                    (*self.follow.SHORT, *self.follow.MARKS),
                    (11, 12, 19, 20),
                    strict=True,
                )
            )
        }

    def spectral(self, *, change_one_residual=False):
        assert torch is not None
        short, marks = self.follow.SHORT, self.follow.MARKS
        teachers = {
            name: ({"name": name}, None, self.histories[name]) for name in marks
        }
        self.stack.enter_context(
            patch.object(self.camp, "_teachers", return_value=teachers)
        )
        zeros = torch.zeros
        self.stack.enter_context(
            patch.object(
                self.camp,
                "_hidden",
                side_effect=lambda d, t, n: zeros(n + 1, 1, 16),
            )
        )
        self.stack.enter_context(
            patch.object(
                self.camp, "_replay_hidden", return_value=(None, torch.zeros(1, 1, 16))
            )
        )
        predictor = sys.modules["qwen_predictor_probe"]
        self.stack.enter_context(
            patch.object(
                predictor, "predictor_logits", return_value=torch.zeros(1, 15, 8)
            )
        )

        # Substitute model scores only. The spectral loop, 16-way hook lifetime,
        # history binding, mark comparison and the selector run unmodified.
        self.stack.enter_context(
            patch.object(
                sys.modules["research_qwen_gradients"],
                "forward_tape_rows",
                side_effect=lambda talker, tape, rows: {i: (i, i) for i in rows},
            )
        )

        def gains(
            talker, tape, idx, hidden, raw, codes, gates, *_, shared_row, retain_shared
        ):
            self.assertEqual(shared_row, (idx, idx))
            signed = [raw] + [0.0] * 15
            return {
                k: {"value": 1.0, "signed": signed}
                for k in (
                    "end_eos_nll",
                    "continue_nll",
                    "talker_audio_nll",
                    "residual_nll",
                )
            }

        self.stack.enter_context(
            patch.object(self.camp, "_derivatives", side_effect=gains)
        )
        prior: dict[str, Any] = {}
        labels = [(name, name) for name in short] + [
            (f"{name}-text-{mark}", name) for name in marks for mark in marks
        ]
        for label, name in labels:
            history = self.histories[name]
            wrong = label not in short and label.split("-text-")[1] != name
            positions = (
                [0, 1, 2, history.frames]
                if name in short
                else self.camp.stress_indices(history.frames)
            )
            frame = {
                "talker_audio_nll": 1.0 + wrong,
                "continue_nll": 1.0,
                "residual_nll_by_book": [1.0 + wrong] * 15,
            }
            prior["beta035/" + label] = {
                "history": history.summary(),
                "trace": {"path": str(self.temp / label / "trace.json")},
                "derivatives": {str(p): {} for p in positions},
                "frames": [frame] * history.frames + [{"end_eos_nll": 0.1}],
            }
        cases = [{"name": name} for name in short]
        histories = {("base", c["name"]): self.histories[c["name"]] for c in cases}
        if change_one_residual:
            changed = histories["base", short[0]].values.clone()
            changed[-1, 15] += 1
            histories["base", short[0]] = self.history(changed)

        def trajectory(tts, prompt, case, generation, directory, *, observed, history):
            is_wrong = (
                case["name"] in marks and history is not self.histories[case["name"]]
            )
            return {"logits": [0.1 if is_wrong else -0.1] * (history.frames + 1)}

        runner = SimpleNamespace(
            trajectory=Mock(side_effect=trajectory), artifact=lambda p: {"path": str(p)}
        )
        ctx: dict[str, Any] = dict(
            tts=SimpleNamespace(model=self.model),
            root=self.temp,
            plan={},
            output=self.temp,
            cases=cases,
            histories=histories,
            prompt=None,
            generation={},
            runner=runner,
            early=Mock(),
            admit=lambda: None,
            save=lambda: None,
        )
        self.ctx, self.w1 = (
            ctx,
            {
                "scores": prior,
                "free": [
                    {
                        "state": "beta035",
                        "case": name,
                        "trace": prior["beta035/" + name]["trace"],
                    }
                    for name in short
                ],
            },
        )
        result: dict[str, Any] = {}
        if change_one_residual:
            with self.assertRaisesRegex(ValueError, "full 16-codebook history differs"):
                self.follow._spectral(
                    ctx, self.target, self.basis, {"scores": prior}, result
                )
            runner.trajectory.assert_not_called()
            return None
        self.follow._spectral(ctx, self.target, self.basis, {"scores": prior}, result)
        diagnostics = result["diagnostics"]
        self.assertEqual(len(diagnostics["scores"]), 6)
        self.assertEqual(
            {k: r["history"] for k, r in diagnostics["scores"].items()},
            {k: r["history"] for k, r in prior.items()},
        )
        self.assertFalse(self.layer._forward_hooks)
        self.assertTrue(self.layer.weight.requires_grad)
        diagnostics["hooks_and_flags_restored"] = True
        for name in marks:
            self.assertEqual(
                diagnostics["stress_margin_wrong_minus_correct"][name][
                    "talker_audio_nll"
                ],
                1.0,
            )
        return self.follow.select(diagnostics)

    def test_spectral_margins_and_selected_direction_reach_real_bf16_edits(self):
        import numpy as np  # type: ignore[import-not-found]  # research runtime only

        assert torch is not None
        screen = self.spectral()
        assert screen is not None
        movements = screen["selected"]["movements"]
        self.assertEqual(list(movements), [self.target + "#s00"])
        # Materialize the exact spectral selection, using a toy BF16 parameter
        # and a local stand-in for the hash-bound development teacher.
        layer = self.layer.to(torch.bfloat16)
        u, s, vh = self.basis
        base = torch.zeros_like(layer.weight.detach())
        anchor = self.follow.materialize(base, u * s, vh, 1, 0, self.basis, 0)
        with torch.no_grad():
            layer.weight.copy_(anchor)
        self.ctx.update(
            pilot=SimpleNamespace(
                _originals={self.target: base},
                _factors={self.target: (u * s, vh)},
                provenance={"scale": 1},
            ),
            deadline=float("inf"),
        )
        self.ctx["plan"].update(
            codebooks={},
            development_manifest=(
                "docs/cmp50hx-research/astra-lora-refinement-development-20261201.json"
            ),
        )
        directory = (
            self.temp
            / ".tmp/base-acceptance/astra-lora-refinement-cmp50hx-20261201"
            / "run-001/campaign/development-beta035-ru-plachu-final"
        )
        directory.mkdir(parents=True)
        trace = directory / "trace.json"
        codes = directory / "complete-codes.npy"
        case = {"name": "ru-plachu-final", "text": "Я плачу́ по счёту.", "seed": 65}
        trace.write_text(json.dumps({"case": case}), encoding="utf-8")
        np.save(codes, self.histories[self.follow.MARKS[0]].values.numpy())
        sha = sys.modules["lora_beta_pilot"].sha256_file
        frozen = {
            **self.follow.settings(),
            "validation_trace_sha256": sha(trace),
            "validation_codes_sha256": sha(codes),
        }
        self.stack.enter_context(
            patch.object(self.follow, "settings", return_value=frozen)
        )

        observed: dict[str, Any] = {}

        def trajectory(tts, prompt, case, generation, path, **kwargs):
            if "history" not in kwargs:
                observed[path.name] = layer.weight.detach().clone()
            return {
                "inputs": [case["name"]],
                "codes": [[0] * 16],
                "receipt": {"stop": "eos"},
            }

        self.ctx["runner"].trajectory = trajectory

        def score(talker, codes, *_args, **_kwargs):
            frame = {
                "talker_audio_nll": 1.0,
                "residual_nll_by_book": [1.0] * 15,
                "continue_nll": 0.1,
            }
            return {
                "frames": [frame] * len(codes) + [{"end_eos_nll": 0.1}],
                "parity": {},
            }, None

        self.stack.enter_context(patch.object(self.camp, "_score", side_effect=score))
        result: dict[str, Any] = {}
        self.follow._materialized(self.ctx, movements, self.basis, self.w1, result)
        self.assertTrue(torch.equal(anchor, layer.weight))
        self.assertEqual(list(result["states"]), frozen["materialized_states"])
        for state, record in result["states"].items():
            self.assertTrue(record["beta_restored"])
            self.assertEqual(len(record["validation"]), 8)
            self.assertFalse(record["all_three_positive_full_mark_margins"])
            self.assertEqual(record["listening"], "not_assessed")
            value = observed[f"free-{state}-ru-no"]
            self.assertEqual(
                record["weights"][self.target]["realized_change_norm"],
                float((value.float() - anchor.float()).norm()),
            )
            if state == "no-op":
                self.assertTrue(torch.equal(value, anchor))
            else:
                self.assertFalse(torch.equal(value, anchor))
        positive = observed["free-selected-ru-no"]
        negative = observed["free-reverse-ru-no"]
        self.assertGreater(float(positive[0, 0]), float(anchor[0, 0]))
        self.assertLess(float(negative[0, 0]), float(anchor[0, 0]))

    def test_same_c0_and_length_but_changed_last_residual_rejected_before_replay(self):
        self.spectral(change_one_residual=True)
