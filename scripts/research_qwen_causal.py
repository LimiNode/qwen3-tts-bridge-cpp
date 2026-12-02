"""Auditing and measurements for bounded Qwen causal experiments, not inference.

Generation remains owned by the pinned Qwen/Transformers implementation. These
observers check actual decoder inputs and codec-head outputs; no cache is kept
between trajectories. Intermediate Logit Lens scores are descriptive only.
"""

from __future__ import annotations

import hashlib
from typing import Any

import torch as torch_module

# The research seam accepts runtime tensors from the pinned Torch build.
torch: Any = torch_module


def tensor_signature(value: Any) -> dict[str, Any]:
    """Hash exact tensor bytes, including BF16, without retaining GPU storage."""
    data = value.detach().to("cpu").contiguous()
    return {
        "shape": list(data.shape),
        "dtype": str(data.dtype),
        "sha256": hashlib.sha256(data.view(torch.uint8).numpy().tobytes()).hexdigest(),
    }


def eos_metrics(row: Any, eos_id: int, continuation_ids: Any) -> dict[str, Any]:
    """Measure a real score row against an explicitly defined continuation set."""
    row = row.detach().float().cpu()
    ids = torch.as_tensor(continuation_ids, dtype=torch.long)
    if row.ndim != 1 or ids.ndim != 1 or not ids.numel():
        raise ValueError("non-empty one-dimensional scores/continuation IDs required")
    if eos_id in ids.tolist() or ids.min() < 0 or ids.max() >= row.numel():
        raise ValueError("invalid continuation token set")
    if not torch.isfinite(row).all():
        raise ValueError("raw logits must be finite")
    eos = row[eos_id]
    return {
        "raw_eos_logit": float(eos),
        "raw_eos_rank": int((row > eos).sum()) + 1,
        "raw_eos_probability": float(row.softmax(-1)[eos_id]),
        "raw_eos_margin": float(eos - row[ids].max()),
        "best_continuation_id": int(ids[row[ids].argmax()]),
        "continuation_token_count": int(ids.numel()),
    }


class ForwardAudit:
    """Observe real conditioning/positions/cache lengths and final head inputs.

    This bounded context is deliberately absent from the pristine PCM run.
    The first decoder invocation must have an empty cache at position zero.
    Every record contains exact input hashes, not only shapes or call counts.
    """

    def __init__(self, talker: Any, *, max_calls: int = 257) -> None:
        if max_calls < 1:
            raise ValueError("max_calls must be positive")
        self.talker = talker
        self.max_calls = max_calls
        self.inputs: list[dict[str, Any]] = []
        self.logits: list[Any] = []
        self.normalized: list[Any] = []
        self._handles: list[Any] = []

    def _before(self, module: Any, args: Any, kwargs: Any) -> None:
        del module, args
        if len(self.inputs) >= self.max_calls:
            raise RuntimeError("forward audit call limit exceeded")
        cache = kwargs.get("past_key_values")
        length = int(cache.get_seq_length()) if cache is not None else 0
        position = kwargs.get("cache_position")
        if not self.inputs and (length or position is None or int(position[0]) != 0):
            raise RuntimeError("trajectory did not start with a fresh cache at zero")
        record: dict[str, Any] = {"cache_length_before": length}
        for key in (
            "attention_mask",
            "position_ids",
            "cache_position",
            "inputs_embeds",
        ):
            value = kwargs.get(key)
            if value is None:
                raise RuntimeError(f"required decoder input absent: {key}")
            record[key] = tensor_signature(value)
        self.inputs.append(record)

    def _head(self, module: Any, args: Any, output: Any) -> None:
        del module
        if len(self.logits) >= self.max_calls:
            raise RuntimeError("head audit call limit exceeded")
        self.normalized.append(args[0][..., -1:, :].detach().to("cpu", copy=True))
        self.logits.append(output[0, -1].detach().float().cpu().clone())

    def __enter__(self) -> ForwardAudit:
        if self._handles:
            raise RuntimeError("audit already active")
        self.inputs.clear()
        self.logits.clear()
        self.normalized.clear()
        try:
            self._handles.append(
                self.talker.model.register_forward_pre_hook(
                    self._before, with_kwargs=True
                )
            )
            self._handles.append(
                self.talker.codec_head.register_forward_hook(self._head)
            )
        except BaseException:
            self.__exit__(None, None, None)
            raise
        return self

    def __exit__(self, *_: Any) -> None:
        for handle in reversed(self._handles):
            handle.remove()
        self._handles.clear()


