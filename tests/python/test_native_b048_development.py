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
