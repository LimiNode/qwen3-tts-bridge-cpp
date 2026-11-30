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
from source_lab_identity import ensure_read_only_inputs, validate_model_dir_identity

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


def compare_loader_receipts(
    current: dict[str, Any], reference_path: Path
) -> dict[str, Any]:
    """Compare artifacts from two explicitly requested loader modes."""
    reference = json.loads(reference_path.read_text(encoding="utf-8"))
    current_results = {
        (item["name"], item.get("variant", "observed")): item
        for item in current.get("results", [])
    }
    reference_results = {
        (item["name"], item.get("variant", "observed")): item
        for item in reference.get("results", [])
    }
    if set(current_results) != set(reference_results):
        raise ValueError("loader receipts contain different case variants")
    cases: list[dict[str, Any]] = []
    for key in sorted(current_results):
        left = current_results[key]
        right = reference_results[key]
        left_trace = json.loads(
            Path(left["trace"]["path"]).read_text(encoding="utf-8")
        )
        right_trace = json.loads(
            Path(right["trace"]["path"]).read_text(encoding="utf-8")
        )
        cases.append(
            {
                "name": key[0],
                "variant": key[1],
                "pcm_exact": left["pcm"]["sha256"] == right["pcm"]["sha256"],
                "complete_codes_exact": left["codes"]["sha256"]
                == right["codes"]["sha256"],
                "selected_ids_exact": left_trace.get("selected_token_ids")
                == right_trace.get("selected_token_ids"),
            }
        )
    weights_exact = current.get("model_identity") == reference.get("model_identity")
    return {
        "reference": artifact(reference_path),
        "weights_identity_exact": weights_exact,
        "cases": cases,
        "all_exact": weights_exact
        and all(
            all(
                value
                for field, value in item.items()
                if field not in {"name", "variant"}
            )
            for item in cases
        ),
    }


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