def require_trajectory_equal(left: dict[str, Any], right: dict[str, Any]) -> None:
    """Reject empty evidence and require real codes, PCM, inputs and raw logits."""
    import numpy as np

    for key in ("codes", "pcm"):
        a, b = np.asarray(left[key]), np.asarray(right[key])
        if not a.size or not b.size or not np.array_equal(a, b):
            raise ValueError(f"trajectory differs or is empty: {key}")
    for key in ("inputs", "logits"):
        if not left[key] or len(left[key]) != len(right[key]):
            raise ValueError(f"trajectory evidence missing: {key}")
    if left["inputs"] != right["inputs"]:
        raise ValueError("conditioning, masks, positions or cache lengths differ")
    if any(
        not torch.equal(a, b)
        for a, b in zip(left["logits"], right["logits"], strict=True)
    ):
        raise ValueError("raw head logits differ")


def norm_matched_control(recipient: Any, donor: Any, *, seed: int) -> Any:
    """Seeded isotropic perturbation matching donor delta's per-position L2 norm.

    Uses a private CPU generator; it does not consume inference RNG. BF16 cast
    can slightly change the realised norm, so callers must record both norms.
    """
    if recipient.shape != donor.shape or recipient.dtype != donor.dtype:
        raise ValueError("control requires matched donor/recipient tensors")
    original = recipient.detach().float().cpu()
    delta = donor.detach().float().cpu() - original
    generator = torch.Generator(device="cpu").manual_seed(seed)
    random = torch.randn(original.shape, generator=generator)
    random *= delta.norm(dim=-1, keepdim=True) / random.norm(
        dim=-1, keepdim=True
    ).clamp_min(1e-30)
    return (original + random).to(recipient.dtype)


def phase_patch(
    recipient: dict[int, Any],
    donor: dict[int, Any],
    *,
    phase: str,
    kind: str,
    seed: int,
) -> tuple[dict[int, Any], dict[str, Any]]:
    """Select exact hook calls and construct a donor, self or matched control.

    Prefill is call zero; decode includes calls 1..N, terminal only N. These
    are intervention timings, not claims of independent cache mediation.
    """
    calls = sorted(recipient)
    if calls != list(range(len(calls))) or len(calls) < 2 or calls != sorted(donor):
        raise ValueError("matched contiguous prefill/decode calls required")
    if phase not in {"all", "prefill", "decode", "terminal"}:
        raise ValueError("unknown patch phase")
    if kind not in {"donor", "self", "random"}:
        raise ValueError("unknown patch kind")
    selected = {
        "all": calls,
        "prefill": [0],
        "decode": calls[1:],
        "terminal": calls[-1:],
    }[phase]
    patches, norms = {}, {}
    for call in selected:
        original, other = recipient[call], donor[call]
        if original.shape != other.shape or original.dtype != other.dtype:
            raise ValueError("donor and recipient shape/dtype differ")
        value = original if kind == "self" else other
        if kind == "random":
            value = norm_matched_control(original, other, seed=seed + call)
        patches[call] = value.detach().clone()
        norms[str(call)] = {
            "donor_delta_l2": float((other.float() - original.float()).norm()),
            "realized_delta_l2": float((value.float() - original.float()).norm()),
        }
    return patches, {"calls": selected, "kind": kind, "phase": phase, "norms": norms}
