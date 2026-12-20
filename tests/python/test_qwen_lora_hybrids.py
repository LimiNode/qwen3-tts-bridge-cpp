"""CPU-only contracts for the frozen early/late LoRA weight experiment."""

import copy
import importlib.util
import json
import unittest
from contextlib import contextmanager
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch


def load_module():
    path = Path(__file__).parents[2] / "scripts" / "run-qwen-lora-hybrids.py"
    spec = importlib.util.spec_from_file_location("qwen_lora_hybrids", path)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class FakePilot:
    def __init__(self):
        self.restored = True
        self.calls = []

    @contextmanager
    def selective(self, **kwargs):
        self.calls.append(kwargs)
        self.restored = False
        try:
            yield {"applied": True}
        finally:
            self.restored = True


class HybridPilotTests(unittest.TestCase):
    def setUp(self):
        self.module = load_module()
        self.keys = [
            f"talker.model.layers.{layer}.{module}.weight"
            for layer in range(28)
            for module in self.module.MODULES
        ]
        self.configs = self.module.configurations(self.keys)
        self.cases = [
            {
                "name": name,
                "text": value[0],
                "seed": value[1],
                "language": "Russian",
                "max_new_tokens": 128,
            }
            for name, value in self.module.CASES.items()
        ]

    def plan(self):
        return {
            "states": list(self.module.STATES),
            "cases": list(self.module.CASES),
            "active_targets": dict(self.module.ACTIVE_TARGETS),
            "frames": {"ru-no": 3, "ru-ladno": 2},
            "limits": {
                "seconds": 1800,
                "soft_stop_seconds": 1620,
                "gpu": "CMP 50HX",
                "resident_model_processes": 1,
                "max_vram_bytes": 18 * 1024**3,
                "max_output_bytes": 1024**3,
                "min_free_disk_bytes": 2 * 1024**3,
                "min_commit_headroom_bytes": 8 * 1024**3,
            },
        }

    def original(self):
        path = (
            Path(__file__).parents[2]
            / "docs"
            / "cmp50hx-research"
            / "astra-causal-stage1-plan-20261130.json"
        )
        return json.loads(path.read_text(encoding="utf-8"))

    def test_exact_complementary_inventory(self):
        groups = self.module.target_groups(self.keys)
        self.assertEqual(len(groups["early"]), 21)
        self.assertEqual(len(groups["late"]), 175)
        self.assertFalse(set(groups["early"]) & set(groups["late"]))
        self.assertEqual(set(groups["early"] + groups["late"]), set(self.keys))
        for state, expected in self.module.ACTIVE_TARGETS.items():
            config = self.configs[state]
            actual = sum(
                config["layer_strengths"][int(k.split(".")[3])] for k in self.keys
            )
            self.assertEqual(actual, expected)
            self.assertEqual(config["active_target_count"], expected)
            self.assertEqual(config["inactive_target_count"], 196 - expected)
        for layer in range(28):
            self.assertEqual(
                self.configs["hybrid-a"]["layer_strengths"][layer],
                0.0 if layer < 3 else 1.0,
            )
            self.assertEqual(
                self.configs["hybrid-b"]["layer_strengths"][layer],
                1.0 if layer < 3 else 0.0,
            )

    def test_inventory_rejects_missing_duplicate_or_unknown_targets(self):
        for keys in (
            self.keys[:-1],
            self.keys[:-1] + [self.keys[0]],
            self.keys[:-1] + ["talker.model.layers.28.mlp.up_proj.weight"],
            self.keys[:-1] + ["talker.model.layers.2.mlp.other.weight"],
            self.keys[:-1] + ["talker.model.layers.bad.mlp.up_proj.weight"],
        ):
            with self.subTest(last=keys[-1]), self.assertRaises(ValueError):
                self.module.configurations(keys)

    def test_all_free_audio_precedes_forced_history(self):
        schedule = self.module.trajectory_schedule(self.cases)
        self.assertEqual(len(schedule), 24)
        self.assertEqual([s[0] for s in schedule], ["free"] * 8 + ["forced"] * 16)
        self.assertEqual(
            [(s[1], s[2]["name"], s[2]["seed"]) for s in schedule[:8]],
            [
                (state, name, seed)
                for state in self.module.STATES
                for name, seed in (("ru-no", 64), ("ru-ladno", 2027))
            ],
        )
        completed = []
        with self.assertRaisesRegex(RuntimeError, "forced diagnostic"):
            for item in schedule:
                if item[0] == "forced":
                    raise RuntimeError("forced diagnostic failed")
                completed.append(item)
        self.assertEqual(len(completed), 8)
        self.assertEqual({s[3] for s in schedule[8:]}, {"base", "ru-stress"})

    def test_exception_safe_selective_scope(self):
        pilot = FakePilot()

        def fail(applied):
            self.assertEqual(applied, {"applied": True})
            self.assertFalse(pilot.restored)
            raise RuntimeError("synthetic generation failure")

        with self.assertRaisesRegex(RuntimeError, "generation failure"):
            self.module.in_configuration(pilot, self.configs["hybrid-a"], fail)
        self.assertTrue(pilot.restored)
        self.assertEqual(
            pilot.calls,
            [
                {
                    "default": 0.0,
                    "layer_strengths": self.configs["hybrid-a"]["layer_strengths"],
                }
            ],
        )
        value = self.module.in_configuration(pilot, self.configs["base"], lambda _: 7)
        self.assertEqual(value, 7)
        self.assertTrue(pilot.restored)

    def test_partial_deadline_or_missing_evidence_never_complete(self):
        complete = {
            "free": [{}] * 8,
            "forced": [{}] * 16,
            "base_restored": True,
            "baseline_after_restore_exact": True,
        }
        self.assertTrue(self.module.completion_status(complete).startswith("completed"))
        for change in (
            {"free": [{}] * 7},
            {"forced": [{}] * 15},
            {"base_restored": False},
            {"baseline_after_restore_exact": False},
            {"soft_deadline_reached": True},
        ):
            with self.subTest(change=change):
                self.assertFalse(
                    self.module.completion_status({**complete, **change}).startswith(
                        "completed"
                    )
                )

    def test_quality_completion_requires_base_qualification(self):
        complete = {
            "expected_counts": {"free": 0, "development": 0},
            "adaptive_beta_quality": {"status": "quality_complete"},
            "baseline_before_adaptive_exact": True,
            "baseline_after_restore_exact": True,
            "base_restored": True,
        }
        self.assertTrue(self.module.completion_status(complete).startswith("completed"))
        for change in (
            {"adaptive_beta_quality": {"status": "not_run"}},
            {
                "adaptive_beta_quality": {
                    "stage": "shortlist",
                    "status": "quality_partial",
                }
            },
            {"baseline_before_adaptive_exact": False},
            {"baseline_after_restore_exact": False},
            {"base_restored": False},
        ):
            with self.subTest(change=change):
                self.assertFalse(
                    self.module.completion_status({**complete, **change}).startswith(
                        "completed"
                    )
                )

    def test_frozen_case_and_resource_plan(self):
        self.assertEqual(
            self.module.validate_plan(self.plan(), self.original()), self.cases
        )
        for field, value in (
            ("states", ["base"]),
            ("cases", ["ru-ladno", "ru-no"]),
            ("frames", {"ru-no": 2, "ru-ladno": 2}),
            ("active_targets", {"base": 0}),
        ):
            plan = self.plan()
            plan[field] = value
            with self.subTest(field=field), self.assertRaises(ValueError):
                self.module.validate_plan(plan, self.original())
        for field, value in (
            ("seconds", 1801),
            ("soft_stop_seconds", 1800),
            ("gpu", "RTX 4090"),
            ("resident_model_processes", 2),
            ("max_vram_bytes", 19 * 1024**3),
            ("max_output_bytes", 2 * 1024**3),
            ("min_free_disk_bytes", 1024**3),
            ("min_commit_headroom_bytes", 7 * 1024**3),
        ):
            plan = self.plan()
            plan["limits"][field] = value
            with self.subTest(field=field), self.assertRaises(ValueError):
                self.module.validate_plan(plan, self.original())
        for field, value in (
            ("seed", 65),
            ("text", "Нет!"),
            ("max_new_tokens", 256),
            ("language", "Auto"),
        ):
            original = self.original()
            original["discovery_cases"][0][field] = value
            with self.subTest(field=field), self.assertRaises(ValueError):
                self.module.validate_plan(self.plan(), original)
        original = self.original()
        original["generation"]["temperature"] = 1.0
        with self.assertRaises(ValueError):
            self.module.validate_plan(self.plan(), original)

    def test_published_plan_matches_runner(self):
        path = (
            Path(__file__).parents[2]
            / "docs"
            / "cmp50hx-research"
            / "astra-lora-hybrids-plan-20261130.json"
        )
        plan = json.loads(path.read_text(encoding="utf-8"))
        self.assertEqual(self.module.validate_plan(plan, self.original()), self.cases)

    def test_full_state_validation_rejects_nonselected_drift(self):
        base = {key: {"identity": "base"} for key in self.keys}
        base["talker.codec_head.weight"] = {"identity": "untouched"}
        ru = {key: {"identity": "ru"} for key in self.keys}
        ru["talker.codec_head.weight"] = base["talker.codec_head.weight"]
        identities = {"base": {"tensors": base}, "ru-stress": {"tensors": ru}}
        config = self.configs["hybrid-a"]
        state = {
            key: copy.deepcopy(ru[key] if key in config["groups"]["late"] else value)
            for key, value in base.items()
        }
        pilot = SimpleNamespace(_originals=dict.fromkeys(self.keys), _state=state)
        helper = SimpleNamespace(resident_tensor_identity=lambda value: value)
        with patch.dict("sys.modules", {"source_lab_identity": helper}):
            result = self.module.verify_weight_state(pilot, config, identities)
            self.assertEqual(
                result,
                {
                    "selected_targets_exact": 175,
                    "base_targets_exact": 21,
                    "non_targets_exact": 1,
                },
            )
            for target in (
                config["groups"]["early"][0],
                "talker.codec_head.weight",
                config["groups"]["late"][0],
            ):
                previous = state[target]
                state[target] = {"identity": "corrupted"}
                with self.subTest(target=target), self.assertRaises(ValueError):
                    self.module.verify_weight_state(pilot, config, identities)
                state[target] = previous


if __name__ == "__main__":
    unittest.main()
