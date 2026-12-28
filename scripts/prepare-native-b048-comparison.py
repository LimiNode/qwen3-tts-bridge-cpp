"""Prepare machine-local b048 comparison inputs. Does not launch a worker."""

from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path
from typing import Any

PLAN = (
    Path(__file__).resolve().parents[1]
    / "docs/acceptance/native-ru-stress-b048-development.json"
)
PLAN_SHA256 = "b87c9b19a4bcd390742b3d2f48d5c669cb099703d1b23cbd3cc414fb95052f80"
CANDIDATE_SHA256 = "ffe0e7858c445654f5b7ae7e4ede1b78d4c282d81be775f923e0bfb6d9cfad20"
VOICE_ID = "b048_aligned_icl"


def verify(path: Path, expected: str) -> None:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(block)
    if digest.hexdigest() != expected:
        raise ValueError(f"SHA-256 mismatch: {path}")


def write_json(path: Path, obj: dict[str, Any]) -> None:
    with path.open("x", encoding="utf-8", newline="\n") as out:
        json.dump(obj, out, ensure_ascii=False, indent=2)
        out.write("\n")


def prepare(args: argparse.Namespace) -> None:
    """Bind the two profiles to the same codec, WAV and LF-preserving transcript."""
    if args.output.exists():
        raise FileExistsError(f"refusing to reuse comparison directory: {args.output}")
    plan = json.loads(PLAN.read_bytes())
    frozen = json.dumps(plan, sort_keys=True, separators=(",", ":")).encode()
    if hashlib.sha256(frozen).hexdigest() != PLAN_SHA256:
        raise ValueError("the development plan has changed")
    verify(args.wav, plan["reference"]["wav_sha256"])
    # read_text() would silently normalize CRLF. Identity includes the trailing LF.
    transcript = args.transcript.read_bytes()
    if (
        hashlib.sha256(transcript).hexdigest()
        != plan["reference"]["transcript_utf8_sha256"]
    ):
        raise ValueError("reference transcript SHA-256 mismatch")
    text = transcript.decode("utf-8")
    verify(args.codec, plan["codec_sha256"])
    verify(args.control, plan["control"]["talker_sha256"])
    verify(args.candidate, CANDIDATE_SHA256)
    launchers = {
        "player": "qwen_tts_play.exe",
        "save_wav": "qwen_tts_save_wav.exe",
        "worker": "qwen_tts_native_worker.exe",
    }
    programs = {key: args.bin_dir / name for key, name in launchers.items()}
    for path in programs.values():
        if not path.is_file():
            raise FileNotFoundError(path)
    runtime = json.loads((args.runtime_dir / "manifest.json").read_bytes())
    if (
        runtime["schema_version"] != 1
        or runtime["engine"] != "qwentts.cpp"
        or runtime["engine_commit"] != "130cb99"
        or runtime["qt_abi_version"] != 6
        or runtime["architecture"] != "x64"
        or runtime["backend"] not in ("cpu", "cuda")
    ):
        raise ValueError("expected the pinned native ABI 6 runtime")
    # Check the model-independent runtime now; the worker repeats this at startup.
    root = args.runtime_dir.resolve()
    files: set[Path] = set()
    for item in runtime["files"]:
        relative = Path(item["path"])
        entry = (root / relative).resolve()
        if relative.anchor or not entry.is_relative_to(root) or entry in files:
            raise ValueError("invalid or duplicate runtime manifest path")
        verify(entry, item["sha256"])
        files.add(entry)
    if root / "qwen.dll" not in files:
        raise ValueError("runtime manifest is missing qwen.dll")

    profiles = {}
    for key, talker, sha in (
        (plan["control"]["id"], args.control, plan["control"]["talker_sha256"]),
        (plan["candidate"]["id"], args.candidate, CANDIDATE_SHA256),
    ):
        profiles[key] = {
            "experimental": True,
            "talker_model": str(talker.resolve()),
            "codec_model": str(args.codec.resolve()),
            "text_render_capability": "explicit_combining_stress",
            "model_download": {
                "talker_sha256": sha,
                "codec_sha256": plan["codec_sha256"],
            },
        }
    args.output.mkdir(parents=True, exist_ok=False)
    registry = args.output / "registry.json"
    voice = {
        "voice_id": VOICE_ID,
        "reference_audio_path": str(args.wav.resolve()),
        "reference_text": text,
        "preserve_reference_text_whitespace": True,
        "x_vector_only": False,
    }
    write_json(registry, {"schema_version": 1, "voices": [voice]})
    # Never prepare or reuse model-bound sidecars implicitly. One publication per arm.
    for key in profiles:
        for mode in ("prepare", "persisted"):
            row = {
                **voice,
                "native_reference": {
                    "manifest_path": f"{key}/manifest.json",
                    "prepare_if_missing": mode == "prepare",
                },
            }
            write_json(
                args.output / f"{key}-{mode}.json",
                {"schema_version": 1, "voices": [row]},
            )
    write_json(
        args.output / "native.local.json",
        {
            **{name: str(path.resolve()) for name, path in programs.items()},
            "runtime_dir": str(args.runtime_dir.resolve()),
            "voice_registry_path": str(registry.resolve()),
            "require_model_hashes": True,
            "model_profiles": profiles,
            "warmup_synthesis": False,
        },
    )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    for option in (
        "candidate",
        "control",
        "codec",
        "wav",
        "transcript",
        "runtime-dir",
        "bin-dir",
        "output",
    ):
        parser.add_argument("--" + option, required=True, type=Path)
    prepare(parser.parse_args())
