"""Bounded, single-process source Qwen EOS lab (not a release acceptance runner).

Cases are an explicit JSON list of {name, text, language, seed?, max_new_tokens?}.
The model and reference prompt are loaded once. ``--observe compare`` repeats
each case with/without observations using independently reset request RNGs.
"""

from __future__ import annotations

import argparse
import hashlib
import importlib.metadata
import json
import os
import random
import site
import string
import sys
import time
import traceback
from pathlib import Path
from typing import Any

from research_qwen_eos import TalkerObservation

REFERENCE_TEXT = (
    "Я твой слуга, я твой работник. Жёлтый луч мягко лёг на шестерёнки; "
    "внизу щёлкнуло реле, сверху загудел вентилятор. Быстро проверь связь, "
    "цифры, шум и каждую новую команду"
)


def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        while block := stream.read(1024 * 1024):
            digest.update(block)
    return digest.hexdigest()


def artifact(path: Path) -> dict[str, Any]:
    return {"path": str(path), "bytes": path.stat().st_size, "sha256": sha256(path)}


def load_cases(path: Path) -> list[dict[str, Any]]:
    cases = json.loads(path.read_text(encoding="utf-8-sig"))
    if not isinstance(cases, list) or not cases:
        raise ValueError("cases must be a nonempty JSON list")
    names: set[str] = set()
    for case in cases:
        if not isinstance(case, dict):
            raise ValueError("each case must be an object")
        name = case.get("name")
        if (
            not isinstance(name, str)
            or not name
            or any(
                char not in string.ascii_letters + string.digits + "-_" for char in name
            )
        ):
            raise ValueError(
                "case names must contain only ASCII letters, digits, - and _"
            )
        if name in names:
            raise ValueError(f"duplicate case name: {name}")
        names.add(name)
        if not isinstance(case.get("text"), str) or not case["text"].strip():
            raise ValueError(f"missing text in case: {name}")
        if not isinstance(case.get("language"), str) or not case["language"]:
            raise ValueError(f"missing language in case: {name}")
        for field in ("seed", "max_new_tokens"):
            if field in case and (
                isinstance(case[field], bool) or not isinstance(case[field], int)
            ):
                raise ValueError(f"{field} must be an integer in case: {name}")
        if "max_new_tokens" in case and not 2 <= case["max_new_tokens"] <= 512:
            raise ValueError("max_new_tokens must be in [2, 512]")
    return cases


def runtime_identity() -> dict[str, Any]:
    import qwen_tts
    import torch
    import transformers
    from qwen_tts.core.models import modeling_qwen3_tts
    from transformers.generation import utils

    packages = (
        "torch",
        "transformers",
        "safetensors",
        "accelerate",
        "numpy",
        "soundfile",
        "tokenizers",
        "qwen-tts",
    )
    versions = {}
    for package in packages:
        try:
            versions[package] = importlib.metadata.version(package)
        except importlib.metadata.PackageNotFoundError:
            versions[package] = "distribution_metadata_missing"
    return {
        "python": sys.version,
        "executable": artifact(Path(sys.executable)),
        "sys_prefix": sys.prefix,
        "user_site_enabled": site.ENABLE_USER_SITE,
        "pythonpath": os.environ.get("PYTHONPATH"),
        "packages": versions,
        "cuda_runtime": torch.version.cuda,
        "qwen_package": str(qwen_tts.__file__),
        "qwen_model_source": artifact(Path(modeling_qwen3_tts.__file__)),
        "transformers_sampler_source": artifact(Path(utils.__file__)),
        "transformers_version": transformers.__version__,
    }


def write_json(path: Path, value: Any) -> None:
    path.write_text(
        json.dumps(value, ensure_ascii=False, indent=2, allow_nan=False) + "\n",
        encoding="utf-8",
    )


