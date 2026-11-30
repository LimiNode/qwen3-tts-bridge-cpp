"""Produce a compact, reproducible RU-stress LoRA weight-space inventory.

This tool is deliberately descriptive.  Norms, cosine similarity, singular
values, or codec/EOS rows are not causal rankings.  It reads safetensors only,
never mutates a checkpoint, and records the exact input identities.
"""

from __future__ import annotations

import argparse
import hashlib
import importlib.util
import json
from pathlib import Path
from typing import Any

import torch
from safetensors import safe_open


def _load_merger() -> Any:
    path = Path(__file__).with_name("merge-russian-stress-lora.py")
    spec = importlib.util.spec_from_file_location("merge_russian_stress_lora", path)
    if spec is None or spec.loader is None:
        raise RuntimeError("cannot load merger helper")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        while block := stream.read(1024 * 1024):
            digest.update(block)
    return digest.hexdigest()


def _files(root: Path) -> dict[str, Path]:
    monolith = root / "model.safetensors"
    if monolith.is_file():
        with safe_open(str(monolith), framework="pt") as handle:
            return {key: monolith for key in handle.keys()}
    index_path = root / "model.safetensors.index.json"
    if not index_path.is_file():
        raise FileNotFoundError(f"no model.safetensors or index in {root}")
    index = json.loads(index_path.read_text(encoding="utf-8"))
    weight_map = index.get("weight_map")
    if not isinstance(weight_map, dict):
        raise ValueError(f"invalid safetensors index: {index_path}")
    return {str(key): root / str(value) for key, value in weight_map.items()}


def _get(mapping: dict[str, Path], key: str) -> torch.Tensor:
    path = mapping[key]
    with safe_open(str(path), framework="pt") as handle:
        return handle.get_tensor(key)


def _raw_hash(tensor: torch.Tensor) -> str:
    raw = tensor.detach().cpu().contiguous().view(torch.uint8).numpy().tobytes()
    return hashlib.sha256(raw).hexdigest()


def _cosine(left: torch.Tensor, right: torch.Tensor) -> float:
    left = left.float().reshape(-1)
    right = right.float().reshape(-1)
    denominator = float(left.norm().item() * right.norm().item())
    return (
        0.0
        if denominator == 0.0
        else float(torch.dot(left, right).item() / denominator)
    )


def _row_inventory(mapping: dict[str, Path], key: str, eos_id: int) -> dict[str, Any]:
    tensor = _get(mapping, key)
    result: dict[str, Any] = {
        "key": key,
        "shape": list(tensor.shape),
        "dtype": str(tensor.dtype),
    }
    if tensor.ndim == 2 and eos_id < tensor.shape[0]:
        row = tensor[eos_id].float()
        result["eos_row"] = {
            "index": eos_id,
            "norm": float(row.norm().item()),
            "max_abs": float(row.abs().max().item()),
            "raw_sha256": _raw_hash(tensor[eos_id]),
        }
    return result


def _rank_singular_values(
    a: torch.Tensor, b: torch.Tensor, scale: float
) -> list[float]:
    """Compute the non-zero singular spectrum through a rank-sized core."""
    # B @ A = QB (RB @ RA.T) QA.T, where the QR factors have only r columns.
    _, rb = torch.linalg.qr(b, mode="reduced")
    _, ra = torch.linalg.qr(a.transpose(0, 1), mode="reduced")
    values = torch.linalg.svdvals((rb @ ra.transpose(0, 1)) * scale)
    return [float(value) for value in values[:16].tolist()]


