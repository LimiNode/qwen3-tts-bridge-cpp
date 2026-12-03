"""Audit terminal PCM and decode frozen Qwen16 codec histories on CPU only."""

from __future__ import annotations

import argparse
import json
import math
import os
from pathlib import Path
from typing import Any

from qwen_archived_predictor import IDENTITY, STAGE, checked_json
from source_lab_identity import sha256

W2 = "astra-codebooks-cmp50hx-20261203/run-002"
W2_SHA = "253a5305c987b7de5e5a1d8aae25d811800da949f7ee08c235639f4c514a783a"
INDEPENDENT = "lora-beta035-independent-cmp50hx-20261130/run-002"
INDEPENDENT_SHA = "9726a18ba98a744258b063c7b23527ff81f9f97a880454aeba9200362d7517b8"
REFINEMENT = "astra-lora-refinement-cmp50hx-20261201/run-001"
REFINEMENT_TRACE_SHA = (
    "59562bbefc1ab8bfdf3c0c0a23ed7e231451684f31a42956f9818540d7ba99f1"
)
KEYS = {"wav": "audio.wav", "pcm": "pcm.npy", "codes": "complete-codes.npy"}


def verify(workspace: Path, entry: dict) -> tuple[Path, dict]:
    path = Path(entry["path"]).resolve(strict=True)
    if (
        workspace / ".tmp/base-acceptance" not in path.parents
        or path.stat().st_size != entry["bytes"]
        or sha256(path) != entry["sha256"]
    ):
        raise ValueError(f"unverified local artifact: {path}")
    return path, {**entry, "path": path.relative_to(workspace).as_posix()}


def from_trace(workspace: Path, entry: dict) -> tuple[dict, dict, dict]:
    path, source = verify(workspace, entry)
    trace = json.loads(path.read_text(encoding="utf-8"))
    files = {Path(a["path"]).name: a for a in trace["artifacts"]}
    return ({key: files[name] for key, name in KEYS.items()}, trace["stop"], source)


def rms(samples: Any) -> float:
    import numpy as np  # type: ignore[import-not-found]

    return float(np.sqrt(np.mean(np.square(samples, dtype=np.float64))))


def db(value: float) -> float:
    return round(20 * math.log10(max(value, 1e-12)), 3)


