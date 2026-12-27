"""Regression coverage for class-based EOS flags and frozen comparison cells."""

import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from test_pack_qwen_adaptive_beta import packer, wav
from test_qwen_adaptive_beta import RESEARCH, ROOT, adaptive, load_script
from test_qwen_adaptive_beta_quality import (
    FixtureWeights,
    artifact,
    quality,
    write_json,
)

legacy = load_script("run-qwen-lora-hybrids")
COUNTS = {
    "selected_targets_exact": 196,
    "fractional_targets_exact": 196,
    "non_targets_exact": 284,
    "base_targets_exact": 0,
}


def weight(beta):
    return {
        "target_sha256": {f"target_{i}": f"{int(beta[-2:]):064x}" for i in range(196)},
        "counts": COUNTS,
    }


class PacketFixture(FixtureWeights):
    """Only placeholder PCM16 and trace bindings; no models or real speech."""

    artifact = staticmethod(artifact)

    def verify_weight_state(self, *args, **kwargs):
        super().verify_weight_state(*args, **kwargs)
        return COUNTS

    def trajectory(self, tts, prompt, case, generation, path, **kwargs):
        result = super().trajectory(tts, prompt, case, generation, path, **kwargs)
        path.mkdir(parents=True)
        audio = path / "audio.wav"
        wav(audio, (1, -2))
        write_json(
            path / "trace.json",
            {
                "case": case,
                "replay": None,
                "inputs": result["inputs"],
                "stop": result["receipt"]["stop"],
                "sample_rate": 24000,
                "samples": 2,
                "artifacts": [artifact(audio)],
            },
        )
        return result


