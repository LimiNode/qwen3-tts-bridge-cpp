"""Verify offline evidence bindings, phase selection and blind ordering."""

import hashlib
import importlib.util
import json
import struct
import tempfile
import unittest
import wave
from pathlib import Path

source = Path(__file__).resolve().parents[2] / "scripts/pack-qwen-adaptive-beta.py"
spec = importlib.util.spec_from_file_location("pack_qwen_adaptive_beta", source)
assert spec is not None and spec.loader is not None
packer = importlib.util.module_from_spec(spec)
spec.loader.exec_module(packer)


def artifact(path: Path) -> dict:
    data = path.read_bytes()
    return {
        "path": str(path),
        "bytes": len(data),
        "sha256": hashlib.sha256(data).hexdigest(),
    }


def read(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))


def write(path: Path, data: dict) -> None:
    path.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")


def wav(path: Path, values: tuple) -> None:
    with wave.open(str(path), "wb") as stream:
        stream.setnchannels(1)
        stream.setsampwidth(2)
        stream.setframerate(24_000)
        stream.writeframes(struct.pack(f"<{len(values)}h", *values))


class PacketTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        self.run_dir = self.root / ".tmp" / "base-acceptance" / "test"
        self.results = self.run_dir / "campaign" / "results.json"
        self.results.parent.mkdir(parents=True)
        self.reference = self.run_dir / "reference.wav"
        wav(self.reference, (20, 200, -100))
        self.output = self.run_dir / "listening-blind"
        self.result = {
            "status": "incomplete_adaptive_beta_screen",
            "base_restored": True,
            "baseline_after_restore_exact": True,
            "reference": artifact(self.reference),
            "adaptive_beta": {
                "status": "qualified_partial",
                "quality_betas_completed": [],
                "rows": [],
            },
        }

    def add(
        self,
        phase: str,
        beta: str,
        name: str,
        seed: int,
        *,
        values: tuple = (10, 100, -20),
        suspect: bool = False,
    ) -> dict:
        dest = (
            self.results.parent / "adaptive_beta_quality"
            / f"{phase}-beta-{beta}" / f"{name}-{seed}"
        )
        dest.mkdir(parents=True)
        audio, trace = dest / "audio.wav", dest / "trace.json"
        wav(audio, values)
        case = {
            "name": name,
            "text": "Он произнёс слово му́ка." if name == "ru-muka" else "Нет.",
            "seed": seed,
            "language": "Russian",
            "max_new_tokens": 128,
        }
        write(
            trace,
            {
                "case": case,
                "sample_rate": 24_000,
                "samples": len(values),
                "inputs": [{"cache_length_before": 0, "inputs_embeds": name}],
                "stop": {"token_frame_alignment": "verified", "stop_reason": "EOS"},
                "replay": None,
                "artifacts": [artifact(audio)],
            },
        )
        row = {
            "phase": phase,
            "beta": beta,
            "case": case,
            "trace": artifact(trace),
            "wav": artifact(audio),
            "source": "generated",
            "assessment": {
                "status": "suspect" if suspect else "clear",
                "flags": ["zero_pcm"] if suspect else [],
            },
            "status": "completed",
        }
        self.result["adaptive_beta"]["rows"].append(row)
        return row

    def run_pack(self, **kwargs) -> dict:
        write(self.results, self.result)
        return read(packer.pack(self.root, self.results, self.output, **kwargs))

    def test_partial_exact_restore_packs_same_seed_and_keeps_flags_only_in_key(self):
        anchor = self.add("screen", "0.35", "ru-muka", 64)
        candidate = self.add("screen", "0.45", "ru-muka", 64, values=(), suspect=True)
        self.add("screen", "0.45", "ru-muka", 72)
        self.result["adaptive_beta"]["rows"].append(
            {
                "phase": "screen",
                "beta": "0.50",
                "status": "incomplete",
            }
        )
        key = self.run_pack()
        self.assertEqual(key["phase"], "screen")
        self.assertEqual(len(key["tracks"]), 2)
        expected = {"0.35": anchor, "0.45": candidate}
        for item in key["tracks"]:
            row = expected[item["beta"]]
            self.assertEqual(item["case"], row["case"])
            self.assertEqual(item["mechanical_assessment"], row["assessment"])
            self.assertEqual(item["human_listening"], "not_assessed")
            self.assertEqual(
                (self.output / item["track"]).read_bytes(),
                Path(row["wav"]["path"]).read_bytes(),
            )
        self.assertEqual(
            {p.name for p in self.output.iterdir()},
            {"00-reference.wav", "01.wav", "02.wav", "index.json"},
        )
        index = (self.output / "index.json").read_text(encoding="utf-8")
        for secret in ("0.35", "0.45", "suspect", "zero_pcm", "sha256"):
            self.assertNotIn(secret, index)
        self.assertEqual(
            read(self.output / "index.json")["pairs"][0]["tracks"], ["01.wav", "02.wav"]
        )

    def test_quality_requires_completed_matched_suites_in_auto(self):
        for phase in ("screen", "quality"):
            for beta in ("0.35", "0.40"):
                self.add(phase, beta, "ru-muka", 64)
        self.add("quality", "0.35", "ru-other", 64)
        flags = self.result["adaptive_beta"]["quality_betas_completed"]
        flags.extend(["0.35", "0.40"])
        self.result["adaptive_beta"]["quality_case_ids"] = ["ru-muka-64", "ru-other-64"]
        self.assertEqual(self.run_pack()["phase"], "screen")
        self.output = self.run_dir / "quality-partial"
        self.assertEqual(self.run_pack(phase="quality")["phase"], "quality")
        self.add("quality", "0.40", "ru-other", 64)
        self.output = self.run_dir / "quality-default"
        key = self.run_pack()
        self.assertEqual(key["phase"], "quality")
        self.assertEqual(len(key["tracks"]), 4)

    def test_shuffle_reproducible_independent_of_runner_row_order(self):
        for beta in ("0.35", "0.40", "0.45"):
            for seed in (64, 72):
                self.add("screen", beta, "ru-muka", seed)
        first = self.run_pack(seed=73)
        self.result["adaptive_beta"]["rows"].reverse()
        self.output = self.run_dir / "listening-repeat"
        second = self.run_pack(seed=73)
        keys = ("track", "beta", "case_id")
        self.assertEqual(
            [tuple(r[k] for k in keys) for r in first["tracks"]],
            [tuple(r[k] for k in keys) for r in second["tracks"]],
        )
        for i in range(0, len(first["tracks"]), 2):
            left, right = first["tracks"][i : i + 2]
            self.assertEqual(left["case_id"], right["case_id"])
            self.assertIn("0.35", (left["beta"], right["beta"]))

    def test_failure_or_unproven_restore_blocks_pack(self):
        for beta in ("0.35", "0.45"):
            self.add("screen", beta, "ru-muka", 64)
        for changes in (
            {"status": "failed"},
            {"base_restored": False},
            {"baseline_after_restore_exact": False},
        ):
            with self.subTest(changes=changes):
                write(self.results, {**self.result, **changes})
                with self.assertRaisesRegex(ValueError, "exact Base restoration"):
                    packer.pack(self.root, self.results, self.output)
                self.assertFalse(self.output.exists())

    def test_pairs_with_one_phrase_stay_together(self):
        for beta in ("0.35", "0.40", "0.45"):
            for name in ("ru-muka", "ru-other"):
                for seed in (64, 72):
                    self.add("screen", beta, name, seed)
        key = self.run_pack()
        phrases = [item["case"]["name"] for item in key["tracks"][::2]]
        self.assertEqual(len(phrases), 8)
        neighbors = zip(phrases, phrases[1:], strict=False)
        self.assertEqual(sum(a != b for a, b in neighbors), 1)

    def test_source_mutation_and_prefill_mismatch_rejected_before_copy(self):
        self.add("screen", "0.35", "ru-muka", 64)
        row = self.add("screen", "0.45", "ru-muka", 64)
        trace = Path(row["trace"]["path"])
        original = read(trace)
        changed = {
            **original,
            "inputs": [{"cache_length_before": 0, "inputs_embeds": "different"}],
        }
        write(trace, changed)
        with self.assertRaisesRegex(ValueError, "SHA-256 changed"):
            self.run_pack()
        row["trace"] = artifact(trace)
        with self.assertRaisesRegex(ValueError, "unpaired prefill"):
            self.run_pack()
        self.assertFalse(self.output.exists())

    def followup(self, *, status: str = "quality_complete") -> dict:
        nested = self.result.pop("adaptive_beta")
        for row in nested["rows"]:
            if row["beta"] in {"0.35", "0.49"}:
                row["source"] = "archived_control"
        nested.update(
            status=status,
            quality_betas_planned=["0.40", "0.45"],
            quality_betas_completed=["0.35", "0.49", "0.40"],
            quality_case_ids=["ru-muka-64", "ru-other-72"],
        )
        self.result.update(
            status="completed_hybrid_lora_campaign_not_speech_acceptance",
            baseline_before_adaptive_exact=True,
            adaptive_beta_quality=nested,
        )
        return nested

    def test_quality_followup_blinds_once_per_case_and_excludes_partial_beta(self):
        rows = {}
        for beta in ("0.35", "0.40", "0.49"):
            for name, seed in (("ru-muka", 64), ("ru-other", 72)):
                rows[beta, name] = self.add("quality", beta, name, seed)
        self.add("quality", "0.45", "ru-other", 72)
        self.followup(status="quality_partial")
        key = self.run_pack(seed=20261211)
        self.assertEqual(key["phase"], "quality")
        for group_no in (1, 2):
            members = [r for r in key["tracks"] if r["group"] == group_no]
            self.assertEqual({r["beta"] for r in members}, {"0.35", "0.40", "0.49"})
            self.assertEqual(len({r["case_id"] for r in members}), 1)
            for item in members:
                row = rows[item["beta"], item["case"]["name"]]
                self.assertEqual(
                    (self.output / item["track"]).read_bytes(),
                    Path(row["wav"]["path"]).read_bytes(),
                )
                self.assertEqual(item["source"]["sha256"], row["wav"]["sha256"])
                self.assertEqual(item["human_listening"], "not_assessed")
        public = read(self.output / "index.json")
        self.assertEqual([len(g["tracks"]) for g in public["groups"]], [3, 3])
        self.assertEqual(
            (self.output / "00-reference.wav").read_bytes(),
            self.reference.read_bytes(),
        )
        self.assertEqual(len(list(self.output.glob("*.wav"))), 7)
        for secret in ("beta", "sha256", "0.49", "archived_control"):
            self.assertNotIn(secret, json.dumps(public))

    def test_quality_followup_rejects_missing_case_in_complete_suite(self):
        for beta in ("0.35", "0.40", "0.49"):
            self.add("quality", beta, "ru-muka", 64)
        nested = self.followup(status="quality_partial")
        with self.assertRaisesRegex(ValueError, "exact quality corpus"):
            self.run_pack()
        nested["quality_betas_completed"] = ["0.35", "0.49"]
        with self.assertRaisesRegex(ValueError, "new suite"):
            self.run_pack()
        self.assertFalse(self.output.exists())

    def test_quality_followup_requires_pre_campaign_base_control(self):
        self.followup(status="quality_partial")
        self.result["baseline_before_adaptive_exact"] = False
        with self.assertRaisesRegex(ValueError, "exact Base restoration"):
            self.run_pack()
        self.assertFalse(self.output.exists())

    def test_shortlist_blinds_twenty_fresh_pairs_and_rejects_partial_or_reused(self):
        labels = ["0.40", "0.49"]
        keys = []
        for i in range(10):
            for seed in (83, 97):
                name = f"ru-{i}"
                keys.append(f"{name}-{seed}")
                for beta in labels:
                    self.add("quality", beta, name, seed)
        nested = self.result.pop("adaptive_beta")
        nested.update(
            stage="shortlist",
            status="quality_partial",
            quality_betas_planned=labels,
            quality_betas_completed=labels,
            quality_case_ids=keys,
        )
        self.result.update(
            status="completed_hybrid_lora_campaign_not_speech_acceptance",
            baseline_before_adaptive_exact=True,
            adaptive_beta_quality=nested,
        )
        with self.assertRaisesRegex(ValueError, "complete fresh suites"):
            self.run_pack()
        nested["status"] = "quality_complete"
        row = nested["rows"][-1]
        row["source"] = "archived_control"
        with self.assertRaisesRegex(ValueError, "row source"):
            self.run_pack()
        row["source"] = "generated"
        other = nested["rows"][-2]
        for field in ("wav", "trace"):
            row[field], other[field] = other[field], row[field]
        with self.assertRaisesRegex(ValueError, "outside its fresh case"):
            self.run_pack()
        for field in ("wav", "trace"):
            row[field], other[field] = other[field], row[field]
        self.assertFalse(self.output.exists())
        key = self.run_pack(seed=20261220)
        self.assertEqual(len(key["tracks"]), 40)
        self.assertEqual({r["case_id"] for r in key["tracks"]}, set(keys))
        for pair in range(1, 21):
            a, b = [r for r in key["tracks"] if r["group"] == pair]
            self.assertEqual(a["case"], b["case"])
            self.assertEqual({a["beta"], b["beta"]}, set(labels))
        public = read(self.output / "index.json")
        self.assertEqual(len(public["groups"]), 20)
        for secret in ("beta", "0.40", "0.49", "seed", "sha256"):
            self.assertNotIn(secret, json.dumps(public))
