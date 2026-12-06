"""Model-free tests of the research beta search decisions."""

import importlib.util
import unittest
from pathlib import Path

source = Path(__file__).resolve().parents[2] / "scripts/qwen_beta_search.py"
spec = importlib.util.spec_from_file_location("qwen_beta_search", source)
assert spec is not None and spec.loader is not None
policy = importlib.util.module_from_spec(spec)
spec.loader.exec_module(policy)


class BetaSearchTests(unittest.TestCase):
    def test_coarse_does_not_stop_or_skip_upper_strength_after_suspect(self):
        state = {}
        self.assertEqual(
            policy.decide(state, remaining_points=8)["points"], ["0.35", "0.40"]
        )
        state.update({"0.35": "clear", "0.40": "suspect"})
        result = policy.decide(state, remaining_points=6)
        self.assertEqual(result["points"], ["0.45", "0.50"])
        self.assertEqual(result["speech_quality"], "not_assessed")
        self.assertEqual(result["reason"], "complete_independent_coarse_screen")

    def test_transition_attempts_both_ends_on_hundredth_grid(self):
        state = dict.fromkeys(policy.COARSE, "clear")
        state["0.50"] = "suspect"
        result = policy.decide(state, remaining_points=4)
        self.assertEqual(result["points"], ["0.49", "0.46"])
        self.assertEqual([x["resolution"] for x in result["probes"]], ["0.01"] * 2)
        self.assertEqual(
            result["transition_brackets"],
            [
                {
                    "left": "0.45",
                    "right": "0.50",
                    "left_status": "clear",
                    "right_status": "suspect",
                },
            ],
        )

    def test_nonmonotonic_recovery_bracket_and_upper_viable_interval(self):
        state = dict.fromkeys(policy.COARSE, "clear")
        state["0.40"] = "suspect"
        result = policy.decide(state, remaining_points=4, max_batch=4)
        self.assertEqual(result["points"], ["0.44", "0.49", "0.39", "0.41"])
        self.assertEqual(result["probes"][1]["kind"], "upper_interval_scout")
        self.assertEqual(
            result["transition_brackets"][1],
            {
                "left": "0.40",
                "right": "0.45",
                "left_status": "suspect",
                "right_status": "clear",
            },
        )
        state["0.44"] = "clear"
        serial = policy.decide(state, remaining_points=2, max_batch=1)
        self.assertEqual(serial["points"], ["0.49"])
        state.update({"0.44": "clear", "0.49": "clear"})
        again = policy.decide(state, remaining_points=2)
        self.assertNotIn("upper_interval_scout", [p["kind"] for p in again["probes"]])
        self.assertIn("0.39", again["points"])
        self.assertTrue(set(again["points"]).isdisjoint(state))

    def test_fine_steps_only_in_reestablished_bracket(self):
        state = dict.fromkeys(policy.COARSE, "clear")
        state.update({"0.49": "clear", "0.50": "suspect"})
        half = policy.decide(state, remaining_points=1, max_batch=4)
        self.assertEqual(half["points"], ["0.495"])
        self.assertEqual(half["probes"][0]["resolution"], "0.005")
        state["0.495"] = "suspect"
        quarter = policy.decide(state, remaining_points=1)
        self.assertEqual(quarter["points"], ["0.4925"])
        self.assertEqual(quarter["probes"][0]["resolution"], "0.0025")
        state["0.4925"] = "clear"
        end = policy.decide(state, remaining_points=3)
        self.assertEqual(end["reason"], "minimum_warranted_resolution_reached")
        self.assertFalse(end["points"])

    def test_coarser_unresolved_bracket_before_finer_one(self):
        state = {
            "0.35": "clear",
            "0.40": "suspect",
            "0.45": "suspect",
            "0.49": "suspect",
            "0.50": "clear",
        }
        result = policy.decide(state, remaining_points=3)
        self.assertEqual(result["points"], ["0.39", "0.36"])

    def test_incomplete_is_neither_a_suspect_nor_a_retry(self):
        state = dict.fromkeys(policy.COARSE, "clear")
        state.update({"0.40": "incomplete", "0.45": "suspect", "0.50": "incomplete"})
        result = policy.decide(state, remaining_points=20)
        self.assertEqual(result["reason"], "no_observed_transition")
        self.assertFalse(result["transition_brackets"])
        state["0.37"] = "suspect"
        result = policy.decide(state, remaining_points=20)
        self.assertEqual(result["points"], ["0.36"])

    def test_grid_is_not_densified_without_observed_contrary_evidence(self):
        for flag in ("clear", "suspect", "incomplete"):
            result = policy.decide(
                dict.fromkeys(policy.COARSE, flag), remaining_points=8
            )
            self.assertEqual(result["status"], "stop")
            self.assertEqual(result["reason"], "no_observed_transition")
            self.assertEqual(result["speech_quality"], "not_assessed")

    def test_no_budget_and_bad_inputs(self):
        empty = policy.decide({}, remaining_points=0)
        self.assertEqual(empty["reason"], "point_budget_exhausted")
        self.assertFalse(empty["points"])
        self.assertEqual(policy.decide({}, remaining_points=1)["points"], ["0.35"])
        for state in (
            {"0.35": "pass"},
            {"0.34": "clear"},
            {"0.501": "clear"},
            {"0.3501": "clear"},
            {"0.35": "clear", "0.3500": "suspect"},
            {"nan": "incomplete"},
        ):
            with self.subTest(state=state), self.assertRaises(ValueError):
                policy.decide(state, remaining_points=1)
        with self.assertRaises(ValueError):
            policy.decide({}, remaining_points=-1)
        with self.assertRaises(ValueError):
            policy.decide({}, remaining_points=1, max_batch=0)