class BetaComparisonTests(unittest.TestCase):
    def setUp(self):
        area = ROOT / ".tmp"
        area.mkdir(exist_ok=True)
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory(dir=area)))
        self.run_dir = self.root / ".tmp/base-acceptance/new"
        self.path = self.run_dir / "campaign/results.json"
        self.path.parent.mkdir(parents=True)
        self.output = self.path.parent / "adaptive_beta_quality"
        self.reference = self.run_dir / "reference.wav"
        wav(self.reference, (2, 4))
        self.base = {"fixture": True}
        self.weights = {b: weight(b) for b in ("0.40", "0.45", "0.49")}
        self.fixture = PacketFixture()
        self.plan = json.loads(quality.frozen_plan("policy").read_bytes())
        self.enterContext(
            patch.dict(sys.modules, {"qwen_adaptive_beta_quality": quality})
        )

        self.ref = artifact(self.reference)
        self.transcript = (
            (RESEARCH / "lora-strength-pilot-reference-20261130.txt")
            .read_bytes()
            .decode("utf-8")
        )
        self.screen = {"weights": self.weights, "rows": []}
        self.paired = {
            "stage": "shortlist",
            "status": "quality_complete",
            "rows": [],
            "weights": {
                b: {**self.weights[b], "matches_archived_state": True}
                for b in quality.PAIRED_BETAS
            },
        }
        self.archives = {}
        for name, result in [
            ("baseline_results", {"adaptive_beta": self.screen}),
            ("shortlist_results", {"adaptive_beta_quality": self.paired}),
        ]:
            path = self.run_dir.parent / name / "campaign" / "results.json"
            path.parent.mkdir(parents=True)
            self.archives[name] = ({"path": str(path)}, result)
        self.paired["baseline_results"] = self.archives["baseline_results"][0]
        self.enterContext(
            patch.object(
                quality, "_archive", side_effect=lambda *args: self.archives[args[-1]]
            )
        )

    def prepare_contrast(self):
        self.plan = json.loads(quality.frozen_plan("contrast").read_bytes())
        cases, _ = quality.classified_cases(self.plan["quality_followup"])
        for case in cases:
            screen = case["seed"] in (64, 72)
            phase = "screen" if screen else "quality"
            ledger = "baseline_results" if screen else "shortlist_results"
            parent = Path(self.archives[ledger][0]["path"]).parent
            branch = "adaptive_beta" if screen else "adaptive_beta_quality"
            for beta in ("0.40", "0.45", "0.49") if screen else ("0.40", "0.49"):
                key = adaptive.case_id(case)
                cell = parent / branch / f"{phase}-beta-{beta}" / key
                fixture = PacketFixture()
                with fixture.selective(default=float(beta)):
                    run = fixture.trajectory(
                        "tts",
                        "aligned",
                        case,
                        {"same": True},
                        cell,
                        observed=True,
                        compact=True,
                    )
                assessment = adaptive.assess(
                    run["receipt"]["stop"],
                    frames=len(run["codes"]),
                    samples=2,
                    peak=2 / 32768,
                    short=case["name"] == "ru-yes",
                )
                (self.screen if screen else self.paired)["rows"].append(
                    {
                        "phase": phase,
                        "status": "completed",
                        "source": "generated",
                        "beta": beta,
                        "case": case,
                        "assessment": assessment,
                        "wav": artifact(cell / "audio.wav"),
                        "trace": artifact(cell / "trace.json"),
                    }
                )

    def execute(self, deadline=1500):
        with patch.object(quality, "time", self.fixture):
            return quality.run_campaign(
                root=self.root,
                tts="tts",
                pilot=self.fixture,
                runner=self.fixture,
                legacy=self.fixture,
                prompt="aligned",
                generation={"same": True},
                identities={"base": self.base},
                plan=self.plan,
                output=self.output,
                deadline=deadline,
            )

    def pack(self, result, *, restore=True):
        settings = self.plan["quality_followup"]
        fixture_plan = self.root / "fixture-plan.json"
        self.plan["adaptive"]["reference_sha256"] = self.ref["sha256"]
        write_json(fixture_plan, self.plan)
        write_json(self.path.with_name("base-identity.json"), self.base)
        write_json(
            self.path,
            {
                "status": quality._OUTER_COMPLETE,
                "base_restored": restore,
                "baseline_after_restore_exact": True,
                "baseline_before_adaptive_exact": True,
                "reference": self.ref,
                "reference_text": self.transcript,
                "plan": artifact(fixture_plan),
                "checkpoint_writes": False,
                "initial_state": self.base,
                "final_state": self.base,
                "adaptive_beta_quality": result,
            },
        )
        with patch.object(quality, "frozen_plan", return_value=fixture_plan):
            return packer.pack(
                self.root, self.path, self.run_dir / "blind",
                seed=settings["shuffle_seed"],
            )

    def test_plans_bind_class_seed_and_unchanged_generation(self):
        original = json.loads(
            (RESEARCH / "astra-causal-stage1-plan-20261130.json").read_bytes()
        )
        for stage, count in (("contrast", 10), ("policy", 18)):
            plan = json.loads(quality.frozen_plan(stage).read_bytes())
            quality.validate_plan(plan, original, legacy)
            settings = plan["quality_followup"]
            cases, classes = quality.classified_cases(settings)
            self.assertEqual(len(cases), count)
            self.assertEqual(len(classes), count)
            self.assertTrue(all("utterance_class" not in c for c in cases))
            if stage == "policy":
                self.assertEqual({c["seed"] for c in cases}, {109, 127})
                self.assertEqual(
                    settings["policy"], {"short_reply": "0.40", "sentence": "0.49"}
                )
                self.assertEqual(list(classes.values()).count("short_reply"), 8)
            else:
                self.assertEqual(
                    [c["seed"] for c in cases if c["text"] == "Да."], [64, 72, 83, 97]
                )
            phrase = settings["phrases"][0]
            phrase["utterance_class"] = "sentence"
            with self.assertRaisesRegex(ValueError, "changed classified"):
                quality.validate_plan(plan, original, legacy)
            for value in ("auto", None):
                if value:
                    phrase["utterance_class"] = value
                else:
                    del phrase["utterance_class"]
                with self.assertRaisesRegex(ValueError, "utterance_class"):
                    quality.classified_cases(settings)

    def test_new_four_frame_reply_is_suspect_like_original_and_not_a_verdict(self):
        phrase = self.plan["quality_followup"]["phrases"][0]
        phrase.update(name="ru-yes-exclamation", text="Да!")
        self.fixture.short_case = "ru-yes-exclamation-109"
        results = self.execute()
        row = results["rows"][0]
        self.assertEqual(row["utterance_class"], "short_reply")
        self.assertEqual(row["assessment"]["flags"], ["short_eos_history"])
        self.assertEqual(row["assessment"]["speech_quality"], "not_assessed")
        self.assertEqual(row["pronunciation"], "not_assessed")
        self.assertEqual(row["audible_speech"], "not_assessed")
        self.assertEqual(results["rows"][1]["assessment"]["status"], "clear")

    def test_quiet_pcm_empty_pcm_and_zero_pcm_are_not_speech_verdicts(self):
        for frames, samples, peak, flags in (
            (4, 7671, 664 / 32768, ["short_eos_history"]),
            (10, 19176, 664 / 32768, []),
            (10, 19176, 0, ["peak_below_one_pcm16_lsb"]),
            (10, 0, 0, ["empty_pcm"]),
            (10, 19176, 0.3, []),
            (0, 0, 0, ["no_complete_codec_frames", "short_eos_history", "empty_pcm"]),
        ):
            stop = {
                "code_groups": 16,
                "observation_enabled": True,
                "stop_reason": "EOS",
                "token_frame_alignment": "verified",
                "complete_audio_frames": frames,
            }
            result = adaptive.assess(
                stop, frames=frames, samples=samples, peak=peak, short=True
            )
            self.assertEqual(result["flags"], flags)
            self.assertEqual(result["speech_quality"], "not_assessed")

    def test_contrast_runs_28_and_blinds_50_including_suspect_control(self):
        self.prepare_contrast()
        result = self.execute()
        self.assertEqual(self.fixture.entries, [0.45, 0.47, 0.48])
        self.assertEqual(self.fixture.entries, self.fixture.restores)
        self.assertEqual(len(self.fixture.generated), 28)
        self.assertEqual(len(result["rows"]), 50)
        self.assertEqual(
            [
                len([c for b, c, _ in self.fixture.generated if b == target])
                for target in self.fixture.entries
            ],
            [8, 10, 10],
        )
        self.assertEqual(len(result["quality_admissions"]), 3)
        rows = result["rows"]
        with self.assertRaisesRegex(ValueError, "exact Base restoration"):
            self.pack(result, restore=False)
        with self.assertRaisesRegex(ValueError, "incomplete"):
            self.pack({**result, "rows": rows[:-1]})
        altered = [{**rows[0], "source": "generated"}, *rows[1:]]
        with self.assertRaisesRegex(ValueError, "changed archived"):
            self.pack({**result, "rows": altered})
        swapped = {**rows[-1], "trace": rows[-2]["trace"]}
        with self.assertRaisesRegex(ValueError, "unexpected fresh"):
            self.pack({**result, "rows": [*rows[:-1], swapped]})
        self.assertFalse((self.run_dir / "blind").exists())
        key = json.loads(self.pack(result).read_bytes())
        tracks = key["tracks"]
        self.assertEqual(len(tracks), 50)
        self.assertEqual(sum(r["generation_source"] == "generated" for r in tracks), 28)
        self.assertTrue(any(r["mechanical_assessment"]["flags"] for r in tracks))
        index = json.loads((self.run_dir / "blind/index.json").read_bytes())
        self.assertEqual([len(g["tracks"]) for g in index["groups"]], [5] * 10)
        for label in ("beta", "seed", "suspect", "0.49", "utterance_class"):
            self.assertNotIn(label, json.dumps(index))

    def test_policy_requires_fresh_pairs_and_restores_after_prefill_failure(self):
        self.fixture.mismatch = (0.49, "ru-coming-109")
        with self.assertRaisesRegex(ValueError, "prefill"):
            self.execute()
        self.assertEqual(self.fixture.restores, [0.40, 0.49])

    def test_policy_blinds_eighteen_fresh_pairs_with_no_third_synthesis(self):
        result = self.execute()
        self.assertEqual(self.fixture.entries, [0.40, 0.49])
        self.assertEqual(len(self.fixture.generated), 36)
        self.assertEqual(self.fixture.entries, self.fixture.restores)
        tracks = json.loads(self.pack(result).read_bytes())["tracks"]
        self.assertEqual(len(tracks), 36)
        for left, right in zip(tracks[::2], tracks[1::2], strict=True):
            self.assertEqual(left["case"], right["case"])
            self.assertEqual(left["utterance_class"], right["utterance_class"])
            self.assertEqual({left["beta"], right["beta"]}, {"0.40", "0.49"})

    def test_missing_screen_cell_and_mismatched_weights_fail_before_entry(self):
        self.prepare_contrast()
        self.paired["weights"]["0.49"]["matches_archived_state"] = False
        with self.assertRaisesRegex(ValueError, "weights"):
            self.execute()
        self.paired["weights"]["0.49"]["matches_archived_state"] = True
        self.screen["rows"].pop()
        with self.assertRaisesRegex(ValueError, "missing or duplicate"):
            self.execute()
        self.assertFalse(self.fixture.entries)

    def test_budget_does_not_authorize_packaging_partial_suites(self):
        self.prepare_contrast()
        result = self.execute(deadline=1019)
        self.assertEqual(result["status"], "not_run")
        self.assertFalse(self.fixture.entries)
        self.assertEqual(len(result["rows"]), 22)
        for stage in ("policy", "contrast"):
            status = legacy.completion_status(
                {
                    "adaptive_beta_quality": {
                        "stage": stage,
                        "status": "quality_partial",
                    },
                    "baseline_before_adaptive_exact": True,
                    "base_restored": True,
                    "baseline_after_restore_exact": True,
                    "expected_counts": adaptive.EXPECTED_COUNTS,
                }
            )
            self.assertEqual(status, "incomplete_adaptive_beta_quality")
