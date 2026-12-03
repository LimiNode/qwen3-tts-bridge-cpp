"""Verify curated corrective-LoRA acquisition records, without loading a model."""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import unicodedata
from pathlib import Path, PurePosixPath, PureWindowsPath

ACUTE = "\u0301"
VOWELS = "аеёиоуыэюя"
SPLITS = {"train", "development", "held_out"}
PURPOSES = {"supervised", "stress", "preservation"}
RESEARCH = Path(__file__).resolve().parents[1] / "docs/cmp50hx-research"
LEGACY_PROMPTS = (
    "astra-causal-stage1-plan-20261130.json",
    "astra-lora-refinement-development-20261201.json",
    "astra-stress-counterfactuals-20261202.json",
    "astra-heldout-v1-20261130.json",
    "lora-strength-pilot-cases-20261130.json",
    "lora-beta035-independent-cases-20261130.json",
)


def _require_text(value: object, key: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"{key} must be nonempty text")
    return value


def text_key(text: str) -> str:
    """Conservative duplicate screen; never feed normalized keys to the model."""
    folded = unicodedata.normalize("NFC", text).casefold().replace(ACUTE, "")
    return " ".join(re.findall(r"[^\W_]+", folded.replace("ё", "е")))


def _marks(text: str) -> tuple[str, set[int]]:
    plain = []
    positions = set()
    for char in text:
        if char != ACUTE:
            plain.append(char)
        elif (
            not plain
            or plain[-1].casefold() not in VOWELS.replace("ё", "")
            or len(plain) - 1 in positions
        ):
            raise ValueError("acute must immediately follow one Russian vowel, not ё")
        else:
            positions.add(len(plain) - 1)
    return "".join(plain), positions


def validate_text_pair(text: str, wrong: str) -> None:
    """Require one mark moved to a different vowel within the same word."""
    plain, correct_marks = _marks(text)
    altered, wrong_marks = _marks(wrong)
    if plain != altered:
        raise ValueError("counterfactual may move a mark only, not change text")
    removed, added = correct_marks - wrong_marks, wrong_marks - correct_marks
    if len(removed) != 1 or len(added) != 1:
        raise ValueError("counterfactual must move exactly one acute")
    left, right = sorted([*removed, *added])
    if not plain[left : right + 1].isalpha():
        raise ValueError("counterfactual acute must stay within the same word")


def _asset(root: Path, entry: dict, verified: dict[Path, str]) -> str:
    name = _require_text(entry.get("path"), "audio.path")
    digest = _require_text(entry.get("sha256"), "audio.sha256")
    windows, posix = PureWindowsPath(name), PurePosixPath(name)
    if (
        windows.drive
        or windows.root
        or "\\" in name
        or ":" in name
        or ".." in posix.parts
        or posix.suffix.lower() != ".wav"
        or re.fullmatch(r"[a-f0-9]{64}", digest) is None
    ):
        raise ValueError("use a corpus-relative WAV path and lowercase SHA-256")
    path = (root / posix).resolve(strict=True)
    if not path.is_relative_to(root) or not path.is_file() or not path.stat().st_size:
        raise ValueError("WAV must be a nonempty file inside the corpus root")
    if path not in verified:
        with path.open("rb") as stream:
            if stream.read(4) not in (b"RIFF", b"RF64"):
                raise ValueError("not a WAV container")
            stream.seek(8)
            if stream.read(4) != b"WAVE":
                raise ValueError("not a WAV container")
            stream.seek(0)
            verified[path] = hashlib.file_digest(stream, "sha256").hexdigest()
    if verified[path] != digest:
        raise ValueError(f"source WAV hash mismatch: {name}")
    return digest


