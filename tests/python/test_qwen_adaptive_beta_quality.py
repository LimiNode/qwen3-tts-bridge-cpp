"""Model-free coverage for archived controls and interior-beta execution."""

import hashlib
import json
import sys
import tempfile
import unittest
import wave
from pathlib import Path
from unittest.mock import patch

from test_qwen_adaptive_beta import RESEARCH, ROOT, Fixture, adaptive, load_script

with patch.dict(sys.modules, {"qwen_adaptive_beta": adaptive}):
    quality = load_script("qwen_adaptive_beta_quality")


def write_json(path, value):
    path.write_text(json.dumps(value), encoding="utf-8")


def artifact(path):
    return {
        "path": str(path), "sha256": quality._sha256(path),
        "bytes": path.stat().st_size,
    }


class FixtureWeights(Fixture):
    def verify_weight_state(self, pilot, config, identities, *, target_digests):
        assert identities == {"base": {"fixture": True}}
        return super().verify_weight_state(
            pilot, config, {"fixture": True}, target_digests=target_digests
        )


class QualityFollowupTests(unittest.TestCase):
    def setUp(self):
        area = ROOT / ".tmp"
        area.mkdir(exist_ok=True)
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory(dir=area)))
        self.out = self.root / "followup"
        self.baseline = self.root / ".tmp/base-acceptance/archive/campaign"
        self.baseline.mkdir(parents=True)
        self.plan = json.loads(
            (RESEARCH / "astra-adaptive-beta-window1-plan-20261206.json").read_bytes()
        )
        self.frozen = adaptive.load_cases(self.plan)
        self.identities = {"base": {"fixture": True}}
        self.transcript = "Fixture transcript\n"
        ref = self.baseline / "reference.wav"
        ref.write_bytes(b"fixture reference")
        self.plan["adaptive"]["reference_sha256"] = quality._sha256(ref)
        self.plan["adaptive"]["reference_text_sha256"] = (
            hashlib.sha256(self.transcript.encode("utf-8")).hexdigest()
        )
        self.archive_path = self.baseline / "results.json"
        self.archive = {
            "status": quality._OUTER_COMPLETE,
            "base_restored": True,
            "baseline_before_adaptive_exact": True,
            "baseline_after_restore_exact": True,
            "initial_state": {"exact": True},
            "final_state": {"exact": True},
            "checkpoint_writes": False,
            "development_manifest": {
                "sha256": self.plan["development_manifest_sha256"],
            },
            "reference": artifact(ref),
            "reference_text": self.transcript,
            "previous_results": [
                {"sha256": self.plan[key]}
                for key in ("stage1_results_sha256", "history_results_sha256")
            ],
            "scripts": [
                artifact(ROOT / "scripts" / name) for name in quality._MATCHED_SOURCES
            ],
            "adaptive_beta": {
                "quality_case_ids": [
                    adaptive.case_id(c) for c in self.frozen["quality"]
                ],
                "quality_betas_completed": list(quality.CONTROL_BETAS),
                "rows": [],
                "weights": {},
            },
        }
        write_json(self.baseline / "base-identity.json", self.identities["base"])
        for beta in quality.CONTROL_BETAS:
            for case in self.frozen["quality"]:
                key = adaptive.case_id(case)
                cell = self.baseline / beta / key
                cell.mkdir(parents=True)
                wav = cell / "audio.wav"
                with wave.open(str(wav), "wb") as stream:
                    stream.setnchannels(1)
                    stream.setsampwidth(2)
                    stream.setframerate(24_000)
                    stream.writeframes(b"\x00\x01")
                trace = cell / "trace.json"
                write_json(trace, {
                    "case": case, "replay": None,
                    "stop": {
                        "token_frame_alignment": "verified",
                        "code_groups": 16,
                        "observation_enabled": True,
                    },
                    "inputs": [{"cache_length_before": 0, "prefill": key}],
                    "sample_rate": 24_000, "samples": 1,
                    "artifacts": [artifact(wav)],
                })
                self.archive["adaptive_beta"]["rows"].append({
                    "phase": "quality", "beta": beta, "case": case,
                    "status": "completed", "source": "generated",
                    "wav": artifact(wav), "trace": artifact(trace),
                })
        self.plan["quality_followup"] = {
            "stage": "interior",
            "betas": list(quality.STAGES["interior"]),
            "baseline_results": self.archive_path.relative_to(self.root).as_posix(),
            "baseline_results_sha256": "",
        }
        self.bind_archive()

    def bind_archive(self):
        write_json(self.archive_path, self.archive)
        self.plan["quality_followup"]["baseline_results_sha256"] = (
            quality._sha256(self.archive_path)
        )

    def run_fixture(self, fixture, deadline):
        with patch.object(quality, "time", fixture):
            return quality.run_campaign(
                root=self.root, tts="tts", pilot=fixture,
                runner=fixture, legacy=fixture,
                prompt="aligned", generation={"same": True}, identities=self.identities,
                plan=self.plan, output=self.out, deadline=deadline,
            )

    def test_matched_controls_reused_and_only_new_strengths_are_generated(self):
        for stage, betas in quality.STAGES.items():
            with self.subTest(stage=stage):
                self.out = self.root / stage
                self.plan["quality_followup"].update(stage=stage, betas=list(betas))
                fixture = FixtureWeights()
                result = self.run_fixture(fixture, deadline=1500)
                self.assertEqual(result["status"], "quality_complete")
                self.assertEqual(fixture.entries, [float(beta) for beta in betas])
                self.assertEqual(fixture.restores, fixture.entries)
                self.assertEqual(len(fixture.generated), 8 * len(betas))
                self.assertEqual(
                    result["quality_betas_completed"], [*quality.CONTROL_BETAS, *betas]
                )
                self.assertEqual(len(result["rows"]), 8 * (2 + len(betas)))
                archived = result["rows"][:16]
                self.assertTrue(
                    all(r["source"] == "archived_control" for r in archived)
                )
                self.assertEqual(
                    [r["wav"] for r in archived],
                    [r["wav"] for r in self.archive["adaptive_beta"]["rows"]],
                )

    def test_tampered_archived_wav_stops_before_entering_a_weight_scope(self):
        row = self.archive["adaptive_beta"]["rows"][0]
        Path(row["wav"]["path"]).write_bytes(b"not the frozen WAV")
        fixture = FixtureWeights()
        with self.assertRaisesRegex(ValueError, "baseline artifact identity failed"):
            self.run_fixture(fixture, deadline=1500)
        self.assertEqual(fixture.entries, [])
        self.assertFalse(self.out.exists())

    def test_new_prefill_mismatch_is_rejected_and_scoped_weights_restore(self):
        key = adaptive.case_id(self.frozen["quality"][0])
        fixture = FixtureWeights(mismatch=(0.40, key))
        with self.assertRaisesRegex(ValueError, "matched source prefill differs"):
            self.run_fixture(fixture, deadline=1500)
        self.assertEqual(fixture.entries, [0.40])
        self.assertEqual(fixture.restores, fixture.entries)

    def test_deadline_preserves_rows_without_completing_a_partial_point(self):
        fixture = FixtureWeights(cell_seconds=100)
        result = self.run_fixture(fixture, deadline=255)
        self.assertEqual(result["status"], "quality_partial")
        self.assertEqual(result["quality_betas_completed"], list(quality.CONTROL_BETAS))
        self.assertEqual(len(result["rows"]), 19)
        self.assertEqual(fixture.entries, [0.40])
        self.assertEqual(fixture.restores, fixture.entries)
