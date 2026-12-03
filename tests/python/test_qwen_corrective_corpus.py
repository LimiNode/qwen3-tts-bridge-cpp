"""Model-free corrective-LoRA data provenance and split regressions."""

import hashlib
import json
import runpy
import tempfile
import unittest
import wave
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
LAB = runpy.run_path(str(ROOT / "scripts/qwen_corrective_corpus.py"))


class CorpusTests(unittest.TestCase):
    def setUp(self):
        area = ROOT / ".tmp"
        area.mkdir(exist_ok=True)
        self.dir = Path(self.enterContext(tempfile.TemporaryDirectory(dir=area)))

    def asset(self, name, sample):
        path = self.dir / (name + ".wav")
        with wave.open(str(path), "wb") as stream:
            stream.setparams((1, 2, 24000, 0, "NONE", "not compressed"))
            stream.writeframes(sample.to_bytes(2, "little") * 320)
        return {
            "path": path.name,
            "sha256": hashlib.sha256(path.read_bytes()).hexdigest(),
        }

    def row(self, split, i):
        texts = (
            ("Я слышал орга́н.", "Я слышал о́рган.", "Это первый референс."),
            (
                "На полке стояли три кру́жки.",
                "На полке стояли три кружки́.",
                "А это второй.",
            ),
            ("На столе лежали и́рисы.", "На столе лежали ири́сы.", "Третий референс."),
        )
        text, wrong, ref = texts[i]
        return {
            "id": f"case-{i}",
            "split": split,
            "purpose": "stress",
            "origin": "real",
            "text": text,
            "wrong_text": wrong,
            "ref_text": ref,
            "voice_id": f"voice-{i}",
            "audio": self.asset(f"target-{i}", 2 * i + 1),
            "reference": self.asset(f"reference-{i}", 2 * i + 2),
            "group": {"source_work": f"session-{i}", "text_family": f"family-{i}"},
            "rights": {
                "source_url": "fixture",
                "source_revision": "fixture-v1",
                "source_item_id": f"target-{i}",
                "reference_item_id": f"reference-{i}",
                "license": "fixture-only",
                "attribution": "fixture",
                "reviewer": "test",
                "training_use": "verified",
                "voice_use": "verified",
            },
            "review": {
                "observer": "test",
                "text_alignment": "pass",
                "stress": "pass",
                "final_tail": "pass",
                "reference_alignment": "pass",
                "same_speaker": "pass",
            },
        }

    def write(self, row):
        path = self.dir / (row["split"] + ".json")
        path.write_text(
            json.dumps({"schema_version": 1, "examples": [row]}, ensure_ascii=False),
            encoding="utf-8",
        )
        return path

    def test_hash_and_compiler_split_binding(self):
        row = self.row("train", 0)
        manifest = self.write(row)
        validate = LAB["validate_manifest"]
        self.assertEqual(validate(manifest, expected_split="train")["examples"], [row])
        with self.assertRaisesRegex(ValueError, "cohort/purpose"):
            validate(manifest, expected_split="held_out")
        row["audio"]["sha256"] = "0" * 64
        with self.assertRaisesRegex(ValueError, "hash mismatch"):
            validate(self.write(row))

    def test_human_rights_tail_and_counterfactual_are_admission_gates(self):
        row = self.row("train", 0)
        validate = LAB["validate_manifest"]
        for field in ("voice_use", "training_use"):
            row["rights"][field] = "pending"
            with self.assertRaisesRegex(ValueError, "rights"):
                validate(self.write(row))
            row["rights"][field] = "verified"
        row["review"]["final_tail"] = "fail"
        with self.assertRaisesRegex(ValueError, "final_tail"):
            validate(self.write(row))
        row["review"]["final_tail"] = "pass"
        row["wrong_text"] = "Я слы́шал орган."
        with self.assertRaisesRegex(ValueError, "same word"):
            validate(self.write(row))
        row["wrong_text"] = "Я слышал о́рган."
        row["origin"] = "synthetic"
        with self.assertRaisesRegex(ValueError, "synthetic"):
            validate(self.write(row))

    def test_holdout_rejects_repeated_content_and_different_seed_of_old_text(self):
        rows = [
            self.row(split, i)
            for i, split in enumerate(("train", "development", "held_out"))
        ]
        paths = [self.write(row) for row in rows]
        validate = LAB["validate_cohorts"]
        self.assertEqual(
            validate(paths, []), {"train": 1, "development": 1, "held_out": 1}
        )
        previous = self.dir / "previous.json"
        previous.write_text(
            json.dumps(
                {"discovery_cases": [{"seed": 42, "text": "На столе лежали ирисы!"}]}
            ),
            encoding="utf-8",
        )
        with self.assertRaisesRegex(ValueError, "historical"):
            validate(paths, [previous])
        rows[-1]["reference"] = rows[0]["audio"]
        self.write(rows[-1])
        with self.assertRaisesRegex(ValueError, "overlap: audio"):
            validate(paths, [])

    def test_prompt_sheet_counterfactuals_and_unfilled_template(self):
        docs = ROOT / "docs/cmp50hx-research"
        prompts = json.loads(
            (docs / "corrective-lora-recording-prompts-20261203.json").read_text(
                encoding="utf-8"
            )
        )
        for contrast in prompts["contrast"]:
            for form in contrast["forms"]:
                LAB["validate_text_pair"](form["text"], form["wrong_text"])
        with self.assertRaises(ValueError):
            LAB["validate_manifest"](docs / "corrective-lora-corpus-template.json")


if __name__ == "__main__":
    unittest.main()