def validate_manifest(path: Path, *, expected_split: str | None = None) -> dict:
    """Validate metadata and exact WAV bytes; human claims are input evidence."""
    path = path.resolve(strict=True)
    value = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(value, dict) or value.get("schema_version") != 1:
        raise ValueError("unsupported corpus manifest")
    examples = value.get("examples")
    if not isinstance(examples, list) or not examples:
        raise ValueError("corpus manifest must have curated examples")
    seen = set()
    verified: dict[Path, str] = {}
    for row in examples:
        case_id = _require_text(row.get("id"), "id")
        if not re.fullmatch(r"[a-z0-9][a-z0-9._-]*", case_id) or case_id in seen:
            raise ValueError("each entry needs a unique stable lower-case id")
        seen.add(case_id)
        split, purpose, origin = (row.get(k) for k in ("split", "purpose", "origin"))
        if (
            split not in SPLITS
            or expected_split is not None
            and split != expected_split
            or purpose not in PURPOSES
            or origin not in {"real", "synthetic"}
            or origin == "synthetic"
            and (purpose != "preservation" or split != "train")
        ):
            raise ValueError(
                "invalid cohort/purpose; synthetic is train preservation only"
            )
        _require_text(row.get("voice_id"), "voice_id")
        for key in ("text_family", "source_work"):
            _require_text(row["group"].get(key), key)
        text, ref = (_require_text(row.get(k), k) for k in ("text", "ref_text"))
        if any(
            s != unicodedata.normalize("NFC", s) or not text_key(s) for s in (text, ref)
        ):
            raise ValueError("nonempty NFC target and reference transcripts required")
        _, marks = _marks(text)
        if purpose == "stress":
            validate_text_pair(text, _require_text(row.get("wrong_text"), "wrong_text"))
        elif "wrong_text" in row:
            raise ValueError("wrong_text is for stress examples only")
        if text_key(text) == text_key(ref):
            raise ValueError("reference must be a different utterance from the target")
        rights, review = row["rights"], row["review"]
        for key in (
            "source_url",
            "source_revision",
            "source_item_id",
            "reference_item_id",
            "license",
            "attribution",
            "reviewer",
        ):
            _require_text(rights.get(key), key)
        if (
            rights.get("training_use") != "verified"
            or rights.get("voice_use") != "verified"
            or rights["source_item_id"] == rights["reference_item_id"]
        ):
            raise ValueError(
                "verified training/voice rights and distinct source IDs required"
            )
        _require_text(review.get("observer"), "observer")
        for key in (
            "text_alignment",
            "final_tail",
            "reference_alignment",
            "same_speaker",
        ):
            if review.get(key) != "pass":
                raise ValueError(f"{case_id} lacks a positive human {key} assessment")
        expected_stress = {"pass"} if marks else {"pass", "not_applicable"}
        if review.get("stress") not in expected_stress:
            raise ValueError(
                "explicitly marked targets need a positive human stress assessment"
            )
        if _asset(path.parent, row["audio"], verified) == _asset(
            path.parent, row["reference"], verified
        ):
            raise ValueError("same WAV cannot be target and reference")
    if len({row["split"] for row in examples}) != 1:
        raise ValueError("train, development and held_out use separate manifests")
    return value


def _prior_texts(value: object) -> set[str]:
    result: set[str] = set()
    if isinstance(value, dict):
        for key, child in value.items():
            if key in {
                "text",
                "wrong_text",
                "ref_text",
                "reference_text",
            } and isinstance(child, str):
                result.add(text_key(child))
            else:
                result.update(_prior_texts(child))
    elif isinstance(value, list):
        for child in value:
            result.update(_prior_texts(child))
    return result


def validate_cohorts(paths: list[Path], exclusions: list[Path]) -> dict[str, int]:
    """Check all cohorts together offline, without exposing held-out prompts."""
    seen_id: set[str] = set()
    owners: dict[tuple[str, str], str] = {}
    prior: set[str] = set()
    counts = dict.fromkeys(sorted(SPLITS), 0)
    for path in exclusions:
        prior.update(_prior_texts(json.loads(path.read_text(encoding="utf-8"))))
    for path in paths:
        for row in validate_manifest(path)["examples"]:
            split = row["split"]
            if row["id"] in seen_id:
                raise ValueError("duplicate corpus id")
            seen_id.add(row["id"])
            rights = row["rights"]
            texts = [text_key(row[key]) for key in ("text", "ref_text")]
            if split == "held_out" and set(texts) & prior:
                raise ValueError("historical research prompt in held_out cohort")
            keys = [
                ("voice_id", row["voice_id"]),
                ("text_family", row["group"]["text_family"]),
                ("source_work", row["group"]["source_work"]),
                *(("text", value) for value in texts),
                *(("audio", row[k]["sha256"]) for k in ("audio", "reference")),
                *(
                    ("source", rights["source_url"] + "#" + rights[k])
                    for k in ("source_item_id", "reference_item_id")
                ),
            ]
            for key in keys:
                if owners.setdefault(key, split) != split:
                    raise ValueError(f"cross-cohort overlap: {key[0]}")
            counts[split] += 1
    if not all(counts.values()):
        raise ValueError(
            "all three nonempty cohorts are required for an independence check"
        )
    return counts


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("manifests", nargs="+", type=Path)
    parser.add_argument(
        "--exclude-text-manifest", action="append", type=Path, default=[]
    )
    args = parser.parse_args()
    counts = validate_cohorts(
        args.manifests,
        [*(RESEARCH / p for p in LEGACY_PROMPTS), *args.exclude_text_manifest],
    )
    print(json.dumps({"scope": "metadata_and_exact_bytes_only", "counts": counts}))


if __name__ == "__main__":
    main()