def _enforce_process_limits(
    args: argparse.Namespace, output_dir: Path, torch: Any, np: Any
) -> None:
    """Fail closed on bounded research dumps and process memory.

    The outer window runner also enforces aggregate limits.  This inner guard
    catches a single oversized activation dump before the next case starts.
    """
    import shutil

    output_bytes = sum(
        path.stat().st_size for path in output_dir.rglob("*") if path.is_file()
    )
    if output_bytes > args.max_output_bytes:
        raise RuntimeError("source-lab output byte limit exceeded")
    try:
        import psutil

        rss = psutil.Process().memory_info().rss
    except ImportError:
        rss = 0
    if rss > args.max_rss_bytes:
        raise RuntimeError("source-lab resident-memory limit exceeded")
    if shutil.disk_usage(output_dir).free < 2 * 1024**3:
        raise RuntimeError("source-lab disk reserve exhausted")
    if torch.cuda.is_available() and args.device.startswith("cuda"):
        index = torch.device(args.device).index or 0
        used = int(torch.cuda.memory_reserved(index))
        if used > args.max_vram_bytes:
            raise RuntimeError("source-lab VRAM limit exceeded")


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
    model_identity = validate_model_dir_identity(
        args.model_dir,
        args.identity_manifest,
        args.checkpoint_weights,
        args.checkpoint_sha256,
    )
    input_protection = ensure_read_only_inputs(args.model_dir)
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
    receipt["model_identity"] = model_identity
    receipt["model_input_protection"] = input_protection
    if args.checkpoint_weights:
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
            variants: list[tuple[str, bool, bool]] = []
            if args.pristine_baseline:
                variants.append(("pristine", False, True))
            if args.observe == "compare":
                variants.extend((("off", False, False), ("on", True, False)))
            else:
                variants.append(
                    (
                        "on" if args.observe == "on" else "off",
                        args.observe == "on",
                        False,
                    )
                )
            outputs = []
            for suffix, observed, pristine in variants:
                # A pristine run must invoke both Talker.generate and
                # Talker._sample without instance/class monkey patches.
                tts.model.talker.generate = (
                    original_talker_generate if pristine else capture_talker_generate
                )
                seed = case.get("seed", args.seed)
                random.seed(seed)
                np.random.seed(seed % (2**32))
                torch.manual_seed(seed)
                if args.device.startswith("cuda"):
                    torch.cuda.synchronize(args.device)
                started = time.perf_counter()
                with TalkerObservation(
                    tts.model.talker,
                    enabled=observed,
                    pristine=pristine,
                    max_steps=args.max_trace_steps,
                    max_score_bytes=args.max_trace_bytes,
                ) as observation:
                    active_observation = None if pristine else observation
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
                case_dir = args.output_dir / f"{case['name']}-{suffix}"
                trace = observation.save(case_dir)
                np.save(case_dir / "pcm.npy", wav, allow_pickle=False)
                sf.write(case_dir / "audio.wav", wav, sample_rate)
                result = {
                    "name": case["name"],
                    "variant": suffix,
                    "text": case["text"],
                    "text_utf8_sha256": hashlib.sha256(
                        case["text"].encode()
                    ).hexdigest(),
                    "language": case["language"],
                    "seed": seed,
                    "observed": observed,
                    "pristine_baseline": pristine,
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
                _enforce_process_limits(args, args.output_dir, torch, np)
            if args.observe == "compare":
                equivalence = {
                    "pcm_exact": bool(np.array_equal(outputs[-2][0], outputs[-1][0])),
                    "complete_codes_exact": bool(
                        np.array_equal(outputs[-2][1], outputs[-1][1])
                    ),
                    "selected_ids_exact": (
                        outputs[-2][2].get("selected_token_ids")
                        == outputs[-1][2].get("selected_token_ids")
                    ),
                }
                receipt["results"][-1]["observation_equivalence"] = equivalence
                if not all(equivalence.values()):
                    raise RuntimeError(f"observation changed case: {case['name']}")
        if args.loader_equivalence_against:
            receipt["loader_equivalence"] = compare_loader_receipts(
                receipt, args.loader_equivalence_against
            )
            if not receipt["loader_equivalence"]["all_exact"]:
                raise RuntimeError("default/lowmem loader outputs differ")
        receipt["status"] = "mechanical_complete_listening_not_assessed"
    except Exception:
        receipt["status"] = "failed"
        receipt["failure"] = traceback.format_exc()
        raise
    finally:
        # Never leave a bound wrapper on the model object after the run.
        if "tts" in locals() and "original_talker_generate" in locals():
            tts.model.talker.generate = original_talker_generate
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
        "--loader-equivalence-against",
        type=Path,
        help="compare this run with a prior source-lab results.json",
    )
    parser.add_argument(
        "--observe", choices=("on", "off", "compare"), default="compare"
    )
    parser.add_argument(
        "--pristine-baseline",
        action="store_true",
        help="also run a no-monkey-patch baseline before observer variants",
    )
    parser.add_argument("--seed", type=int, default=64)
    parser.add_argument(
        "--max-trace-steps", type=int, default=512,
        help="bounded activation/token trace length",
    )
    parser.add_argument(
        "--max-trace-bytes", type=int, default=64 * 1024 * 1024,
        help="bounded sampler score dump size",
    )
    parser.add_argument(
        "--max-rss-bytes", type=int, default=32 * 1024**3,
        help="abort if this process exceeds the resident-memory cap",
    )
    parser.add_argument(
        "--max-output-bytes", type=int, default=1024**3,
        help="abort before diagnostic output exceeds this size",
    )
    parser.add_argument(
        "--max-vram-bytes", type=int, default=18 * 1024**3,
        help="abort if the current CUDA allocator reservation exceeds this size",
    )
    parser.add_argument(
        "--max-new-tokens", type=int, choices=range(2, 513), default=512
    )
    args = parser.parse_args()
    run(args)


if __name__ == "__main__":
    main()
