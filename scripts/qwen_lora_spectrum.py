"""CPU qualification of the candidate's spectral edit on three real RU targets.

Preselected same-shape O projections at layers 1, 14 and 27. Compare top,
second and reverse-top directions at the same pre-rounding Frobenius norm
(0.10 * sigma[1]); no selection, inference, or checkpoint writes. Run from
the research worktree with --artifact-root <primary-checkout> --adapter <file>.
"""

from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path
from typing import Any

FROZEN_LAYERS = (1, 14, 27)
REPORTS = Path(__file__).resolve().parents[1] / "docs" / "reports"


def _digest(path: Path) -> str:
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def _read_bound(path: Path, expected: str) -> dict:
    if _digest(path) != expected:
        raise ValueError(f"source hash differs: {path.name}")
    return json.loads(path.read_bytes())


def measure(
    base: Any, b: Any, a: Any, scale: float, historical_s: list, edits: Any
) -> dict:
    """Verify directions against the actual scaled delta and one-round anchor."""
    import torch  # type: ignore[import-not-found]

    if base.device.type != "cpu" or base.dtype != torch.bfloat16:
        raise ValueError("the reference tensor must be CPU BF16")
    basis = edits.spectral_basis(b, a, scale)
    u, s, vh = basis
    raw_delta = (b.float() @ a.float()) * scale
    denom = torch.linalg.vector_norm(raw_delta)
    reconstruction = float(torch.linalg.vector_norm((u * s) @ vh - raw_delta) / denom)
    rank = int((s > (torch.finfo(s.dtype).eps * max(raw_delta.shape) * s[0])).sum())
    old_s = torch.tensor(historical_s, dtype=s.dtype)
    torch.testing.assert_close(s, old_s, rtol=2e-5, atol=1e-8)
    # Verify both singular equations, independent of QR/core implementation.
    left = float(torch.linalg.vector_norm(raw_delta @ vh.T - u * s) / denom)
    right = float(torch.linalg.vector_norm(raw_delta.T @ u - vh.T * s) / denom)
    if max(left, right, reconstruction) > 2e-5 or rank != a.shape[0]:
        raise ValueError("directions fail the real factor reconstruction or rank test")

    anchor = (base.float() + raw_delta * 0.35).to(base.dtype)
    if not torch.equal(edits.materialize(base, b, a, scale, 0, basis, 0), anchor):
        raise ValueError("spectral no-op differs from the direct beta=.35 merge")
    norm = float(0.10 * s[1])
    alternatives = {}
    for label, index, sign in (("top", 0, 1), ("second", 1, 1), ("reverse", 0, -1)):
        step = sign * norm / float(s[index])
        effective = edits.materialize(base, b, a, scale, step, basis, index)
        # Alternate construction: perform the scalar/outer product in float64,
        # then compare directions using the BF16 result actually returned.
        ideal = sign * norm * torch.outer(u[:, index].double(), vh[index].double())
        actual = effective.float() - anchor.float()
        magnitude = float(torch.linalg.vector_norm(actual))
        if not (magnitude > 0):
            raise ValueError("nonzero intervention vanished in resident dtype")
        alignment = float((ideal * actual).sum() / (ideal.norm() * magnitude))
        if not (alignment > 0):
            raise ValueError(
                "the materialized edit does not follow its signed direction"
            )
        alternatives[label] = {
            "index": index,
            "coefficient_change": step,
            "fp32_design_norm": norm,
            "bf16_realized_norm": magnitude,
            "cosine_realized_vs_requested": alignment,
            "elements_changed_vs_anchor": int(torch.count_nonzero(actual)),
        }
    return {
        "shape": list(base.shape),
        "rank_at_fp32_resolution": rank,
        "top_two_singular_values_scaled": s[:2].tolist(),
        "reconstruction_relative_frobenius": reconstruction,
        "left_right_relative_residuals": [left, right],
        "anchor_tensor_exact": True,
        "alternatives": alternatives,
    }


def qualify(artifact_root: Path, adapter: Path) -> dict:
    """Hash-bind all inputs and map only the three required checkpoint shards."""
    import qwen_codebook_candidate as edits
    import torch  # type: ignore[import-not-found]
    from safetensors import safe_open  # type: ignore[import-not-found]

    inventory = json.loads(
        (REPORTS / "astra-causal-weight-inventory-20261130.json").read_bytes()
    )
    recorded = _read_bound(
        artifact_root / inventory["source"], inventory["source_sha256"]
    )
    if _digest(adapter) != recorded["adapter_sha256"]:
        raise ValueError("not the adapter from the original inventory")
    receipt = json.loads(
        (REPORTS / "astra-causal-stage1-cmp50hx-20261130.json").read_bytes()
    )
    binding = next(
        x
        for x in receipt["artifacts"]
        if x["path"].endswith("identity-preflight-002/model-identities.json")
    )
    identity = _read_bound(artifact_root / binding["path"], binding["sha256"])["base"]
    directory = Path(identity["model_dir"])
    index = _read_bound(
        directory / "model.safetensors.index.json", identity["index_sha256"]
    )
    history = {row["tensor"]: row for row in recorded["targets"]}
    output = {
        "adapter_sha256": recorded["adapter_sha256"],
        "inventory_sha256": inventory["source_sha256"],
        "base_manifest_sha256": binding["sha256"],
        "targets": {},
    }
    with safe_open(str(adapter), framework="pt", device="cpu") as factors:
        for layer in FROZEN_LAYERS:
            stem = f"layers.{layer}.self_attn.o_proj"
            target = f"talker.model.{stem}.weight"
            with safe_open(
                str(directory / index["weight_map"][target]),
                framework="pt",
                device="cpu",
            ) as shard:
                w = shard.get_tensor(target)
                expected = identity["tensors"][target]
                digest = hashlib.sha256(
                    w.contiguous().view(torch.uint8).numpy()
                ).hexdigest()
                if list(w.shape) != expected["shape"] or digest != expected["sha256"]:
                    raise ValueError(
                        "pristine target differs from the verified manifest"
                    )
                output["targets"][target] = measure(
                    w,
                    factors.get_tensor(f"{stem}.lora_B.weight"),
                    factors.get_tensor(f"{stem}.lora_A.weight"),
                    recorded["scale"],
                    history[target]["rank16_singular_values"],
                    edits,
                )
    return output


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--artifact-root", type=Path, required=True)
    parser.add_argument("--adapter", type=Path, required=True)
    args = parser.parse_args()
    print(json.dumps(qualify(args.artifact_root, args.adapter), indent=2))
