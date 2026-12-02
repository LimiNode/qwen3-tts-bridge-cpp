"""CPU contracts for bounded materialized projection edits and controls."""

import copy
import json
import sys
import time
import unittest
from contextlib import contextmanager
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from test_qwen_lora_refinement import ROOT, load, torch


class TargetPlanTests(unittest.TestCase):
    def setUp(self):
        self.module = load("qwen_targeted_interventions.py")
        self.legacy = load("run-qwen-lora-hybrids.py")
        directory = ROOT / "docs/cmp50hx-research"
        self.plan = json.loads(
            (directory / ("astra-targeted-interventions-plan-20261202.json")).read_text(
                encoding="utf-8"
            )
        )
        self.original = json.loads(
            (directory / ("astra-causal-stage1-plan-20261130.json")).read_text(
                encoding="utf-8"
            )
        )

    def validate(self, plan):
        with patch.dict(sys.modules, {"lora_beta_pilot": load("lora_beta_pilot.py")}):
            return self.module.validate_plan(plan, self.original, self.legacy)

    def test_exact_frozen_schedule_and_independent_random_draw(self):
        self.assertEqual(len(self.validate(self.plan)), 2)
        self.assertEqual(self.module.trajectory_schedule([], []), [])
        random_state = __import__("random").getstate()
        self.assertEqual(
            self.module.random_pair(73021), self.plan["targeted"]["random_targets"]
        )
        self.assertEqual(__import__("random").getstate(), random_state)

    def test_changed_workload_and_controls_fail_closed(self):
        for field, value in (
            ("targets", []),
            ("states", ["ru-unchanged"]),
            ("random_targets", [self.module.ATTENTION]),
            ("norm_relative_tolerance", 0.1),
            ("expected_free", 23),
            ("contexts", []),
            ("free_cases", []),
            ("max_backup_bytes", 1),
        ):
            plan = copy.deepcopy(self.plan)
            plan["targeted"][field] = value
            with self.subTest(field=field), self.assertRaises(ValueError):
                self.validate(plan)

    def test_parent_completion_does_not_promote_partial_interventions(self):
        result = {
            "targeted_interventions": {"status": "partial_soft_deadline"},
            "expected_counts": {"free": 0, "development": 0},
            "free": [],
            "development": [],
            "base_restored": True,
            "baseline_after_restore_exact": True,
        }
        self.assertEqual(
            self.legacy.completion_status(result), "incomplete_targeted_interventions"
        )


