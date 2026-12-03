"""Compile bounded CPU supervision from reviewed audio, without decoding WAVs."""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import shutil
import sys
from pathlib import Path
from typing import Any

from qwen_codebook_campaign import _compare_geometry
from qwen_corrective_lora import MAX_EXAMPLES, MAX_FRAMES, cpu_anchor
from research_qwen_causal import ForwardAudit
from research_qwen_gradients import DecoderInputTape, forward_tape_rows
from research_qwen_replay import ForcedCodecHistory, MatchedHistory

MAX_PREFILL = 384
MAX_WAV_BYTES = 16 * 1024**2


def bound_input(workspace: Path, parent: Path, record: dict) -> Path:
    """Resolve and verify a local path without accepting absolute or escaped inputs."""
    relative = Path(record["path"])
    if relative.is_absolute() or relative.drive or ".." in relative.parts:
        raise ValueError(f"non-portable dataset path: {relative}")
    path = (parent / relative).resolve(strict=True)
    if parent not in path.parents or workspace not in path.parents:
        raise ValueError("dataset artifact escaped the local manifest/workspace")
    if not 44 < path.stat().st_size <= MAX_WAV_BYTES:
        raise ValueError("invalid bounded WAV size")
    if digest(path) != record["sha256"]:
        raise ValueError(f"dataset SHA-256 mismatch: {path.name}")
    return path


def digest(path: Path) -> str:
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def capture(tts: Any, prompt: Any, text: str, history: MatchedHistory) -> tuple:
    """Use the pinned wrapper's aligned ICL inputs, stopping before codec decode."""
    import torch  # type: ignore[import-not-found]

    talker = tts.model.talker
    decisions = history.frames + 1
    if any(p.device.type != "cpu" for p in tts.model.parameters()):
        raise ValueError("corrective teacher compilation is CPU-only")
    tts._validate_languages(["Russian"])
    if (
        len(prompt) != 1
        or not prompt[0].icl_mode
        or prompt[0].ref_code is None
        or not prompt[0].ref_text
    ):
        raise ValueError("single-lane aligned ICL prompt required")
    target_ids = tts._tokenize_texts([tts._build_assistant_text(text)])
    reference_ids = tts._tokenize_texts([tts._build_ref_text(prompt[0].ref_text)])
    if (
        sum(t.shape[-1] for t in (target_ids[0], reference_ids[0]))
        + prompt[0].ref_code.shape[0]
        + 16
        > MAX_PREFILL
    ):
        raise ValueError("prompt exceeds CPU smoke prefill budget")
    with (
        torch.inference_mode(),
        DecoderInputTape(talker, max_calls=decisions) as tape,
        ForwardAudit(talker, max_calls=decisions) as audit,
        ForcedCodecHistory(talker, history) as forced,
    ):
        codes, _ = tts.model.generate(
            input_ids=target_ids,
            ref_ids=reference_ids,
            voice_clone_prompt=tts._prompt_items_to_voice_clone_prompt(prompt),
            languages=["Russian"],
            non_streaming_mode=False,
            **tts._merge_generate_kwargs(
                do_sample=False,
                subtalker_dosample=False,
                max_new_tokens=decisions,
            ),
        )
    if (
        len(codes) != 1
        or not torch.equal(codes[0].cpu(), history.values)
        or not forced.summary()["all_codebooks_exact"]
        or len(tape.steps) != decisions
        or len(audit.logits) != decisions
        or tape.steps[0]["inputs_embeds"].shape[-2] > MAX_PREFILL
    ):
        raise ValueError("failed complete-codebook/terminal/conditioning verification")
    with torch.no_grad():
        replay = forward_tape_rows(talker, tape, set(range(decisions)))
    for i, (row, hidden) in replay.items():
        if not torch.equal(row.cpu(), audit.logits[i]) or not torch.equal(
            hidden.cpu(), audit.normalized[i]
        ):
            raise ValueError(f"compiled decoder tape does not reproduce decision {i}")
    return tape, audit.inputs


def tape_payload(tape: DecoderInputTape, prefix: str, tensors: dict) -> dict:
    import torch  # type: ignore[import-not-found]

    scalar_steps = []
    for i, record in enumerate(tape.steps):
        scalars = {}
        for key, value in record.items():
            if torch.is_tensor(value):
                tensors[f"{prefix}.{i}.{key}"] = value.detach().cpu().contiguous()
            else:
                scalars[key] = value
        scalar_steps.append(scalars)
    return {"steps": scalar_steps, "cache_lengths": tape.cache_lengths}


