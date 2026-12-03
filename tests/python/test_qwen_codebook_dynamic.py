"""Verify conditional admission, exact replay binding and signed hook lifetime."""

import hashlib
import importlib.util
import json
import sys
import tempfile
import unittest
from contextlib import nullcontext
from pathlib import Path
from types import ModuleType, SimpleNamespace
from unittest.mock import Mock, patch

try:
    import torch  # type: ignore[import-not-found]
except ImportError:
    torch = None


class DynamicTests(unittest.TestCase):
    def setUp(self):
        self.enterContext(patch.dict(sys.modules))
        scripts = Path(__file__).resolve().parents[2] / "scripts"
        for name in (
            "research_qwen_gradients",
            "qwen_gradient_qualification",
            "qwen_codebook_candidate",
            "qwen_codebook_campaign",
            "qwen_codebook_dynamic",
        ):
            spec = importlib.util.spec_from_file_location(
                name, scripts / (name + ".py")
            )
            assert spec and spec.loader
            module = importlib.util.module_from_spec(spec)
            sys.modules[name] = module
            spec.loader.exec_module(module)
        self.dyn = sys.modules["qwen_codebook_dynamic"]
        self.w2 = sys.modules["qwen_codebook_candidate"]
        self.w1 = sys.modules["qwen_codebook_campaign"]
        # Match the runner's resolved workspace even if TEMP uses a short alias.
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()

    def test_only_substantial_opposing_mark_prediction_is_admitted(self):
        x, y = ("stress/" + m for m in self.w2.MARKS)
        pred = {x: 0.02, y: 0.001, "short/end": 0.02}
        self.assertEqual(
            self.dyn.disagreement(pred, {x: 0.02, y: -0.0009, "short/end": -0.01}), []
        )
        self.assertEqual(
            self.dyn.disagreement(pred, {x: -0.002, y: 0.002, "short/end": -0.01}), [x]
        )
        with self.assertRaises(ValueError):
            self.dyn.disagreement(pred, {**pred, x: float("nan")})

    def test_archived_payload_identity_checked_before_zero_or_signed_comparison(self):
        fake = ModuleType("lora_beta_pilot")
        self.enterContext(
            patch.object(
                fake,
                "sha256_file",
                lambda p: hashlib.sha256(p.read_bytes()).hexdigest(),
                create=True,
            )
        )
        sys.modules["lora_beta_pilot"] = fake
        directory = self.root / ".tmp/base-acceptance/check"
        directory.mkdir(parents=True)

        def artifact(p):
            return {
                "path": str(p),
                "bytes": p.stat().st_size,
                "sha256": hashlib.sha256(p.read_bytes()).hexdigest(),
            }

        h = {"frames": 1}
        case = {"name": "same"}
        inputs = [
            {
                "cache_length_before": i,
                "inputs_embeds": {"sha256": "input"},
                "cache_position": {"sha256": "position"},
            }
            for i in range(2)
        ]
        for name in ("scores.npz", "pcm.npy", "complete-codes.npy"):
            (directory / name).write_bytes(b"fixture")
        trace = directory / "trace.json"
        trace.write_text(
            json.dumps(
                {
                    "case": case,
                    "replay": {"history": h, "all_codebooks_exact": True},
                    "inputs": inputs,
                    "artifacts": [artifact(p) for p in directory.iterdir()],
                }
            ),
            "utf-8",
        )
        binding = artifact(trace)
        self.assertEqual(
            self.dyn._trace(self.root, binding, case, h), (directory, inputs)
        )
        (directory / "complete-codes.npy").write_bytes(b"changed")
        with self.assertRaisesRegex(ValueError, "payload changed"):
            self.dyn._trace(self.root, binding, case, h)

    def test_hash_bound_scalar_source_rejects_reselected_vector_or_missing_control(
        self,
    ):
        axes = {"stress/" + m: 0.01 for m in self.w2.MARKS}
        prior = {
            "window1": {"sha256": "w1"},
            "window2": None,
            "settings": self.w2.settings(),
            "mode": "materialize",
        }
        protocol = {"campaign": "all-codebooks-followup-v1", "codebook_followup": prior}
        p = self.root / "w2-plan.json"
        p.write_text(json.dumps(protocol), "utf-8")
        key = "test.weight"
        states = {
            k: {"beta_restored": True, "axes": {"sampled": dict(axes)}}
            for k in self.w2.settings()["materialized_states"]
        }
        first = next(iter(axes))
        states["selected"]["axes"]["sampled"][first] = -0.01
        w2 = {
            "status": "pass",
            "mode": "materialize",
            "window1": prior["window1"],
            "movements": {key: 0.1},
            "hooks_and_flags_restored": True,
            "states": states,
            "actual_central_half_difference_along_selected_vector": {
                k: (states["selected"]["axes"]["sampled"][k] - v) / 2
                for k, v in axes.items()
            },
        }
        outer = {"plan": {"path": str(p), "sha256": "frozen"}, "codebook_followup": w2}
        fake = ModuleType("lora_beta_pilot")
        self.enterContext(
            patch.object(fake, "sha256_file", lambda _: "frozen", create=True)
        )
        sys.modules["lora_beta_pilot"] = fake
        self.enterContext(patch.object(self.w2, "_bound", return_value=(None, outer)))
        pick = {"movements": {key: 0.1}, "predicted_gains": axes}
        self.enterContext(
            patch.object(
                self.w2, "_resolve", return_value=(None, None, pick, None, None, {})
            )
        )
        self.assertEqual(self.dyn._sources(self.root, {})[1], pick)
        w2["movements"] = {key: 0.05}
        with self.assertRaisesRegex(ValueError, "movements"):
            self.dyn._sources(self.root, {})
        w2["movements"] = {key: 0.1}
        del states["matched-random"]
        with self.assertRaisesRegex(ValueError, "completed restored scalar W2"):
            self.dyn._sources(self.root, {})

    @unittest.skipIf(torch is None, "optional research Torch unavailable")
    def test_signed_gates_are_matched_and_exception_restores(self):
        assert torch is not None
        model = torch.nn.Module()
        model.talker = torch.nn.Linear(1, 1, bias=False)
        with torch.no_grad():
            model.talker.weight.zero_()
        model_t = model.talker
        key = "talker.weight"
        pilot = SimpleNamespace(
            selective=lambda **_: nullcontext(),
            provenance={"scale": 1.0},
            _factors={key: (torch.ones(1, 1), torch.ones(1, 1))},
            restore_and_verify=Mock(),
        )
        obj = torch
        summary = {"frames": 3}
        hist = SimpleNamespace(
            values=obj.zeros(3, 16), frames=3, summary=lambda: summary
        )
        names = (*self.w2.SHORT, *self.w2.MARKS)
        cases = {k: {"name": k} for k in names}
        labels = [
            *self.w2.SHORT,
            *(n + "-text-" + m for n in self.w2.MARKS for m in self.w2.MARKS),
        ]
        self.enterContext(
            patch.object(
                self.w1,
                "_teachers",
                return_value={m: (cases[m], None, hist) for m in self.w2.MARKS},
            )
        )

        def score(talker, *_args, **_kwargs):
            value = float(talker(obj.ones(1))[0].detach())
            row = {
                "talker_audio_nll": value,
                "continue_nll": 0.0,
                "residual_nll_by_book": [value] * 15,
            }
            return {"frames": [row] * 3 + [{"end_eos_nll": 0.0}]}, None

        self.enterContext(patch.object(self.w1, "_score", side_effect=score))
        self.enterContext(patch.object(self.w1, "_hidden", return_value=None))
        self.enterContext(
            patch.object(self.dyn, "_trace", return_value=(self.root, ["full inputs"]))
        )
        metrics = self.w2._means(score(model_t)[0]["frames"], [0, 1, 2])
        cells = {
            k: {
                "sampled": metrics,
                "full": metrics,
                "sampled_decisions": [0, 1, 2],
                "forced_history": summary,
                "trace": {},
            }
            for k in labels
        }
        axes = self.w2._realized_axes(cells, "sampled")
        real = {
            s: {"validation": cells, "axes": {"sampled": axes, "full": axes}}
            for s in ("selected", "reverse", "no-op")
        }
        mark = "stress/" + self.w2.MARKS[0]
        pred = {**axes, mark: 0.1}
        first = {
            "scores": {
                "beta035/" + label: {"trace": {}, "history": summary}
                for label in labels
            }
        }
        original = {"codebooks": {}}
        self.enterContext(
            patch.object(
                self.dyn,
                "_sources",
                return_value=(
                    original,
                    {"movements": {key: 0.1}, "predicted_gains": pred},
                    first,
                    {
                        "states": real,
                        "actual_central_half_difference_along_selected_vector": {
                            **pred,
                            mark: -0.1,
                        },
                    },
                ),
            )
        )
        runner = Mock()
        runner.trajectory.return_value = {"inputs": ["full inputs"]}
        ctx = dict(
            root=self.root,
            plan={**original, "dynamic_comparison": {"window2": {}}},
            pilot=pilot,
            tts=SimpleNamespace(model=model),
            cases=[cases[n] for n in self.w2.SHORT],
            histories={("base", n): hist for n in self.w2.SHORT},
            output=self.root / "pass",
            legacy=Mock(),
            configs={"base": {}, "beta035": {}},
            identities={},
            runner=runner,
            early=Mock(),
            deadline=float("inf"),
            generation={},
            prompt=None,
        )
        done = self.dyn.run_campaign(**ctx)
        self.assertEqual(done["status"], "pass")
        self.assertEqual(runner.trajectory.call_count, 18)
        self.assertAlmostEqual(
            done["states"]["selected"]["cells"]["ru-no"]["full"]["talker_audio_nll"],
            0.1,
        )
        self.assertAlmostEqual(
            done["states"]["reverse"]["cells"]["ru-no"]["full"]["talker_audio_nll"],
            -0.1,
        )
        self.assertTrue(done["restored"])
        runner.trajectory.return_value = {"inputs": ["changed cache"]}
        with self.assertRaisesRegex(ValueError, "cache differs"):
            self.dyn.run_campaign(**{**ctx, "output": self.root / "fail"})
        self.assertEqual(pilot.restore_and_verify.call_count, 2)
        self.assertTrue(model_t.weight.requires_grad)
        self.assertFalse(model_t._forward_hooks)