@unittest.skipIf(torch is None, "optional research torch unavailable")
class MaterializedTargetTests(unittest.TestCase):
    def setUp(self):
        self.module = load("qwen_targeted_interventions.py")
        self.identity = load("source_lab_identity.py")
        self.interventions = load("research_qwen_interventions.py")

    def test_norm_matches_actual_bf16_change_and_preserves_rng(self):
        anchor = torch.ones((64, 64), dtype=torch.bfloat16)
        delta = torch.full((64, 64), 0.03)
        rng = torch.random.get_rng_state().clone()
        value, stats = self.module.norm_matched_replacement(anchor, delta, seed=22)
        self.assertEqual(value.dtype, anchor.dtype)
        self.assertTrue(torch.equal(torch.random.get_rng_state(), rng))
        self.assertLessEqual(stats["relative_error"], 0.03)
        self.assertAlmostEqual(
            float((value.float() - anchor.float()).norm()),
            stats["realized_change_norm"],
        )
        other, _ = self.module.norm_matched_replacement(anchor, delta, seed=22)
        self.assertTrue(torch.equal(value, other))
        with self.assertRaises(ValueError):
            self.module.norm_matched_replacement(
                anchor, torch.zeros_like(delta), seed=1
            )

    def test_exact_selected_edit_restore_exception_and_non_target_detection(self):
        model = torch.nn.Sequential(torch.nn.Linear(4, 4), torch.nn.Linear(4, 2))
        expected = {
            key: self.identity.resident_tensor_identity(value)
            for key, value in model.state_dict().items()
        }
        original = model[0].weight.detach().clone()
        edit = {"0.weight": torch.zeros_like(original)}
        identity_modules = {"source_lab_identity": self.identity}
        scope = self.interventions.ReversibleWeightEdit(model, edit, mode="replace")
        with patch.dict(sys.modules, identity_modules):
            with self.assertRaisesRegex(RuntimeError, "injected"):
                with scope:
                    result = self.module.verify_scoped_weights(model, expected, edit)
                    self.assertEqual(result["selected_exact"], 1)
                    raise RuntimeError("injected")
            self.assertTrue(scope.restored)
            self.assertTrue(torch.equal(model[0].weight, original))
            self.module.verify_scoped_weights(model, expected, {})
            with torch.no_grad():
                model[1].weight.add_(1)
            with self.assertRaisesRegex(ValueError, "out-of-scope"):
                self.module.verify_scoped_weights(model, expected, {})

    def test_noop_weight_scope_preserves_baseline(self):
        model = torch.nn.Linear(4, 4)
        x = torch.ones((1, 4))
        original = model(x).detach().clone()
        with self.interventions.ReversibleWeightEdit(
            model, {"weight": model.weight.detach().clone()}, mode="replace"
        ):
            self.assertTrue(torch.equal(model(x), original))
        self.assertTrue(torch.equal(model(x), original))

    def test_replacements_are_absolute_base_or_realized_random_controls(self):
        names = [
            self.module.ATTENTION,
            self.module.MLP,
            *self.module.random_pair(73021),
        ]
        tensors = {
            name: torch.ones((6 if ".mlp." in name else 4, 4), dtype=torch.bfloat16)
            for name in names
        }
        originals = {name: value - 0.125 for name, value in tensors.items()}
        pilot = SimpleNamespace(_state=tensors, _originals=originals)
        plan = {
            "random_targets": self.module.random_pair(73021),
            "norm_seed": 73022,
            "norm_relative_tolerance": 0.03,
        }
        with patch.dict(sys.modules, {"source_lab_identity": self.identity}):
            for state in self.module.STATES:
                values, stats = self.module.replacements(pilot, state, plan)
                if state == "ru-unchanged":
                    self.assertTrue(
                        torch.equal(
                            values[self.module.ATTENTION],
                            tensors[self.module.ATTENTION],
                        )
                    )
                elif state != "norm-matched-pair":
                    self.assertTrue(
                        all(
                            torch.equal(value, originals[name])
                            for name, value in values.items()
                        )
                    )
                else:
                    self.assertTrue(
                        all(s["norm_control"]["relative_error"] <= 0.03 for s in stats)
                    )

    def test_pair_metrics_require_exact_inputs_and_exclude_service_tokens(self):
        grad = load("research_qwen_gradients.py")
        donor = {
            "inputs": [{"cache_length": 0}],
            "logits": [torch.tensor([1.0, 2.0, -1.0, 99.0])],
        }
        run = copy.deepcopy(donor)
        run["logits"][0][3] = -999
        with patch.dict(sys.modules, {"research_qwen_gradients": grad}):
            result = self.module.paired_metrics(run, donor, 2, range(2))
            self.assertEqual(result[0]["audio_kl_base_to_edited"], 0)
            run["inputs"] = []
            with self.assertRaises(ValueError):
                self.module.paired_metrics(run, donor, 2, range(2))

    def test_orchestrator_records_failure_and_restores_after_donor_exception(self):
        model = torch.nn.Linear(2, 2)
        restored = []
        pilot = SimpleNamespace(restore_and_verify=lambda: restored.append(True))
        modules = {
            "qwen_gradient_qualification": SimpleNamespace(hook_inventory=lambda m: {}),
            "research_qwen_interventions": self.interventions,
        }
        records = []
        runner = SimpleNamespace(
            write_json=lambda p, v: records.append(copy.deepcopy(v)),
            trajectory=lambda *a, **k: (_ for _ in ()).throw(
                RuntimeError("injected donor")
            ),
        )
        talker = SimpleNamespace(
            config=SimpleNamespace(
                codec_eos_token_id=2,
                code_predictor_config=SimpleNamespace(vocab_size=2),
            )
        )
        model.talker = talker
        import tempfile

        with (
            tempfile.TemporaryDirectory() as directory,
            patch.dict(sys.modules, modules),
        ):
            with self.assertRaisesRegex(RuntimeError, "injected donor"):
                self.module.run_interventions(
                    tts=SimpleNamespace(model=model),
                    pilot=pilot,
                    runner=runner,
                    legacy=SimpleNamespace(load_script=lambda _: None),
                    prompt=None,
                    cases=[{"name": "ru-ladno"}],
                    generation={},
                    histories={("ru-stress", "ru-ladno"): SimpleNamespace(frames=2)},
                    controls={},
                    configs={},
                    identities={},
                    plan={"targeted": {}},
                    output=Path(directory) / "results",
                    deadline=time.monotonic() + 60,
                )
        self.assertTrue(restored)
        self.assertEqual(records[-1]["status"], "failed")
        self.assertTrue(records[-1]["base_restored"])

    def test_full_orchestration_and_mid_intervention_failure_restore(self):
        import tempfile

        import numpy as np

        for fail_at in (None, 13):
            model = torch.nn.Linear(2, 2, bias=False)
            baseline = model.weight.detach().clone()
            model.talker = SimpleNamespace(
                config=SimpleNamespace(
                    codec_eos_token_id=2,
                    code_predictor_config=SimpleNamespace(vocab_size=2),
                )
            )
            records = []
            calls = []

            @contextmanager
            def selective(*, model=model, baseline=baseline, **_):
                with torch.no_grad():
                    model.weight.copy_(baseline + 1)
                try:
                    yield {}
                finally:
                    with torch.no_grad():
                        model.weight.copy_(baseline)

            def restore(model=model, baseline=baseline):
                with torch.no_grad():
                    model.weight.copy_(baseline)

            def trajectory(
                tts,
                prompt,
                case,
                generation,
                path,
                *,
                model=model,
                calls=calls,
                fail_at=fail_at,
                **kwargs,
            ):
                calls.append(path.name)
                if len(calls) == fail_at:
                    raise RuntimeError("injected active edit")
                history = kwargs.get("history")
                frames = history.frames if history else 1
                scalar = float(model.weight.detach().sum())
                return {
                    "inputs": [{"step": i} for i in range(frames + 1)],
                    "logits": [
                        torch.tensor([1.0, scalar, -1.0]) for _ in range(frames + 1)
                    ],
                    "codes": np.zeros((frames, 16), dtype=np.int64),
                    "pcm": np.array([scalar], dtype=np.float32),
                    "receipt": {"stop": {"reason": "EOS"}},
                }

            pilot = SimpleNamespace(selective=selective, restore_and_verify=restore)
            expected_ru = {
                "weight": self.identity.resident_tensor_identity(baseline + 1)
            }
            runner = SimpleNamespace(
                trajectory=trajectory,
                artifact=lambda p: {"path": str(p)},
                write_json=lambda p, v, records=records: records.append(
                    copy.deepcopy(v)
                ),
            )
            legacy = SimpleNamespace(
                verify_weight_state=lambda *a: {},
                load_script=lambda _: SimpleNamespace(
                    require_saved_equal=lambda *a: None
                ),
            )
            modules = {
                "source_lab_identity": self.identity,
                "qwen_gradient_qualification": SimpleNamespace(
                    hook_inventory=lambda m: {}
                ),
                "research_qwen_interventions": self.interventions,
                "research_qwen_gradients": load("research_qwen_gradients.py"),
            }
            cases = [{"name": name} for name in ("ru-no", "ru-ladno")]
            histories = {
                (c["history"], c["case"]): SimpleNamespace(
                    frames=c["frames"], summary=lambda c=c: {"frames": c["frames"]}
                )
                for c in self.module.CONTEXTS
            }

            def fake_replacements(pilot, state, plan, model=model):
                value = model.weight.detach().clone()
                if state != "ru-unchanged":
                    value += 0.125
                return {"weight": value}, []

            with (
                tempfile.TemporaryDirectory() as directory,
                patch.dict(sys.modules, modules),
            ):
                with patch.object(self.module, "replacements", fake_replacements):
                    kwargs = dict(
                        tts=SimpleNamespace(model=model),
                        pilot=pilot,
                        runner=runner,
                        legacy=legacy,
                        prompt=None,
                        cases=cases,
                        generation={},
                        histories=histories,
                        controls={
                            ("base", "ru-ladno"): Path(directory),
                            ("ru-stress", "ru-no"): Path(directory),
                            ("ru-stress", "ru-ladno"): Path(directory),
                        },
                        configs={"base": {}, "ru-stress": {}},
                        identities={"ru-stress": {"tensors": expected_ru}},
                        plan={
                            "targeted": {
                                "free_cases": cases
                                + [{"name": "contrast"}, {"name": "ending"}],
                                "max_backup_bytes": 1024,
                            }
                        },
                        output=Path(directory) / "result",
                        deadline=time.monotonic() + 60,
                    )
                    if fail_at:
                        with self.assertRaisesRegex(
                            RuntimeError, "injected active edit"
                        ):
                            self.module.run_interventions(**kwargs)
                    else:
                        result = self.module.run_interventions(**kwargs)
                        self.assertEqual(result["status"], "pass")
                        self.assertEqual(
                            sum(len(s["free"]) for s in result["states"]), 24
                        )
                        self.assertEqual(
                            sum(len(s["forced"]) for s in result["states"]), 18
                        )
                        self.assertTrue(
                            all(s["free_repeat_exact"] for s in result["states"])
                        )
            self.assertTrue(torch.equal(model.weight, baseline))
            self.assertTrue(records[-1]["base_restored"])
            self.assertTrue(records[-1]["hooks_restored"])
            self.assertEqual(records[-1]["status"], "failed" if fail_at else "pass")