def compile_example(
    tts: Any,
    workspace: Path,
    dataset: Path,
    example: dict,
) -> tuple[dict, dict]:
    import numpy as np  # type: ignore[import-not-found]
    import soundfile as sf  # type: ignore[import-not-found]
    import torch  # type: ignore[import-not-found]

    wavs = []
    for field in ("audio", "reference"):
        path = bound_input(workspace, dataset.parent, example[field])
        info = sf.info(path)
        if (
            info.format != "WAV"
            or info.channels != 1
            or info.frames < 1
            or not 8_000 <= info.samplerate <= 96_000
            or info.duration > (5.0 if field == "audio" else 20.0)
        ):
            raise ValueError(f"invalid {field} PCM or smoke duration: {path.name}")
        audio, rate = sf.read(path, dtype="float32")
        if not np.isfinite(audio).all() or not np.any(audio):
            raise ValueError(f"invalid or silent dataset {field}: {path.name}")
        wavs.append((audio, rate))
    with torch.inference_mode():
        (raw,) = tts.model.speech_tokenizer.encode(
            wavs[0][0], sr=wavs[0][1]
        ).audio_codes
        prompt = tts.create_voice_clone_prompt(
            ref_audio=wavs[1], ref_text=example["ref_text"], x_vector_only_mode=False
        )
    history = MatchedHistory(raw.to("cpu", dtype=torch.int64, copy=True))
    if history.frames > MAX_FRAMES:
        raise ValueError(f"target requires at most {MAX_FRAMES} complete codec frames")
    correct, inputs = capture(tts, prompt, example["text"], history)
    tensors = {"codes": history.values.contiguous()}
    item = {key: example[key] for key in ("id", "split", "purpose", "text")}
    item["correct"] = tape_payload(correct, "correct", tensors)
    if example.get("wrong_text"):
        wrong, swapped = capture(tts, prompt, example["wrong_text"], history)
        _compare_geometry(inputs, swapped)
        item["wrong"] = tape_payload(wrong, "wrong", tensors)
        item["wrong_text"] = example["wrong_text"]
    return item, tensors


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--workspace", type=Path, required=True)
    parser.add_argument("--dataset", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    options = parser.parse_args()
    if (
        os.environ.get("CUDA_VISIBLE_DEVICES") != "-1"
        or sys.prefix == sys.base_prefix
        or not sys.flags.ignore_environment
        or not sys.flags.no_user_site
    ):
        raise ValueError("use locked lab venv with -E -s and CUDA_VISIBLE_DEVICES=-1")
    workspace = options.workspace.resolve(strict=True)
    dataset = options.dataset.resolve(strict=True)
    output = options.output.resolve()
    if output.exists() or workspace / ".tmp" / "base-acceptance" not in output.parents:
        raise ValueError(
            "new output directory under workspace .tmp/base-acceptance required"
        )
    if (
        workspace not in dataset.parents
        or not 0 < dataset.stat().st_size <= 4 * 1024**2
    ):
        raise ValueError(
            "bounded dataset manifest inside the machine-local workspace required"
        )
    if shutil.disk_usage(workspace).free < 2 * 1024**3:
        raise ValueError("preserve at least 2 GiB free disk")

    from qwen_corrective_corpus import validate_manifest

    dataset_id = digest(dataset)
    corpus = validate_manifest(dataset, expected_split="train")
    if not 1 <= len(corpus["examples"]) <= MAX_EXAMPLES:
        raise ValueError(f"expected 1–{MAX_EXAMPLES} reviewed train records")

    import torch  # type: ignore[import-not-found]
    from safetensors.torch import save_file

    compiled = []
    torch.set_num_threads(4)
    with cpu_anchor(workspace) as (tts, anchor):
        for example in corpus["examples"]:
            compiled.append(compile_example(tts, workspace, dataset, example))
    if digest(dataset) != dataset_id:
        raise ValueError("dataset manifest changed while compiling")
    output.mkdir(parents=True, exist_ok=False)
    examples = []
    for i, (row, tensors) in enumerate(compiled):
        file = output / f"teacher-{i:02d}.safetensors"
        save_file(tensors, file)
        row["payload"] = {
            "path": file.relative_to(workspace).as_posix(),
            "sha256": digest(file),
        }
        examples.append(row)
    manifest = output / "compiled.json"
    with manifest.open("x", encoding="utf-8", newline="\n") as f:
        json.dump(
            {
                "schema_version": 1,
                "dataset_manifest": {
                    "path": dataset.relative_to(workspace).as_posix(),
                    "sha256": dataset_id,
                },
                "anchor": anchor,
                "examples": examples,
            },
            f,
            ensure_ascii=False,
            indent=2,
            allow_nan=False,
        )
        f.write("\n")
    print(manifest)


if __name__ == "__main__":
    main()