def envelope(samples: Any, hz: int) -> dict:
    """Fixed windows measured from end; not claimed phonetic segments."""
    import numpy as np  # type: ignore[import-not-found]

    step = hz // 50
    windows = samples[-600 * hz // 1000 :].reshape(30, step)
    energy = [rms(window) for window in windows]
    threshold = float(np.max(np.abs(samples))) * 10 ** (-35 / 20)
    return {
        "duration_ms": round(1000 * len(samples) / hz, 4),
        "whole_rms_dbfs": db(rms(samples)),
        "terminal_600ms_rms_dbfs_at_20ms": [db(value) for value in energy],
        "last_to_previous_240ms_rms_db": db(
            rms(samples[-12 * step :])
            / max(rms(samples[-24 * step : -12 * step]), 1e-12)
        ),
        "terminal_window_rms_dbfs": {
            str(ms): db(rms(samples[-ms * hz // 1000 :])) for ms in (80, 160, 240)
        },
        "trailing_below_whole_peak_minus_35_db_ms": (
            20
            * next(
                (i for i, v in enumerate(reversed(energy)) if v >= threshold),
                30,
            )
        ),
        "terminal_240ms_max_20ms_rms_dbfs": db(float(np.max(energy[-12:]))),
    }


def compare(original: Any, reconstruction: Any) -> dict:
    import numpy as np  # type: ignore[import-not-found]

    if original.shape != reconstruction.shape:
        raise ValueError("archive and CPU wrapper sample counts differ")
    return {
        "pearson": round(float(np.corrcoef(original, reconstruction)[0, 1]), 6),
        "terminal_240ms_pearson": round(
            float(np.corrcoef(original[-5760:], reconstruction[-5760:])[0, 1]), 6
        ),
        "rms_error": rms(original - reconstruction),
    }


def audit(workspace: Path) -> dict:
    import numpy as np  # type: ignore[import-not-found]
    import soundfile as sf  # type: ignore[import-not-found]
    import torch  # type: ignore[import-not-found]
    from qwen_tts.core.tokenizer_12hz import (
        modeling_qwen3_tts_tokenizer_v2 as decoder,  # type: ignore[import-not-found]
    )
    from qwen_tts.inference import (
        qwen3_tts_model as model,
    )  # type: ignore[import-not-found]
    from qwen_tts.inference import (
        qwen3_tts_tokenizer as wrapper,
    )

    source_files = {}
    for module, expected in (
        (decoder, "659105c9d9e9c754c7ddc828991140580e91fae035d7f106b6956275473ab3bf"),
        (model, "94fb740c0bfca470e95325d0a559939e68eda24ea3d30c344c5b969e20318210"),
        (wrapper, "bd7d7eebfac920643b42d29df77da7807258bc40630544a8b35b4212d3b215ac"),
    ):
        if not module.__file__:
            raise ValueError(f"codec source unavailable: {module.__name__}")
        path = Path(module.__file__)
        if sha256(path) != expected:
            raise ValueError(f"codec source changed: {path.name}")
        source_files[path.name] = expected

    root = workspace / ".tmp/base-acceptance"
    ids = checked_json(
        root / STAGE / "run-001/campaign/model-identities.json", IDENTITY
    )
    token_dir = Path(ids["base"]["model_dir"]) / "speech_tokenizer"
    expected_codec = {
        k.removeprefix("speech_tokenizer/"): a["sha256"]
        for k, a in ids["base"]["auxiliary"].items()
        if k.startswith("speech_tokenizer/")
    }
    if expected_codec != {
        p.name: sha256(p) for p in token_dir.iterdir() if p.is_file()
    }:
        raise ValueError("codec file inventory changed")

    w2 = checked_json(root / W2 / "campaign/results.json", W2_SHA)
    independent = checked_json(
        root / INDEPENDENT / "beta035-manifest.json", INDEPENDENT_SHA
    )
    reference, reference_binding = verify(workspace, w2["reference"])
    listened = json.loads(
        (
            Path(__file__).parents[1]
            / "docs/reports/astra-codebook-materialized-listening-20261203.json"
        ).read_text(encoding="utf-8")
    )
    packet = {
        state: next(
            item for item in listened["files"] if Path(item["path"]).name == name
        )
        for state, name in (
            ("no-op", "05-beta035-ru-muka-acute.wav"),
            ("selected", "06-selected-ru-muka-acute.wav"),
        )
    }
    packet_bindings = {}
    for state, item in packet.items():
        _, packet_bindings[state] = verify(
            workspace,
            {
                **item,
                "path": str(workspace / item["path"]),
            },
        )
    inputs = []
    for state, listening in (
        ("no-op", "reported strongly attenuated in W2 track 05"),
        ("selected", "reported strongly attenuated in W2 track 06"),
        ("reverse", "not assessed in the W2 listening receipt"),
    ):
        rows = w2["codebook_followup"]["states"][state]["free"]
        (row,) = (r for r in rows if r["case"]["name"] == "ru-muka-acute")
        files, stop, trace = from_trace(workspace, row["trace"])
        if (
            state in packet_bindings
            and files["wav"]["sha256"] != packet[state]["sha256"]
        ):
            raise ValueError(f"W2 listening/source mismatch: {state}")
        inputs.append((f"w2_{state}", 72, listening, files, stop, trace))
    for seed in (65, 72, 75):
        (row,) = (
            r
            for r in independent["generation"]["results"]
            if r["name"] == f"ru-muka-acute-seed-{seed}"
        )
        _, trace = verify(workspace, row["trace"])
        inputs.append(
            (
                f"independent_{seed}",
                seed,
                "previously normal by exception-only listening; no separate tail vote",
                {k: row[k] for k in KEYS},
                row["stop"],
                trace,
            )
        )
    refinement_path = (
        root / REFINEMENT / "campaign/development-beta035-ru-muka-acute/trace.json"
    )
    files, stop, trace = from_trace(
        workspace,
        {
            "path": str(refinement_path),
            "bytes": 49288,
            "sha256": REFINEMENT_TRACE_SHA,
        },
    )
    inputs.append(
        (
            "refinement_65",
            65,
            "previously normal; final tail not assessed",
            files,
            stop,
            trace,
        )
    )

    torch.set_num_threads(4)
    results: dict = {}
    decoded: dict = {}
    with torch.inference_mode():
        codec = wrapper.Qwen3TTSTokenizer.from_pretrained(
            str(token_dir),
            device_map="cpu",
            dtype=torch.float32,
            local_files_only=True,
            attn_implementation="eager",
        )
        ref_wav, source_hz = sf.read(reference, dtype="float32")
        ref = codec.encode([ref_wav], sr=source_hz).audio_codes[0]
        hz = codec.get_output_sample_rate()
        codec_model = codec.model
        if not isinstance(codec_model, decoder.Qwen3TTSTokenizerV2Model):
            raise ValueError("the verified 12 Hz codec model is required")
        hop = codec_model.decode_upsample_rate
        if ref.ndim != 2 or ref.shape[1] != 16 or hz != 24000 or hop != 1920:
            raise ValueError("unexpected frozen codec geometry")
        for name, seed, listening, refs, stop, trace in inputs:
            paths, bound = {}, {}
            for key, entry in refs.items():
                paths[key], bound[key] = verify(workspace, entry)
            pcm = np.load(paths["pcm"], allow_pickle=False)
            codes = np.load(paths["codes"], allow_pickle=False)
            acoustic, rate = sf.read(paths["wav"], dtype="float32")
            if (
                codes.ndim != 2
                or codes.shape[1] != 16
                or not np.issubdtype(codes.dtype, np.integer)
                or codes.min() < 0
                or codes.max() >= 2048
                or stop["stop_reason"] != "EOS"
                or stop["complete_audio_frames"] != len(codes)
                or stop["codec_frame_token_ids"] != codes[:, 0].tolist()
                or rate != hz
                or not np.isfinite(pcm).all()
                or pcm.ndim != 1
                or pcm.shape != acoustic.shape
                or not np.array_equal(
                    np.clip(np.floor(pcm.astype(np.float64) * 32768), -32768, 32767)
                    / 32768,
                    acoustic,
                )
            ):
                raise ValueError(f"invalid or changed PCM/WAV/code relation: {name}")
            print(
                f"Validated {name}: {len(codes)} frames, {len(pcm)} samples", flush=True
            )

            key = bound["codes"]["sha256"]
            if key not in decoded:
                matrix = torch.cat((ref, torch.from_numpy(codes).long()))
                wave, fs = codec.decode([{"audio_codes": matrix}])
                raw = (
                    codec_model.decoder.chunked_decode(
                        matrix.unsqueeze(0).transpose(1, 2)
                    )[0, 0]
                    .detach()
                    .numpy()
                )
                max_samples = int((matrix[:, 0] > 0).sum()) * hop
                trim = min(max_samples, len(raw))
                cut = int(len(ref) / len(matrix) * len(wave[0]))
                if fs != hz or len(wave[0]) != trim:
                    raise ValueError(
                        f"wrapper {len(wave[0])} vs {trim}, sample rate {fs} vs {hz}"
                    )
                diff = float(np.max(np.abs(raw[:trim] - wave[0])))
                if diff > 1e-5:
                    raise ValueError(f"raw/public prefix mismatch: max abs {diff}")
                # Same decoder, unchanged complete target codes. Only storage
                # slicing differs. No WAV or synthetic suffix is emitted.
                extra_end = raw[trim:]
                decoded[key] = (
                    wave[0][cut:],
                    {
                        "wrapper_ref_cut_samples": cut,
                        "nominal_icl_ref_samples": len(ref) * hop,
                        "raw_length_samples": len(raw),
                        "nominal_raw_length_samples": len(matrix) * hop,
                        "nominal_minus_raw_samples": len(matrix) * hop - len(raw),
                        "c0_gt_zero_sample_limit": max_samples,
                        "codec_length_samples_after_c0_gt_zero": trim,
                        "raw_vs_public_prefix_max_abs": diff,
                        "terminal_samples_removed_by_count_rule": len(extra_end),
                        "terminal_removed_rms_dbfs": db(rms(extra_end))
                        if len(extra_end)
                        else None,
                        "raw_after_same_ref_cut": envelope(raw[cut:], hz),
                        "length_rule": "count c0 > 0 on ref+target, times hop",
                    },
                )
            reconstruction, diagnostics = decoded[key]
            row = {
                "seed": seed,
                "prior_human_observation": listening,
                "source_trace": trace,
                "artifacts": bound,
                "target_frames": len(codes),
                "target_nonpositive_c0_indices": np.flatnonzero(
                    codes[:, 0] <= 0
                ).tolist(),
                "archive_eos": stop["stop_reason"],
                "archive": envelope(pcm, hz),
                "cpu_wrapper": envelope(reconstruction, hz),
                "cpu_wrapper_vs_archive": compare(pcm, reconstruction),
                "cpu_decoder": diagnostics,
            }
            results[name] = row
            lost = diagnostics["terminal_samples_removed_by_count_rule"]
            corr = row["cpu_wrapper_vs_archive"]["pearson"]
            print(f"{name}: end crop {lost} samples, archive r={corr}", flush=True)
    return {
        "scope": "CPU archived-code probe; no synthesis or listening verdict",
        "runtime": {
            "torch": torch.__version__,
            "device": "cpu",
            "dtype": "float32",
            "threads": 4,
        },
        "source_sha256": source_files,
        "codec_assets_sha256": expected_codec,
        "reference": reference_binding,
        "listened_w2_copies": packet_bindings,
        "sample_rate": hz,
        "hop_samples": hop,
        "cpu_reference_frames": len(ref),
        "cpu_reference_nonpositive_c0_indices": torch.where(ref[:, 0] <= 0)[0].tolist(),
        "independent_72_matches_w2_no_op": all(
            results["independent_72"]["artifacts"][k]["sha256"]
            == results["w2_no-op"]["artifacts"][k]["sha256"]
            for k in KEYS
        ),
        "independent_65_matches_refinement_65": all(
            results["independent_65"]["artifacts"][k]["sha256"]
            == results["refinement_65"]["artifacts"][k]["sha256"]
            for k in KEYS
        ),
        "results": results,
    }


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--workspace", required=True, type=Path)
    cli.add_argument("--output", required=True, type=Path)
    args = cli.parse_args()
    workspace = args.workspace.resolve(strict=True)
    output = args.output.resolve()
    if (
        os.environ.get("CUDA_VISIBLE_DEVICES") != "-1"
        or workspace / ".tmp/base-acceptance" not in output.parents
        or output.exists()
    ):
        raise ValueError("hide CUDA and select a fresh primary acceptance output")
    report = audit(workspace)
    output.parent.mkdir(parents=True, exist_ok=True)
    with output.open("x", encoding="utf-8") as handle:
        json.dump(report, handle, ensure_ascii=False, indent=2, allow_nan=False)
        handle.write("\n")
