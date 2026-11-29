from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path

import numpy as np
import soundfile as sf
import torch

from qwen_tts import Qwen3TTSModel


TEXTS = [
    ("ru-yes", "Да."),
    ("ru-no", "Нет."),
    ("ru-ladno", "Ладно."),
    ("en-all-right", "All right."),
    ("ru-mgu-long", "МГУ находится в Москве. Инженер проверил USB-порт, GPS и новый процессор."),
    ("ru-stress", "Он произнёс слово за́мок, а затем слово замо́к."),
]
REFERENCE_TEXT = (
    "Я твой слуга, я твой работник. Жёлтый луч мягко лёг на шестерёнки; "
    "внизу щёлкнуло реле, сверху загудел вентилятор. Быстро проверь связь, "
    "цифры, шум и каждую новую команду"
)


def run(model_dir: Path, reference: Path, output_dir: Path, seed: int) -> dict:
    output_dir.mkdir(parents=True, exist_ok=True)
    started = time.perf_counter()
    tts = Qwen3TTSModel.from_pretrained(
        str(model_dir),
        device_map="cuda:0",
        dtype=torch.bfloat16,
        low_cpu_mem_usage=True,
        offload_state_dict=True,
    )
    prompt = tts.create_voice_clone_prompt(
        ref_audio=str(reference), ref_text=REFERENCE_TEXT, x_vector_only_mode=False
    )
    original_generate = tts.model.generate
    traces: list[dict] = []

    def traced_generate(*args, **kwargs):
        codes, hidden = original_generate(*args, **kwargs)
        for index, code in enumerate(codes):
            first = code[:, 0].detach().cpu().tolist() if code.ndim == 2 else []
            traces.append(
                {
                    "index": index,
                    "frames": int(code.shape[0]),
                    "first_codebook_eos": bool(
                        first and first[-1] == tts.model.config.talker_config.codec_eos_token_id
                    ),
                    "eos_token_id": int(tts.model.config.talker_config.codec_eos_token_id),
                }
            )
        return codes, hidden

    tts.model.generate = traced_generate
    results: list[dict] = []
    for name, text in TEXTS:
        torch.manual_seed(seed)
        started_case = time.perf_counter()
        wavs, sample_rate = tts.generate_voice_clone(
            text=text,
            language="Russian" if name != "en-all-right" else "English",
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
            max_new_tokens=512,
        )
        wav = np.asarray(wavs[0])
        path = output_dir / f"{name}.wav"
        sf.write(path, wav, sample_rate)
        trace = traces[-1] if traces else {}
        results.append(
            {
                "name": name,
                "text": text,
                "wav": path.name,
                "sample_rate": sample_rate,
                "samples": int(wav.shape[0]),
                "duration_seconds": float(wav.shape[0] / sample_rate),
                "rms": float(np.sqrt(np.mean(np.square(wav.astype(np.float64))))),
                "generation_seconds": time.perf_counter() - started_case,
                "trace": trace,
            }
        )
    return {
        "model_dir": str(model_dir),
        "seed": seed,
        "reference": str(reference),
        "load_and_run_seconds": time.perf_counter() - started,
        "results": results,
    }


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8", errors="backslashreplace")
    parser = argparse.ArgumentParser()
    parser.add_argument("--model-dir", type=Path, required=True)
    parser.add_argument("--reference", type=Path, required=True)
    parser.add_argument("--output-dir", type=Path, required=True)
    parser.add_argument("--seed", type=int, default=64)
    args = parser.parse_args()
    receipt = run(args.model_dir, args.reference, args.output_dir, args.seed)
    (args.output_dir / "results.json").write_text(
        json.dumps(receipt, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    print(json.dumps(receipt, ensure_ascii=False, indent=2))
