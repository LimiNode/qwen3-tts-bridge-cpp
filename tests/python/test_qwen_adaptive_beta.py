"""Model-free integration checks for the adaptive global-beta campaign."""

import importlib.util
import json
import sys
import tempfile
import unittest
from contextlib import contextmanager
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[2]
RESEARCH = ROOT / "docs/cmp50hx-research"


def load_script(name):
    source = ROOT / "scripts" / (name + ".py")
    spec = importlib.util.spec_from_file_location(name, source)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


with patch.dict(sys.modules, {"qwen_beta_search": load_script("qwen_beta_search")}):
    adaptive = load_script("qwen_adaptive_beta")


class Fixture:
    """Track model scopes and synthesize only metadata, without Torch or audio."""

    def __init__(
        self, *, cell_seconds=10, mismatch=None, changed_repeat=None,
        short_case="ru-yes-64"
    ):
        self.seconds = 0
        self.cell_seconds = cell_seconds
        self.beta = None
        self.mismatch = mismatch
        self.changed_repeat = changed_repeat
        self.short_case = short_case
        self.entries = []
        self.restores = []
        self.generated = []
        self.verified = []

    def monotonic(self):
        return self.seconds

    @contextmanager
    def selective(self, *, default):
        assert self.beta is None
        self.beta = default
        self.entries.append(default)
        try:
            yield
        finally:
            self.restores.append(self.beta)
            self.beta = None

    def verify_weight_state(self, pilot, config, identities, *, target_digests):
        beta = self.beta
        assert beta is not None and beta == config["default"]
        assert pilot is self and identities == {"fixture": True}
        assert config["layer_strengths"] == {}
        assert config["active_target_count"] == 196
        repeat = beta in self.verified
        self.verified.append(beta)
        # A pair of otherwise distinct nominal strengths has identical
        # realized coordinates in this fixture.
        realized = 45 if beta in (0.44, 0.45) else int(round(beta * 100))
        target_digests.update({f"target_{i}": f"{realized:064x}" for i in range(196)})
        if repeat and beta == self.changed_repeat:
            target_digests["target_0"] = "f" * 64
        return {"active_targets": 196}

    @staticmethod
    def artifact(path):
        # The runner needs only the trace/WAV identity interface. The listening
        # packer exercises on-disk WAV integrity in its own fixture.
        return {"path": str(path), "sha256": "1" * 64, "bytes": 100}

    def trajectory(self, tts, prompt, case, generation, path, *, observed, compact):
        assert tts == "tts" and prompt == "aligned" and generation == {"same": True}
        assert observed and compact and self.beta is not None
        case_id = adaptive.case_id(case)
        self.generated.append((self.beta, case_id, path.parent.name))
        self.seconds += self.cell_seconds
        short = self.beta == 0.40 and case_id == self.short_case
        n = 4 if short else 10

        class PCM:
            size = n * 1920

            def __abs__(self):
                return self

            @staticmethod
            def max():
                return 0.18

        class Codes:
            ndim = 2
            shape = (n, 16)

            def __len__(self):
                return n

        return {
            "inputs": [
                {
                    "cache_length_before": 0,
                    "prefill": "mismatch"
                    if (self.beta, case_id) == self.mismatch
                    else case_id,
                }
            ],
            "logits": [0.0] * (n + 1),
            "effective": [0.0] * (n + 1),
            "codes": Codes(),
            "pcm": PCM(),
            "receipt": {
                "stop": {
                    "token_frame_alignment": "verified",
                    "code_groups": 16,
                    "observation_enabled": True,
                    "complete_audio_frames": n,
                    "stop_reason": "EOS",
                }
            },
        }