def run(args: argparse.Namespace) -> dict[str, Any]:
    if (
        sys.prefix == sys.base_prefix
        or site.ENABLE_USER_SITE
        or not sys.flags.ignore_environment
    ):
        raise RuntimeError("run in a dedicated venv with -E -s")
    import numpy as np
    import soundfile as sf
    import torch
    from qwen_tts import Qwen3TTSModel

    cases = load_cases(args.cases)
    if args.output_dir.exists():
        raise FileExistsError(f"refusing to overwrite {args.output_dir}")
    args.output_dir.mkdir(parents=True)
    receipt: dict[str, Any] = {
        "status": "running",
        "scope": "source_lab_diagnostic_not_release_acceptance",
        "runtime": runtime_identity(),
        "model_dir": str(args.model_dir.resolve()),
        "loader_flags": args.loader_flags,
        "dtype": args.dtype,
        "cases_input": artifact(args.cases),
        "reference": artifact(args.reference),
        "reference_text": args.reference_text.read_text(encoding="utf-8-sig")
        if args.reference_text
        else REFERENCE_TEXT,
        "results": [],
    }
    if args.checkpoint_weights:
        if not args.checkpoint_sha256:
            raise ValueError(
                "--checkpoint-sha256 is required with --checkpoint-weights"
            )
        checkpoint_hash = sha256(args.checkpoint_weights)
        if checkpoint_hash != args.checkpoint_sha256:
            raise ValueError("checkpoint SHA-256 differs from frozen identity")
        receipt["checkpoint_identity"] = artifact(args.checkpoint_weights)
    if args.identity_manifest:
        receipt["identity_manifest"] = artifact(args.identity_manifest)
    if args.device.startswith("cuda"):
        index = torch.device(args.device).index or 0
        name = torch.cuda.get_device_name(index)
        if args.expected_device_name and name != args.expected_device_name:
            raise ValueError(f"unexpected GPU {name!r}")
        with torch.cuda.device(index):
            receipt["gpu"] = {
                "name": name,
                "compute_capability": list(torch.cuda.get_device_capability(index)),
                "bf16_supported_including_emulation": torch.cuda.is_bf16_supported(),
                "bf16_native_support": torch.cuda.is_bf16_supported(
                    including_emulation=False
                ),
                "bf16_note": (
                    "Successful BF16 tensors do not establish native BF16 arithmetic."
                ),
            }
    write_json(args.output_dir / "results.json", receipt)
    try:
        flags = (
            {"low_cpu_mem_usage": True, "offload_state_dict": True}
            if args.loader_flags == "lowmem"
            else {}
        )
        started = time.perf_counter()
        tts = Qwen3TTSModel.from_pretrained(
            str(args.model_dir),
            device_map=args.device,
            dtype=getattr(torch, args.dtype),
            local_files_only=True,
            **flags,
        )
        receipt["load_seconds"] = time.perf_counter() - started
        prompt = tts.create_voice_clone_prompt(
            ref_audio=str(args.reference),
            ref_text=receipt["reference_text"],
            x_vector_only_mode=False,
        )
        active_observation = None
        original_talker_generate = tts.model.talker.generate

        def capture_talker_generate(*call_args: Any, **call_kwargs: Any) -> Any:
            result = original_talker_generate(*call_args, **call_kwargs)
            if active_observation is not None:
                active_observation.capture_raw_codes(result)
            return result

        tts.model.talker.generate = capture_talker_generate
        for case in cases:
            variants = (
                (False, True) if args.observe == "compare" else (args.observe == "on",)
            )
            outputs = []
            for observed in variants:
                seed = case.get("seed", args.seed)
                random.seed(seed)
                np.random.seed(seed % (2**32))
                torch.manual_seed(seed)
                if args.device.startswith("cuda"):
                    torch.cuda.synchronize(args.device)
                started = time.perf_counter()
                with TalkerObservation(
                    tts.model.talker, enabled=observed
                ) as observation:
                    active_observation = observation
                    try:
                        wavs, sample_rate = tts.generate_voice_clone(
                            text=case["text"],
                            language=case["language"],
                            voice_clone_prompt=prompt,
                            do_sample=True,
                            top_k=50,
                            top_p=1.0,
                            temperature=0.9,
                            subtalker_dosample=True,
                            subtalker_top_k=50,
                            subtalker_top_p=1.0,
                            subtalker_temperature=0.9,
                            repetition_penalty=1.05,
                            max_new_tokens=case.get(
                                "max_new_tokens", args.max_new_tokens
                            ),
                        )
                    finally:
                        active_observation = None
                if args.device.startswith("cuda"):
                    torch.cuda.synchronize(args.device)
                elapsed = time.perf_counter() - started
                wav = np.asarray(wavs[0])
                suffix = "observed" if observed else "unobserved"
                case_dir = args.output_dir / f"{case['name']}-{suffix}"
                trace = observation.save(case_dir)
                np.save(case_dir / "pcm.npy", wav, allow_pickle=False)
                sf.write(case_dir / "audio.wav", wav, sample_rate)
                result = {
                    "name": case["name"],
                    "text": case["text"],
                    "text_utf8_sha256": hashlib.sha256(
                        case["text"].encode()
                    ).hexdigest(),
                    "language": case["language"],
                    "seed": seed,
                    "observed": observed,
                    "sample_rate": sample_rate,
                    "samples": int(wav.shape[0]),
                    "duration_seconds": float(wav.shape[0] / sample_rate),
                    "elapsed_seconds": elapsed,
                    "diagnostic_timing_not_latency_benchmark": True,
                    "stop": observation.summary,
                    "trace": artifact(case_dir / "trace.json"),
                    "wav": artifact(case_dir / "audio.wav"),
                    "codes": artifact(case_dir / "complete-codes.npy"),
                    "pcm": artifact(case_dir / "pcm.npy"),
                    "listening": "not_assessed",
                }
                if observed:
                    result["sampler_scores"] = artifact(case_dir / "sampler-scores.npz")
                receipt["results"].append(result)
                codes = (
                    observation.codes.numpy()
                    if observation.codes is not None
                    else np.empty((0, 0), dtype=np.int64)
                )
                outputs.append((wav, codes, trace))
                write_json(args.output_dir / "results.json", receipt)
            if args.observe == "compare":
                equivalence = {
                    "pcm_exact": bool(np.array_equal(outputs[0][0], outputs[1][0])),
                    "complete_codes_exact": bool(
                        np.array_equal(outputs[0][1], outputs[1][1])
                    ),
                    "selected_ids_exact": (
                        outputs[0][2]["selected_token_ids"]
                        == outputs[1][2]["selected_token_ids"]
                    ),
                }
                receipt["results"][-1]["observation_equivalence"] = equivalence
                if not all(equivalence.values()):
                    raise RuntimeError(f"observation changed case: {case['name']}")
        receipt["status"] = "mechanical_complete_listening_not_assessed"
    except Exception:
        receipt["status"] = "failed"
        receipt["failure"] = traceback.format_exc()
        raise
    finally:
        write_json(args.output_dir / "results.json", receipt)
    return receipt


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--model-dir", type=Path, required=True)
    parser.add_argument("--checkpoint-weights", type=Path)
    parser.add_argument("--checkpoint-sha256")
    parser.add_argument("--reference", type=Path, required=True)
    parser.add_argument("--reference-text", type=Path)
    parser.add_argument("--cases", type=Path, required=True)
    parser.add_argument("--output-dir", type=Path, required=True)
    parser.add_argument("--identity-manifest", type=Path)
    parser.add_argument("--device", default="cuda:0")
    parser.add_argument("--expected-device-name")
    parser.add_argument(
        "--dtype", choices=("bfloat16", "float16", "float32"), default="bfloat16"
    )
    parser.add_argument(
        "--loader-flags", choices=("default", "lowmem"), default="lowmem"
    )
    parser.add_argument(
        "--observe", choices=("on", "off", "compare"), default="compare"
    )
    parser.add_argument("--seed", type=int, default=64)
    parser.add_argument(
        "--max-new-tokens", type=int, choices=range(2, 513), default=512
    )
    args = parser.parse_args()
    run(args)


if __name__ == "__main__":
    main()
