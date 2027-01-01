"""Prepare local b048 comparison inputs or check the single-profile R1 kit offline."""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import runpy
import subprocess
from pathlib import Path
from typing import Any

PLAN = (
    Path(__file__).resolve().parents[1]
    / "docs/acceptance/native-ru-stress-b048-development.json"
)
PLAN_SHA256 = "b87c9b19a4bcd390742b3d2f48d5c669cb099703d1b23cbd3cc414fb95052f80"
CANDIDATE_SHA256 = "ffe0e7858c445654f5b7ae7e4ede1b78d4c282d81be775f923e0bfb6d9cfad20"
VOICE_ID = "b048_aligned_icl"
PROFILE_ID = "ru-stress-b048"
LAUNCHERS = {
    "player": "qwen_tts_play.exe",
    "save_wav": "qwen_tts_save_wav.exe",
    "worker": "qwen_tts_native_worker.exe",
}


def verify(path: Path, expected: str) -> None:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(block)
    if digest.hexdigest() != expected:
        raise ValueError(f"SHA-256 mismatch: {path}")


def serialize(obj: dict[str, Any]) -> bytes:
    return (json.dumps(obj, ensure_ascii=False, indent=2) + "\n").encode()


def write_json(path: Path, obj: dict[str, Any]) -> None:
    with path.open("xb") as out:
        out.write(serialize(obj))


def source_pin(revision: str, dependency: str) -> str:
    """Resolve the package revision's gitlink, not the current worktree's HEAD."""
    path = f"external/cpp/{dependency}"
    entry = subprocess.check_output(
        ["git", "ls-tree", revision, "--", path],
        cwd=PLAN.parents[2],
        env={**os.environ, "GIT_NO_LAZY_FETCH": "1"},
        text=True,
    )
    match = re.fullmatch(rf"160000 commit ([a-f0-9]{{40}})\t{re.escape(path)}\n", entry)
    if not match:
        raise ValueError(f"missing source pin: {path}")
    return match[1]


def verify_package(args: argparse.Namespace) -> dict[str, Any]:
    """Require independent release pins before trusting package-local checksums."""
    root = args.package.resolve(strict=True)
    if args.output.resolve().is_relative_to(root):
        raise ValueError("keep private inputs outside the package")
    if args.model_profile != PROFILE_ID or args.voice_id != VOICE_ID:
        raise ValueError("explicit b048 profile and aligned ICL voice required")
    manifest = root / "release-manifest.json"
    verify(manifest, args.manifest_sha256)
    release = json.loads(manifest.read_bytes())
    revision = args.bridge_revision
    if (
        not re.fullmatch("[a-f0-9]{40}", revision)
        or release["source_git_revision"] != revision
    ):
        raise ValueError("Bridge revision mismatch")
    engine = source_pin(revision, "qwentts.cpp")
    if engine[:7] != "130cb99" or release["engine"] != {
        "name": "qwentts.cpp",
        "commit": engine[:7],
        "abi_version": 6,
        "backend": "cuda",
        "runtime_manifest": "runtime/qwentts/manifest.json",
    }:
        raise ValueError("expected the pinned CUDA ABI 6 package")
    verifier = runpy.run_path(str(Path(__file__).with_name("verify-native-package.py")))
    verifier["verify_directory"](root)
    files = {item["path"]: item["sha256"] for item in release["files"]}
    required = {
        "scripts/start-native-play.ps1",
        "scripts/ensure-native-models.ps1",
        "runtime/qwentts/manifest.json",
        *(f"bin/{name}" for name in LAUNCHERS.values()),
    }
    if not required <= files.keys():
        raise ValueError("incomplete launcher or runtime inventory")
    args.bin_dir = root / "bin"
    args.runtime_dir = root / "runtime/qwentts"
    return {
        "bridge_revision": revision,
        "frontend_revision": source_pin(revision, "tts-front-cpp"),
        "engine_revision": engine,
        "release_manifest_sha256": args.manifest_sha256,
        "package_files": files,
    }


def prepare(args: argparse.Namespace) -> None:
    """Bind exact model bytes and the LF-preserving reference without synthesis."""
    single = getattr(args, "package", None) is not None
    check_only = getattr(args, "check_only", False)
    if not check_only and args.output.exists():
        raise FileExistsError(f"refusing to reuse comparison directory: {args.output}")
    provenance = verify_package(args) if single else {}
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
    if not single:
        verify(args.control, plan["control"]["talker_sha256"])
    verify(args.candidate, CANDIDATE_SHA256)
    programs = {key: args.bin_dir / name for key, name in LAUNCHERS.items()}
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
        or (single and runtime["backend"] != "cuda")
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
    arms = [(plan["candidate"]["id"], args.candidate, CANDIDATE_SHA256)]
    if not single:
        arms.insert(
            0, (plan["control"]["id"], args.control, plan["control"]["talker_sha256"])
        )
    for key, talker, sha in arms:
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
    registry = args.output / "registry.json"
    voice = {
        "voice_id": VOICE_ID,
        "reference_audio_path": str(args.wav.resolve()),
        "reference_text": text,
        "preserve_reference_text_whitespace": True,
        "x_vector_only": False,
    }
    config = {
        **{name: str(path.resolve()) for name, path in programs.items()},
        "runtime_dir": str(args.runtime_dir.resolve()),
        "voice_registry_path": str(registry.resolve()),
        "require_model_hashes": True,
        "model_profiles": profiles,
        "warmup_synthesis": False,
    }
    documents: dict[Path, dict[str, Any]] = {
        registry: {"schema_version": 1, "voices": [voice]},
        args.output / "native.local.json": config,
    }
    if single:
        documents[args.output / "preflight.json"] = {
            **provenance,
            "status": "offline_only_not_synthesized",
            "model_profile": PROFILE_ID,
            "talker_sha256": CANDIDATE_SHA256,
            "codec_sha256": plan["codec_sha256"],
            "voice_id": VOICE_ID,
            "reference": plan["reference"],
            "config_sha256": hashlib.sha256(serialize(config)).hexdigest(),
            "registry_sha256": hashlib.sha256(
                serialize(documents[registry])
            ).hexdigest(),
        }
        if not check_only:
            args.output.mkdir(parents=True, exist_ok=False)
            for path, obj in documents.items():
                write_json(path, obj)
        for path, obj in documents.items():
            if path.read_bytes() != serialize(obj):
                raise ValueError(f"offline identity mismatch: {path.name}")
        return
    args.output.mkdir(parents=True, exist_ok=False)
    write_json(registry, documents[registry])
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
    write_json(args.output / "native.local.json", config)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    for option in (
        "candidate",
        "codec",
        "wav",
        "transcript",
        "output",
    ):
        parser.add_argument("--" + option, required=True, type=Path)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--control", type=Path)
    mode.add_argument("--package", type=Path)
    parser.add_argument("--runtime-dir", type=Path)
    parser.add_argument("--bin-dir", type=Path)
    parser.add_argument("--bridge-revision")
    parser.add_argument("--manifest-sha256")
    parser.add_argument("--model-profile")
    parser.add_argument("--voice-id")
    parser.add_argument("--check-only", action="store_true")
    args = parser.parse_args()
    pins = (
        args.bridge_revision,
        args.manifest_sha256,
        args.model_profile,
        args.voice_id,
    )
    if args.package:
        if not all(pins) or args.runtime_dir or args.bin_dir:
            parser.error("--package requires all four pins and no path overrides")
    elif not args.runtime_dir or not args.bin_dir or any(pins) or args.check_only:
        parser.error(
            "--control requires --runtime-dir and --bin-dir, without package options"
        )
    prepare(args)