def inventory(
    base_dir: Path, adapter_dir: Path, output: Path, cf_dir: Path | None = None
) -> dict[str, Any]:
    merger = _load_merger()
    base = _files(base_dir)
    adapter_path = adapter_dir / "adapter.safetensors"
    pairs = merger._pair_lora_tensors(adapter_path, merger.EXPECTED_LORA_PAIRS)
    adapter_sha = _sha256(adapter_path)
    target_keys = {f"talker.model.{stem}.weight" for stem in pairs}
    targets: list[dict[str, Any]] = []
    adapter_metadata = json.loads(
        (adapter_dir / "adapter.json").read_text(encoding="utf-8")
    )
    rank, alpha = merger._validate_provenance(
        adapter_metadata, merger.EXPECTED_BASE_REVISION
    )
    scale = alpha / rank
    with safe_open(str(adapter_path), framework="pt") as adapter:
        for stem, (a_key, b_key) in sorted(pairs.items()):
            base_key = f"talker.model.{stem}.weight"
            base_tensor = _get(base, base_key)
            a = adapter.get_tensor(a_key).float()
            b = adapter.get_tensor(b_key).float()
            raw_delta = torch.matmul(b, a) * scale
            effective = raw_delta.to(dtype=base_tensor.dtype)
            cast_value = (base_tensor.float() + raw_delta).to(dtype=base_tensor.dtype)
            changed = cast_value != base_tensor
            targets.append(
                {
                    "tensor": base_key,
                    "shape": list(base_tensor.shape),
                    "base_dtype": str(base_tensor.dtype),
                    "raw_delta_norm": float(raw_delta.norm().item()),
                    "effective_delta_norm": float(effective.norm().item()),
                    "relative_norm_vs_base": float(
                        raw_delta.norm().item()
                        / max(base_tensor.float().norm().item(), 1e-30)
                    ),
                    "bf16_cast_changed_elements": int(changed.sum().item()),
                    "bf16_cast_max_abs_error": float(
                        (
                            cast_value.float() - (base_tensor.float() + raw_delta)
                        )
                        .abs()
                        .max()
                        .item()
                    ),
                    "cosine_base_delta": _cosine(base_tensor, raw_delta),
                    "rank16_singular_values": _rank_singular_values(a, b, scale),
                }
            )
    non_target_hash = hashlib.sha256()
    non_target_count = 0
    for key in sorted(base):
        if key in target_keys:
            continue
        tensor = _get(base, key)
        non_target_hash.update(key.encode("utf-8"))
        non_target_hash.update(_raw_hash(tensor).encode("ascii"))
        non_target_count += 1
    codec_rows = [
        _row_inventory(base, key, 2150)
        for key in sorted(base)
        if "codec_head" in key and len(_get(base, key).shape) == 2
    ]
    result: dict[str, Any] = {
        "schema_version": 1,
        "scope": "research_only_weight_space_inventory_not_causal",
        "base_dir": str(base_dir.resolve()),
        "adapter_dir": str(adapter_dir.resolve()),
        "base_model_sha256": _sha256(base_dir / "model.safetensors")
        if (base_dir / "model.safetensors").is_file()
        else _sha256(base_dir / "model.safetensors.index.json"),
        "adapter_sha256": adapter_sha,
        "rank": rank,
        "alpha": alpha,
        "scale": scale,
        "target_count": len(targets),
        "targets": targets,
        "non_target_count": non_target_count,
        "non_target_identity_sha256": non_target_hash.hexdigest(),
        "codec_head_rows": codec_rows,
        "cf_comparison": None,
    }
    if cf_dir is not None:
        cf = _files(cf_dir)
        comparisons = []
        for key in sorted(set(base).intersection(cf)):
            left = _get(base, key).float()
            right = _get(cf, key).float()
            if left.shape != right.shape:
                continue
            delta = right - left
            comparisons.append(
                {
                    "tensor": key,
                    "shape": list(left.shape),
                    "delta_norm": float(delta.norm().item()),
                    "relative_norm_vs_base": float(
                        delta.norm().item() / max(left.norm().item(), 1e-30)
                    ),
                    "is_lora_target": key in target_keys,
                }
            )
        result["cf_comparison"] = {
            "cf_dir": str(cf_dir.resolve()),
            "tensor_count": len(comparisons),
            "tensors": comparisons,
        }
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(
        json.dumps(result, indent=2, ensure_ascii=False) + "\n", encoding="utf-8"
    )
    return result


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--base-dir", type=Path, required=True)
    parser.add_argument("--adapter-dir", type=Path, required=True)
    parser.add_argument("--cf-dir", type=Path)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    inventory(args.base_dir, args.adapter_dir, args.output, args.cf_dir)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
