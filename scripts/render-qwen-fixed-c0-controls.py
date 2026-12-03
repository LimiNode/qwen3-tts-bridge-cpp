"""Render paired fixed-c0 diagnostic audio, not free speech or a weight edit."""

from __future__ import annotations

import argparse
import json
import os
import shutil
from pathlib import Path

from qwen_archived_predictor import (
    HYBRID,
    IDENTITY,
    INVENTORIES,
    STAGE,
    checked_json,
    load_cell,
    predictor_from_shards,
)
from source_lab_identity import sha256


def redraw(talker, hidden, codes):
    import torch  # type: ignore

    c0 = codes[:, :1]
    with torch.random.fork_rng(devices=[]):
        torch.default_generator.manual_seed(91803)
        predictor_input = torch.cat((hidden, talker.get_input_embeddings()(c0)), dim=1)
        rest = talker.code_predictor.generate(
            inputs_embeds=predictor_input,
            max_new_tokens=15,
            do_sample=True,
            top_k=50,
            top_p=1.0,
            temperature=0.9,
        )
    if rest.shape != codes[:, 1:].shape or rest.min() < 0 or rest.max() >= 2048:
        raise ValueError("invalid real Predictor rollout")
    return torch.cat((c0, rest), dim=1)


def render(workspace: Path, output: Path) -> None:
    import numpy as np  # type: ignore
    import soundfile as sf  # type: ignore
    import torch  # type: ignore
    from qwen_tts.inference.qwen3_tts_tokenizer import Qwen3TTSTokenizer  # type: ignore

    root = workspace / ".tmp/base-acceptance"
    if os.environ.get("CUDA_VISIBLE_DEVICES") != "-1" or root not in output.parents:
        raise ValueError("CPU only; use a new acceptance payload directory")
    ids = checked_json(
        root / STAGE / "run-001/campaign/model-identities.json", IDENTITY
    )
    history = root / HYBRID
    files = {
        f["path"]: f
        for f in checked_json(
            history / "artifact-manifest-001.json", INVENTORIES[HYBRID]
        )["files"]
    }
    ref = root / "native-r1-aa2770ec-20261120/voice/reference.wav"
    if (
        sha256(ref)
        != "90e5f7576991ea5b9f0a85e9109f7bd31ff667c4a12d58783a06c650796c3ca1"
    ):
        raise ValueError("aligned reference changed")
    tok_root = Path(ids["base"]["model_dir"]) / "speech_tokenizer"
    for path in tok_root.iterdir():
        if (
            path.is_file()
            and sha256(path)
            != ids["base"]["auxiliary"]["speech_tokenizer/" + path.name]["sha256"]
        ):
            raise ValueError(f"unverified codec file: {path.name}")
    output.mkdir(parents=True, exist_ok=False)
    packet = output / "listening-fixed-c0"
    packet.mkdir()
    shutil.copyfile(ref, packet / "00-reference.wav")
    result = {
        "scope": "CPU FP32, fixed Base c0 and full-history Talker input; "
        "ancestral residuals within each frame; never a free model correction",
        "listening": "not_assessed",
        "seed": 91803,
        "cases": {},
    }
    torch.set_num_threads(4)
    with torch.inference_mode():
        talker, _ = predictor_from_shards(ids)
        codec = Qwen3TTSTokenizer.from_pretrained(
            str(tok_root),
            device_map="cpu",
            dtype=torch.float32,
            local_files_only=True,
            attn_implementation="eager",
        )
        reference_audio, sr = sf.read(ref, dtype="float32")
        ref_codes = codec.encode([reference_audio], sr=sr).audio_codes[0]
        np.save(output / "ref-codes.npy", ref_codes.cpu().numpy(), allow_pickle=False)
        for i, case in enumerate(("ru-no", "ru-ladno")):
            tpl = "run-001/campaign/forced-{}-" + case + "-history-base"
            codes, bh, _, inputs = load_cell(history, files, tpl.format("base"))
            rc, rh, _, ri = load_cell(history, files, tpl.format("ru-stress"))
            if not torch.equal(rc, codes) or inputs != ri:
                raise ValueError("recipient history differs")
            anchor = redraw(talker, bh, codes)
            recipient = redraw(talker, rh, codes)
            if not torch.equal(redraw(talker, bh, codes), anchor):
                raise ValueError("paired Predictor sampling repeat failed")
            original = "run-001/campaign/free-base-" + case + "/audio.wav"
            own_codes = original.replace("audio.wav", "complete-codes.npy")
            if (
                sha256(history / original) != files[original]["sha256"]
                or sha256(history / own_codes) != files[own_codes]["sha256"]
                or not np.array_equal(
                    codes.numpy(), np.load(history / own_codes, allow_pickle=False)
                )
            ):
                raise ValueError("free control does not match the forced source")
            shutil.copyfile(
                history / original, packet / f"{1 + 4 * i:02}-{case}-original.wav"
            )
            expected_frames = sf.info(history / original).frames
            for j, (role, matrix) in enumerate(
                (
                    ("same-codes-decode", codes),
                    ("base-hidden", anchor),
                    ("ru-hidden", recipient),
                )
            ):
                basename = f"{2 + 4 * i + j:02}-{case}-{role}"
                np.save(
                    output / (basename + "-codes.npy"),
                    matrix.numpy(),
                    allow_pickle=False,
                )
                full = torch.cat((ref_codes, matrix), dim=0)
                waves, fs = codec.decode([{"audio_codes": full}])
                pcm = waves[0][int(len(ref_codes) / len(full) * len(waves[0])) :]
                if (
                    len(pcm) != expected_frames
                    or not np.isfinite(pcm).all()
                    or fs != 24000
                ):
                    raise ValueError("CPU codec duration/rate or numerical failure")
                np.save(output / (basename + "-pcm.npy"), pcm, allow_pickle=False)
                sf.write(packet / (basename + ".wav"), pcm, fs)
            result["cases"][case] = {
                "frames": len(codes),
                "original_control": original,
                "samples": expected_frames,
                "residual_code_changes_between_arms": int(
                    (anchor[:, 1:] != recipient[:, 1:]).sum()
                ),
                "repeat_exact": True,
            }
    result["files"] = [
        {
            "path": p.relative_to(output).as_posix(),
            "bytes": p.stat().st_size,
            "sha256": sha256(p),
        }
        for p in sorted(output.rglob("*"))
        if p.is_file()
    ]
    (output / "manifest.json").write_text(
        json.dumps(result, indent=2) + "\n", encoding="utf-8"
    )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--workspace", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    render(args.workspace.resolve(strict=True), args.output.resolve())
