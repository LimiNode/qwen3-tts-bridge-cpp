"""Model-free invariants for the frozen b048 native development comparison."""

from __future__ import annotations

import hashlib
import json
import unittest
from pathlib import Path


class NativeBeta048ProtocolTests(unittest.TestCase):
    def test_control_and_paired_scope_are_frozen(self) -> None:
        root = Path(__file__).parents[2]
        manifest = root / "docs/acceptance/native-ru-stress-b048-development.json"
        plan = json.loads(manifest.read_bytes())
        payload = json.dumps(plan, sort_keys=True, separators=(",", ":")).encode()
        self.assertEqual(
            hashlib.sha256(payload).hexdigest(),
            "b87c9b19a4bcd390742b3d2f48d5c669cb099703d1b23cbd3cc414fb95052f80",
        )
        package = json.loads((root / "config/native-package.example.json").read_bytes())
        control = package["model_profiles"]["ru-stress"]["model_download"]
        self.assertEqual(plan["control"]["talker_sha256"], control["talker_sha256"])
        self.assertEqual(plan["codec_sha256"], control["codec_sha256"])
        dev = plan["development"]
        seeds = set(plan["development_seeds"])
        self.assertEqual(len(dev), 12)
        self.assertEqual(len({case["text"] for case in dev}), 12)
        self.assertEqual(len({(case["id"], n) for case in dev for n in seeds}), 24)
        regressions = plan["regressions"]
        repeats = {(case["id"], n) for case in regressions for n in case["seeds"]}
        self.assertEqual(len(repeats), 17)
        self.assertTrue(seeds.isdisjoint(n for _, n in repeats))
        self.assertTrue(
            {case["text"] for case in dev}.isdisjoint(
                case["text"] for case in regressions
            )
        )

    def test_b048_profile_matches_frozen_weights(self) -> None:
        root = Path(__file__).parents[2]
        package = json.loads((root / "config/native-package.example.json").read_bytes())
        report = root / "docs/reports/native-ru-stress-b048-cpu-20261228.json"
        build = json.loads(report.read_bytes())
        profile = package["model_profiles"]["ru-stress-b048"]
        self.assertTrue(profile["experimental"])
        self.assertEqual(profile["text_render_capability"], "explicit_combining_stress")
        self.assertEqual(
            profile["model_download"],
            {
                "talker_sha256": build["model_revision"].split("sha256:")[1],
                "codec_sha256": build["runtime_revision"]["codec_sha256"],
            },
        )

    def test_precision_pairs_match_original_native_capture(self) -> None:
        docs = Path(__file__).parents[2] / "docs"
        manifest = docs / "acceptance/native-ru-stress-b048-precision.json"
        plan = json.loads(manifest.read_bytes())
        payload = json.dumps(plan, sort_keys=True, separators=(",", ":")).encode()
        self.assertEqual(
            hashlib.sha256(payload).hexdigest(),
            "0e7c622d5bdfbe00d7a6e9f49d994712f300bcb839cf82064cb70f011dbc055c",
        )
        reports = docs / "reports"
        prior = json.loads((reports / f"{plan['prior_receipt']}.json").read_bytes())
        build = json.loads(
            (reports / "native-ru-stress-b048-cpu-20261228.json").read_bytes()
        )
        q8, f32 = plan["arm_order"]
        self.assertTrue(prior["model_revision"].endswith(plan["talker_sha256"][q8]))
        self.assertEqual(
            build["runtime_revision"]["talker_f32_sha256"], plan["talker_sha256"][f32]
        )
        for field in ("codec_sha256", "worker_sha256", "runtime_manifest_sha256"):
            self.assertEqual(prior["runtime_revision"][field], plan[field])
        selected = [k for s in plan["sessions"] for k in s["rows"][:4]]
        self.assertCountEqual(selected, plan["comparison"])
        self.assertCountEqual(selected, plan["q8_expected_frames"].keys())
        self.assertEqual(plan["comparison"][:2], ["R01", "D04"])
        files = {a["path"]: a for a in prior["artifacts"]}
        root = prior["artifact_root"] + "/takes"
        for name in ("plan", "matrix"):
            self.assertEqual(
                files[f"{root}/{name}.json"]["sha256"],
                plan[f"prior_{name}_file_sha256"],
            )
        for key in selected:
            group = {"D": "development", "R": "regression"}[key[0]]
            original = files[f"{root}/{group}/{q8}/{key[1:]}.wav"]
            # The frozen writer emits 44 header bytes and 1,920 mono s16 samples/frame.
            self.assertEqual(
                original["bytes"], 44 + 3840 * plan["q8_expected_frames"][key]
            )
