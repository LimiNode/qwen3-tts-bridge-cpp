"""Replay a frozen real Predictor on already captured Talker states, CPU only."""

from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
from types import SimpleNamespace

from qwen_predictor_probe import (
    predictor_logits,
    predictor_parity,
    residual_kl,
    residual_nll,
)
from research_qwen_gradients import audio_kl, eos_log_odds
from source_lab_identity import resident_tensor_identity, sha256

STAGE = "astra-causal-stage1-cmp50hx-20261130"
HYBRID = "astra-lora-hybrids-cmp50hx-20261130"
INVENTORIES = {
    STAGE: "d3f73e86b4585a123b8c6dae3b57250c8ed71db8422146f0c9b49500e9b19e3e",
    HYBRID: "9abd49a07c7c20a24b4d2e3c9e0bf56ae17d277fa352f3aac85f0570f9778c2c",
}
IDENTITY = "7a960e9647910ce4d848f871646ed5496dada8de28bb450c7cdabcb04b6520c1"
SOURCE = "9c5b54d9435604c6cbfda0fbbaeb77d4c959b0f95592b00f40c507f5364ede38"


def checked_json(path: Path, expected: str) -> dict:
    if sha256(path) != expected:
        raise ValueError(f"identity mismatch: {path}")
    return json.loads(path.read_text(encoding="utf-8"))


def predictor_from_shards(identities: dict):
    import torch  # type: ignore[import-not-found]
    from qwen_tts.core.models import modeling_qwen3_tts as qwen  # type: ignore
    from qwen_tts.core.models.configuration_qwen3_tts import (
        Qwen3TTSTalkerConfig,  # type: ignore
    )
    from safetensors import safe_open  # type: ignore

    if sha256(Path(qwen.__file__)) != SOURCE:
        raise ValueError("unqualified Qwen Predictor source")
    base = identities["base"]
    directory = Path(base["model_dir"])
    cfg = checked_json(
        directory / "config.json", base["auxiliary"]["config.json"]["sha256"]
    )
    config = Qwen3TTSTalkerConfig(**cfg["talker_config"])
    config.code_predictor_config._attn_implementation = "eager"
    predictor = (
        qwen.Qwen3TTSTalkerCodePredictorModelForConditionalGeneration(
            config.code_predictor_config, config
        )
        .float()
        .eval()
        .requires_grad_(False)
    )
    embedding = torch.nn.Embedding(
        config.vocab_size, config.hidden_size
    ).requires_grad_(False)
    tensors = {
        "talker.code_predictor." + k: v for k, v in predictor.state_dict().items()
    }
    tensors["talker.model.codec_embedding.weight"] = embedding.weight
    expected_names = {
        k for k in base["tensors"] if k.startswith("talker.code_predictor.")
    }
    if set(tensors) != expected_names | {"talker.model.codec_embedding.weight"}:
        raise ValueError("incomplete Predictor model")
    for key, target in tensors.items():
        expected = base["tensors"][key]
        if any(identities[s]["tensors"][key] != expected for s in ("cf", "ru-stress")):
            raise ValueError(f"Predictor swap would also change weights: {key}")
        with safe_open(str(directory / base["weight_map"][key]), framework="pt") as f:
            tensor = f.get_tensor(key)
            if (
                resident_tensor_identity(tensor) != expected
                or tensor.shape != target.shape
            ):
                raise ValueError(f"source tensor mismatch: {key}")
            target.copy_(tensor.float())
    return SimpleNamespace(
        code_predictor=predictor, config=config, get_input_embeddings=lambda: embedding
    ), len(tensors)


def load_cell(folder: Path, files: dict, relative: str):
    import numpy as np  # type: ignore
    import torch  # type: ignore

    for name in ("scores.npz", "trace.json", "complete-codes.npy"):
        key = relative + "/" + name
        path = folder / key
        if (
            path.stat().st_size != files[key]["bytes"]
            or sha256(path) != files[key]["sha256"]
        ):
            raise ValueError(f"historical payload changed: {path}")
    path = folder / relative
    trace = json.loads((path / "trace.json").read_text(encoding="utf-8"))
    codes = torch.from_numpy(np.load(path / "complete-codes.npy", allow_pickle=False))
    with np.load(path / "scores.npz", allow_pickle=False) as scores:
        raw = torch.from_numpy(scores["raw_logits"])
        bits = torch.from_numpy(scores["normalized_hidden"])
    steps = len(codes) + 1
    if (
        bits.dtype != torch.uint8
        or bits.shape != (steps, 1, 1, 4096)
        or raw.shape != (steps, 3072)
        or codes.shape != (steps - 1, 16)
        or trace["stop"]["selected_token_ids"] != [*codes[:, 0].tolist(), 2150]
        or len(trace["inputs"]) != steps
    ):
        raise ValueError(f"invalid decision/frame alignment: {path}")
    return codes, bits.view(torch.bfloat16)[:-1, 0].float(), raw, trace["inputs"]


