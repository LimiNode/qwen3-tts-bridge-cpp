"""CPU contracts for bounded refinement and saved-history comparisons."""

import copy
import importlib.util
import json
import unittest
from pathlib import Path
from types import SimpleNamespace
from typing import Any
from unittest.mock import patch

try:
    import numpy as numpy_module  # type: ignore[import-not-found]
    import torch as torch_module  # type: ignore[import-not-found]
except ModuleNotFoundError:
    numpy_module = None
    torch_module = None

np: Any = numpy_module
torch: Any = torch_module
ROOT = Path(__file__).parents[2]


def load(name: str) -> Any:
    path = ROOT / "scripts" / name
    spec = importlib.util.spec_from_file_location(path.stem, path)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class RefinementTests(unittest.TestCase):
    def setUp(self):
        self.legacy = load("run-qwen-lora-hybrids.py")
        self.refine = load("qwen_lora_refinement.py")
        self.keys = [f"talker.model.layers.{i}.{m}.weight" for i in range(28)
                     for m in self.legacy.MODULES]
        self.groups = self.legacy.target_groups(self.keys)
        self.configs = self.refine.configurations(self.keys, self.groups)

    def test_exact_c_to_f_and_matched_control(self):
        for state, config in self.configs.items():
            strengths = {key: config["target_strengths"].get(
                key, config["layer_strengths"][int(key.split(".")[3])]
            ) for key in self.keys}
            self.assertEqual(sum(v != 0 for v in strengths.values()),
                             self.refine.ACTIVE_TARGETS[state])
            for key, beta in strengths.items():
                early = key in self.groups["early"]
                expected = {
                    "hybrid-c": 0.35 if early else 1.0,
                    "hybrid-d": 0.0 if early else 0.35,
                    "hybrid-e": 0.0 if early and ".self_attn." in key else 1.0,
                    "hybrid-f": 0.0 if early and ".mlp." in key else 1.0,
                    "beta035": 0.35,
                }[state]
                self.assertEqual(beta, expected)

    def test_frozen_plan_and_schedule_never_touch_heldout(self):
        directory = ROOT / "docs" / "cmp50hx-research"
        plan = json.loads((directory / "astra-lora-refinement-plan-20261201.json")
                          .read_text(encoding="utf-8"))
        original = json.loads((directory / "astra-causal-stage1-plan-20261130.json")
                              .read_text(encoding="utf-8"))
        cases = self.refine.validate_plan(plan, original, self.legacy)
        schedule = self.refine.trajectory_schedule(cases, plan["development_cases"])
        self.assertEqual(len(schedule), 30)
        self.assertEqual([s[0] for s in schedule], ["free"] * 10 + ["development"] * 20)
        self.assertEqual({s[1] for s in schedule[10:]}, {"hybrid-a", "beta035"})
        for field in ("states", "active_targets", "development_cases"):
            changed = copy.deepcopy(plan)
            changed[field] = []
            with self.subTest(field=field), self.assertRaises(ValueError):
                self.refine.validate_plan(changed, original, self.legacy)
        for field in ("case_seeds", "base_frames"):
            changed = copy.deepcopy(plan)
            changed[field]["ru-no"] += 1
            with self.subTest(field=field), self.assertRaises(ValueError):
                self.refine.validate_plan(changed, original, self.legacy)

    def test_target_overrides_reach_scoped_pilot(self):
        class Pilot:
            def selective(self, **kwargs):
                self.kwargs = kwargs
                return patch.dict({}, {})
        pilot = Pilot()
        self.legacy.in_configuration(pilot, self.configs["hybrid-e"], lambda _: None)
        self.assertEqual(pilot.kwargs["target_strengths"],
                         self.configs["hybrid-e"]["target_strengths"])

    def test_partial_refinement_is_not_completed(self):
        result = {"expected_counts": {"free": 10, "development": 20},
                  "free": [{}] * 10, "development": [{}] * 20,
                  "base_restored": True, "baseline_after_restore_exact": True}
        self.assertTrue(self.legacy.completion_status(result).startswith("completed"))
        result["development"].pop()
        self.assertFalse(self.legacy.completion_status(result).startswith("completed"))
        result["expected_counts"] = {}
        self.assertFalse(self.legacy.completion_status(result).startswith("completed"))

    @unittest.skipIf(torch is None, "optional research Torch unavailable")
    def test_fractional_identity_and_drift_detection(self):
        key = self.keys[0]
        original = torch.tensor([[0.7, 0.3], [0.2, 0.9]], dtype=torch.bfloat16)
        b, a = torch.eye(2), torch.tensor([[0.2, -0.8], [0.5, 0.1]])
        merged = (original.float() + ((b @ a) * 2.0) * 0.35).to(torch.bfloat16)
        def identity(value):
            return value.float().tolist()
        base = {key: identity(original), "head": [[1.0]]}
        ru = {key: [[99.0]], "head": [[1.0]]}
        pilot = SimpleNamespace(
            _state={key: merged.clone(), "head": torch.ones(1, 1)},
            _originals={key: original}, _factors={key: (b, a)},
            _torch=torch, provenance={"scale": 2.0},
        )
        config = {"default": 0.35, "layer_strengths": {}, "active_target_count": 1}
        helper = SimpleNamespace(resident_tensor_identity=identity)
        with patch.dict("sys.modules", {"source_lab_identity": helper}):
            result = self.legacy.verify_weight_state(
                pilot, config, {"base": {"tensors": base}, "ru-stress": {"tensors": ru}}
            )
            self.assertEqual(result["fractional_targets_exact"], 1)
            pilot._state[key][0, 0] += 1
            with self.assertRaises(ValueError):
                self.legacy.verify_weight_state(
                    pilot, config,
                    {"base": {"tensors": base}, "ru-stress": {"tensors": ru}}
                )


@unittest.skipIf(np is None, "optional NumPy unavailable")
class DivergenceTests(unittest.TestCase):
    def test_predictor_difference_can_precede_talker_difference(self):
        module = load("analyze-qwen-trajectory-divergence.py")
        raw = np.array([[0.0, 1.0, 2.0], [1.0, 2.0, 3.0]])
        left = {"codes": np.zeros((1, 16), dtype=int), "raw": raw,
                "trace": {"stop": {"selected_token_ids": [0, 2]},
                          "inputs": [{"same": True}] * 2,
                          "metrics": [{"continuation_token_count": 2}] * 2}}
        right = copy.deepcopy(left)
        right["codes"][0, 5] = 4
        right["trace"]["stop"]["selected_token_ids"][1] = 1
        result = module.compare(left, right)
        self.assertEqual(result["first_talker_difference"]["index"], 1)
        self.assertEqual(result["first_predictor_difference"]["frame"], 0)
        self.assertEqual(result["first_predictor_difference"]["codebook"], 5)
        self.assertEqual(
            result["common_decisions"][0]["continuation_total_variation"], 0
        )
        self.assertEqual(result["common_decisions"][0]["continuation_js_nats"], 0)
        self.assertIsNone(module.first_difference([1, 2], [1, 2]))
        self.assertTrue(module.first_difference([1], [1, 2])["length_only"])
