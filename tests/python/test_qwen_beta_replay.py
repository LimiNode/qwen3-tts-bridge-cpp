"""Fake trajectories for the optional, separately gated 4x16 crossover."""

import importlib.util
import json
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from test_qwen_adaptive_beta import RESEARCH, ROOT, adaptive, load_script
from test_qwen_adaptive_beta_quality import quality
from test_qwen_beta_comparisons import PacketFixture, legacy, weight

with patch.dict(
    sys.modules,
    {
        "qwen_adaptive_beta": adaptive,
        "qwen_adaptive_beta_quality": quality,
    },
):
    replay = load_script("qwen_adaptive_beta_replay")


class ReplayTests(unittest.TestCase):
    def setUp(self):
        self.plan = json.loads(replay.PLAN.read_bytes())

    def test_exact_frozen_plan_and_partial_gate(self):
        original = json.loads(
            (RESEARCH / "astra-causal-stage1-plan-20261130.json").read_bytes()
        )
        replay.validate_plan(self.plan, original, legacy)
        self.plan["matched"]["prefix_frames"] = 3
        with self.assertRaisesRegex(ValueError, "changed replay"):
            replay.validate_plan(self.plan, original, legacy)
        self.assertEqual(
            legacy.completion_status(
                {
                    "adaptive_beta_replay": {"status": "incomplete"},
                    "baseline_before_adaptive_exact": True,
                }
            ),
            "incomplete_adaptive_beta_replay",
        )

    @unittest.skipUnless(importlib.util.find_spec("numpy"), "optional NumPy for replay")
    def test_crossovers_include_own_checks_and_fail_closed_on_drift(self):
        np = __import__("numpy")
        area = ROOT / ".tmp"
        area.mkdir(exist_ok=True)
        root = Path(self.enterContext(tempfile.TemporaryDirectory(dir=area)))
        fixture = PacketFixture()
        weights = {b: weight(b) for b in ("0.40", "0.49", "0.50")}
        prefixes = {}
        for pair in self.plan["matched"]["comparisons"]:
            for beta in pair["betas"]:
                seed = pair["seed"]
                scores = np.full((5, 3072), float(beta), dtype="float32")
                codes = np.full((4, 16), seed, dtype=int)
                codes[0, 8] = int(beta[-2:])
                prefixes[seed, beta] = {
                    "case": {"seed": seed},
                    "codes": codes,
                    "trace": {},
                    "raw": scores,
                    "post": scores.copy(),
                    "inputs": [{"cache_length_before": i} for i in range(5)],
                }

        def trajectory(tts, prompt, case, generation, directory, *, history):
            own = prefixes[case["seed"], f"{fixture.beta:.2f}"]
            raw, post = own["raw"].copy(), own["post"].copy()
            if mutation == "scores":
                post[4, 2150] += 1
            if mutation == "book":
                history[0, 8] += 1
            return {
                "inputs": own["inputs"],
                "codes": history,
                "logits": [SimpleNamespace(numpy=r.copy) for r in raw],
                "effective": [SimpleNamespace(numpy=r.copy) for r in post],
                "receipt": {
                    "metrics": [{}] * 5,
                    "replay": {
                        "all_codebooks_exact": True,
                        "talker_decisions": 5,
                        "predictor_calls": 4,
                        "terminal_selection": (
                            "forced_eos_prefix_boundary_not_natural_eos"
                        ),
                    },
                },
            }

        runner = SimpleNamespace(trajectory=trajectory, artifact=lambda path: {})
        self.enterContext(
            patch.object(replay, "load_prefixes", return_value=(prefixes, weights))
        )
        self.enterContext(patch.object(replay, "time", fixture))
        self.enterContext(
            patch.dict(
                sys.modules,
                {
                    "research_qwen_replay": SimpleNamespace(
                        MatchedHistory=lambda a: a.copy()
                    )
                },
            )
        )

        def execute():
            return replay.run_campaign(
                root=root,
                tts=None,
                pilot=fixture,
                runner=runner,
                legacy=fixture,
                prompt=None,
                generation={},
                identities={"base": {"fixture": True}},
                plan=self.plan,
                output=root / mutation,
                deadline=800,
            )

        mutation = "valid"
        result = execute()
        self.assertEqual(result["status"], "matched_complete")
        self.assertEqual(len(result["rows"]), 12)
        self.assertEqual(sum(r["own"] for r in result["rows"]), 6)
        for mutation in ("scores", "book"):
            with self.subTest(mutation=mutation), self.assertRaises(ValueError):
                execute()
        self.assertEqual(fixture.entries, fixture.restores)