def run(root: Path) -> dict:
    import torch  # type: ignore

    root = root / ".tmp/base-acceptance"
    id_file = root / STAGE / "run-001/campaign/model-identities.json"
    with torch.inference_mode():
        talker, count = predictor_from_shards(checked_json(id_file, IDENTITY))
        groups = []
        parity_max = 0.0
        for campaign, inventory_hash in INVENTORIES.items():
            folder = root / campaign
            files = {
                f["path"]: f
                for f in checked_json(
                    folder / "artifact-manifest-001.json", inventory_hash
                )["files"]
            }
            prefix = campaign == STAGE
            states = (
                ("base", "beta035", "ru-stress", "cf")
                if prefix
                else ("base", "ru-stress", "hybrid-a", "hybrid-b")
            )
            for case in ("ru-no", "ru-ladno"):
                for history in ("base", "ru-stress", "cf") if prefix else ("base",):
                    base_codes = base_inputs = base_raw = base_pred = None
                    for state in states:
                        relative = (
                            f"run-002/campaign/matched-{state}-history-{history}-{case}"
                            if prefix
                            else f"run-001/campaign/forced-{state}-{case}-history-base"
                        )
                        codes, hidden, raw, inputs = load_cell(folder, files, relative)
                        if len(codes) != (
                            2 if prefix else {"ru-no": 11, "ru-ladno": 12}[case]
                        ):
                            raise ValueError(f"unexpected extent: {relative}")
                        if state == "base":
                            base_codes, base_inputs, base_raw = codes, inputs, raw
                        elif (
                            base_codes is None
                            or not torch.equal(codes, base_codes)
                            or inputs != base_inputs
                        ):
                            raise ValueError(
                                "cross-state history or decoder input mismatch"
                            )
                        pred = predictor_logits(talker, hidden, codes)
                        parity = predictor_parity(
                            pred,
                            predictor_logits(talker, hidden, codes, sequential=True),
                        )
                        if parity["max_abs_logits"] > 0.001:
                            raise ValueError(
                                f"CPU replay mismatch: {relative}: {parity}"
                            )
                        parity_max = max(parity_max, parity["max_abs_logits"])
                        if state == "base":
                            base_pred = pred
                        if base_raw is None or base_pred is None:
                            raise ValueError(
                                "the matched Base donor must be scored first"
                            )
                        kl = residual_kl(base_pred, pred)
                        if state == "base" and kl.abs().max().item() > 1e-6:
                            raise ValueError("self KL control failed")
                        ids = range(2048)
                        groups.append(
                            {
                                "campaign": campaign,
                                "path": relative,
                                "case": case,
                                "history": history,
                                "state": state,
                                "full_base_history": not prefix,
                                "frames": len(codes),
                                "cpu_parity_max_abs": parity["max_abs_logits"],
                                "residual_kl_by_frame_book": kl.tolist(),
                                "residual_nll_by_frame_book": residual_nll(
                                    pred, codes
                                ).tolist(),
                                "talker_audio_kl_by_decision": [
                                    audio_kl(b, r, 2150, ids).item()
                                    for b, r in zip(base_raw, raw, strict=True)
                                ],
                                "talker_eos_log_odds_by_decision": [
                                    eos_log_odds(r, 2150, ids).item() for r in raw
                                ],
                            }
                        )
    return {
        "scope": "CPU FP32 Predictor; archived CMP BF16 hidden and Talker logits; "
        "matched teacher forcing only, no free generation or acoustic quality rating",
        "torch_version": torch.__version__,
        "qwen_model_source_sha256": SOURCE,
        "exact_bf16_tensors_before_fp32_cast": count,
        "identity_sha256": IDENTITY,
        "source_inventories_sha256": INVENTORIES,
        "parity_max_abs_logit": parity_max,
        "groups": groups,
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--workspace", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    if os.environ.get("CUDA_VISIBLE_DEVICES") != "-1":
        raise ValueError("hide CUDA for the archived CPU experiment")
    allowed = args.workspace.resolve() / ".tmp/base-acceptance"
    if allowed not in args.output.resolve().parents or args.output.exists():
        raise ValueError("new local research output required")
    import torch  # type: ignore

    torch.set_num_threads(4)
    result = run(args.workspace.resolve(strict=True))
    args.output.parent.mkdir(exist_ok=True, parents=True)
    with args.output.open("x", encoding="utf-8") as stream:
        json.dump(result, stream, allow_nan=False, separators=(",", ":"))