class AdaptiveCampaignTests(unittest.TestCase):
    def setUp(self):
        area = ROOT / ".tmp"
        area.mkdir(exist_ok=True)
        self.out = (
            Path(self.enterContext(tempfile.TemporaryDirectory(dir=area))) / "run"
        )
        self.plan = json.loads(
            (RESEARCH / "astra-adaptive-beta-window1-plan-20261206.json").read_text(
                encoding="utf-8"
            )
        )

    def run_fixture(self, fixture, deadline):
        with patch.object(adaptive, "time", fixture):
            return adaptive.run_campaign(
                tts="tts",
                pilot=fixture,
                runner=fixture,
                legacy=fixture,
                prompt="aligned",
                generation={"same": True},
                identities={"fixture": True},
                plan=self.plan,
                output=self.out,
                deadline=deadline,
            )

    def journal(self):
        return json.loads((self.out / "progress.json").read_text(encoding="utf-8"))

    def test_exact_frozen_plan_cases_and_ref_hash(self):
        phases = adaptive.load_cases(self.plan)
        self.assertEqual(len(phases["screen"]), 8)
        self.assertEqual(len(phases["quality"]), 8)
        ids = {p: {adaptive.case_id(row) for row in rows} for p, rows in phases.items()}
        self.assertEqual(
            ids["screen"] & ids["quality"],
            {"ru-no-64", "ru-ladno-2027", "en-all-right-65"},
        )
        transcript = (
            RESEARCH / "lora-strength-pilot-reference-20261130.txt"
        ).read_bytes()
        adaptive.validate_transcript(self.plan, transcript.decode("utf-8"))
        with self.assertRaisesRegex(ValueError, "transcript"):
            adaptive.validate_transcript(self.plan, transcript.rstrip().decode("utf-8"))
        with self.assertRaisesRegex(ValueError, "digest"):
            adaptive.load_cases({**self.plan, "development_manifest_sha256": "0" * 64})

    def test_complete_nonmonotone_campaign_reuses_only_matched_screen_rows(self):
        f = Fixture()
        result = self.run_fixture(f, 1500)
        self.assertEqual(result["status"], "screen_complete")
        observed = result["point_status"]
        self.assertEqual(list(observed)[:4], list(adaptive.COARSE))
        self.assertEqual(
            [observed[b] for b in adaptive.COARSE],
            ["clear", "suspect", "clear", "clear"],
        )
        self.assertEqual(len(observed), self.plan["adaptive"]["max_points"])
        self.assertIn("0.44", observed)
        self.assertEqual(result["quality_betas_completed"], ["0.35", "0.50", "0.49"])
        self.assertEqual(
            result["quality_betas_planned"], result["quality_betas_completed"]
        )
        self.assertEqual(f.entries, f.restores)
        self.assertIsNone(f.beta)
        self.assertTrue(
            all(
                len(item["target_sha256"]) == 196 for item in result["weights"].values()
            )
        )
        self.assertIn(
            {
                "left": "0.44",
                "right": "0.45",
                "changed_targets": 0,
                "identical_target_bytes": True,
            },
            result["weight_neighbors"],
        )
        self.assertTrue(
            any(item["changed_targets"] for item in result["weight_neighbors"])
        )
        for beta in result["quality_betas_completed"]:
            rows = [
                x
                for x in result["rows"]
                if x["phase"] == "quality" and x["beta"] == beta
            ]
            self.assertEqual(len(rows), 8)
            reused = [x for x in rows if x["source"] == "same_run_screen"]
            self.assertEqual(
                {adaptive.case_id(x["case"]) for x in reused},
                {"ru-no-64", "ru-ladno-2027", "en-all-right-65"},
            )
            for row in reused:
                screen = next(
                    x
                    for x in result["rows"]
                    if x["phase"] == "screen"
                    and x["beta"] == beta
                    and x["case"] == row["case"]
                )
                self.assertEqual(row["wav"], screen["wav"])
                self.assertEqual(row["trace"], screen["trace"])
        self.assertEqual(result, self.journal())
        self.assertFalse((self.out / "progress.json.tmp").exists())

    def test_deadline_keeps_only_completed_rows_and_restores_base(self):
        f = Fixture(cell_seconds=80)
        result = self.run_fixture(f, 150)
        self.assertEqual(result["status"], "qualified_partial")
        self.assertEqual(result["point_status"], {"0.35": "incomplete"})
        self.assertEqual(len(result["rows"]), 2)
        self.assertTrue(all(row["status"] == "completed" for row in result["rows"]))
        self.assertEqual(result["quality_betas_completed"], [])
        self.assertEqual(f.entries, f.restores)
        self.assertIsNone(f.beta)
        self.assertEqual(result, self.journal())

    def test_changed_prefill_stops_and_keeps_already_published_rows(self):
        f = Fixture(mismatch=(0.40, "ru-yes-64"))
        with self.assertRaisesRegex(ValueError, "matched source prefill differs"):
            self.run_fixture(f, 1500)
        self.assertEqual(f.entries, [0.35, 0.40])
        self.assertEqual(f.entries, f.restores)
        self.assertIsNone(f.beta)
        result = self.journal()
        self.assertEqual(
            result["point_status"], {"0.35": "clear", "0.40": "incomplete"}
        )
        self.assertEqual(len(result["rows"]), 8)
        self.assertTrue(all(row["beta"] == "0.35" for row in result["rows"]))

    def test_changed_realized_weight_on_revisit_rejects_quality(self):
        f = Fixture(changed_repeat=0.35)
        with self.assertRaisesRegex(ValueError, "exact global-beta weight binding"):
            self.run_fixture(f, 1500)
        self.assertEqual(f.entries, f.restores)
        self.assertIsNone(f.beta)
        self.assertEqual(self.journal()["quality_betas_completed"], [])

    def test_diagnostics_are_flags_not_semantic_acceptance(self):
        stop = {
            "token_frame_alignment": "verified",
            "code_groups": 16,
            "observation_enabled": True,
            "complete_audio_frames": 4,
            "stop_reason": "EOS",
        }
        short = adaptive.assess(stop, frames=4, samples=640, peak=0.2, short=True)
        self.assertEqual(short["flags"], ["short_eos_history"])
        long = adaptive.assess(stop, frames=4, samples=640, peak=0.2, short=False)
        self.assertEqual(long["status"], "clear")
        self.assertEqual(long["speech_quality"], "not_assessed")
        cap = adaptive.assess(
            {**stop, "stop_reason": "MAX_TOKENS"},
            frames=4,
            samples=640,
            peak=1.0,
            short=True,
        )
        self.assertEqual(cap["flags"], ["max_tokens", "pcm_at_or_over_full_scale"])
        with self.assertRaisesRegex(ValueError, "PCM/Talker"):
            adaptive.assess(stop, frames=3, samples=640, peak=0.2, short=True)


if __name__ == "__main__":
    unittest.main()
