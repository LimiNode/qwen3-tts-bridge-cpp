"""Matched-history replay helpers for the Qwen source laboratory.

This module deliberately does not implement another Qwen generation loop.  A
caller supplies the model-specific ``HistoryAdapter`` seam, which is the only
place that knows how a Talker presents one frame to its residual-codebook
predictors.  The laboratory therefore replays the *same* complete frame (all
16 codec codebooks) through Base, RU-stress, and CF adapters without reusing a
KV cache between runs.

The adapter contract is intentionally small::

    class Adapter:
        def reset(self) -> None: ...
        def forward_frame(self, frame, frame_index): ...

``reset`` must discard the Talker KV cache and any generated-token state.  A
frame is a rank-one integer tensor/list of exactly 16 codebook IDs.  The
returned value is an arbitrary model diagnostic, but it must be non-empty.
Real Qwen integration can wrap the pinned Talker/codebook predictor here while
CPU fixtures use a deterministic adapter with the same contract.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
import hashlib
import json
from pathlib import Path
from typing import Any, Protocol


CODEBOOK_COUNT = 16


def _torch() -> Any:
    try:
        import torch  # type: ignore[import-not-found]
    except ImportError as exc:  # pragma: no cover - exercised by CLI users
        raise RuntimeError("matched replay requires PyTorch") from exc
    return torch


def _detach_cpu(value: Any) -> Any:
    """Copy a tensor or nested result off the model device."""
    torch = _torch()
    if torch.is_tensor(value):
        return value.detach().to(device="cpu", copy=True)
    if isinstance(value, Mapping):
        return {key: _detach_cpu(item) for key, item in value.items()}
    if isinstance(value, tuple):
        return tuple(_detach_cpu(item) for item in value)
    if isinstance(value, list):
        return [_detach_cpu(item) for item in value]
    return value


def _nonempty(value: Any) -> bool:
    if value is None:
        return False
    torch = _torch()
    if torch.is_tensor(value):
        return value.numel() > 0
    if isinstance(value, Mapping):
        return bool(value) and all(_nonempty(item) for item in value.values())
    if isinstance(value, (list, tuple)):
        return bool(value) and all(_nonempty(item) for item in value)
    return True


@dataclass(frozen=True, slots=True)
class MatchedHistory:
    """Immutable complete codec history with an explicit 16-book contract."""

    values: Any
    codebooks: int = CODEBOOK_COUNT

    def __post_init__(self) -> None:
        if self.codebooks != CODEBOOK_COUNT:
            raise ValueError("matched replay requires exactly 16 codec codebooks")
        torch = _torch()
        value = self.values
        if not torch.is_tensor(value):
            value = torch.as_tensor(value)
        if value.ndim != 2 or tuple(value.shape)[1] != CODEBOOK_COUNT:
            raise ValueError("history must have shape [frames, 16]")
        if value.shape[0] <= 0:
            raise ValueError("history must contain at least one frame")
        if value.dtype not in {
            torch.uint8,
            torch.int8,
            torch.int16,
            torch.int32,
            torch.int64,
        }:
            raise TypeError("codec history must contain integer token IDs")
        if (value < 0).any().item():
            raise ValueError("codec token IDs must be non-negative")
        # Keep one detached CPU copy.  This prevents a caller from changing a
        # replay after the qualification manifest has been written.
        object.__setattr__(self, "values", value.detach().to(device="cpu", copy=True))

    @classmethod
    def from_tensor(cls, values: Any) -> "MatchedHistory":
        return cls(values)

    @property
    def frames(self) -> int:
        return int(self.values.shape[0])

    def frame(self, index: int, *, device: Any = None) -> Any:
        if type(index) is not int or not 0 <= index < self.frames:
            raise IndexError("history frame index out of range")
        frame = self.values[index]
        return frame if device is None else frame.to(device=device)

    def digest(self) -> str:
        return hashlib.sha256(self.values.numpy().tobytes()).hexdigest()

    def summary(self) -> dict[str, Any]:
        return {
            "frames": self.frames,
            "codebooks": CODEBOOK_COUNT,
            "dtype": str(self.values.dtype),
            "sha256": self.digest(),
        }


class HistoryAdapter(Protocol):
    """Model seam used by :class:`MatchedHistoryReplay`.

    ``reset`` is mandatory: it must invalidate KV cache and generated-token
    state.  ``forward_frame`` receives one complete frame, not only codebook 0.
    """

    def reset(self) -> None: ...

    def forward_frame(self, frame: Any, frame_index: int) -> Any: ...


@dataclass(frozen=True, slots=True)
class ReplayStep:
    frame_index: int
    frame: Any
    output: Any


@dataclass(frozen=True, slots=True)
class ReplayTrace:
    mode: str
    history: dict[str, Any]
    steps: tuple[ReplayStep, ...]
    observer_records: tuple[Any, ...]

    @property
    def nonempty(self) -> bool:
        return bool(self.steps) and all(
            _nonempty(step.output) for step in self.steps
        )

    def output_signature(self) -> tuple[Any, ...]:
        """Return a deterministic CPU signature for equality qualification."""
        torch = _torch()

        def signature(value: Any) -> Any:
            if torch.is_tensor(value):
                data = value.detach().to(device="cpu", copy=False).contiguous()
                return (
                    "tensor",
                    str(data.dtype),
                    tuple(data.shape),
                    hashlib.sha256(data.numpy().tobytes()).hexdigest(),
                )
            if isinstance(value, Mapping):
                return ("mapping", tuple(sorted((str(k), signature(v)) for k, v in value.items())))
            if isinstance(value, (list, tuple)):
                return (type(value).__name__, tuple(signature(v) for v in value))
            return (type(value).__name__, repr(value))

        return tuple(signature(step.output) for step in self.steps)


class RecordingObserver:
    """Bounded observer callback used for the ON qualification."""

    def __init__(self, max_records: int = 256):
        if type(max_records) is not int or max_records <= 0:
            raise ValueError("max_records must be positive")
        self.max_records = max_records
        self.records: list[Any] = []

    def __call__(self, output: Any, frame_index: int, frame: Any) -> None:
        if len(self.records) >= self.max_records:
            raise RuntimeError("matched replay observer record budget exceeded")
        self.records.append(
            {
                "frame_index": frame_index,
                "frame": _detach_cpu(frame),
                "output": _detach_cpu(output),
            }
        )


class MatchedHistoryReplay:
    """Replay a complete history through a fresh adapter state.

    The adapter is reset before every replay.  No cache object is retained in
    this class, so an interrupted run cannot contaminate the next one.
    """

    def __init__(self, adapter: HistoryAdapter):
        if not callable(getattr(adapter, "reset", None)):
            raise TypeError("adapter must provide reset()")
        if not callable(getattr(adapter, "forward_frame", None)):
            raise TypeError("adapter must provide forward_frame()")
        self.adapter = adapter

    def replay(
        self,
        history: MatchedHistory,
        *,
        mode: str = "observer_off",
        observer: Callable[[Any, int, Any], None] | None = None,
    ) -> ReplayTrace:
        if mode not in {"pristine", "observer_off", "observer_on"}:
            raise ValueError("mode must be pristine, observer_off, or observer_on")
        if mode == "observer_on" and observer is None:
            raise ValueError("observer_on requires an observer callback")
        if mode != "observer_on" and observer is not None:
            raise ValueError("observer callback is only valid in observer_on mode")

        self.adapter.reset()
        steps: list[ReplayStep] = []
        records: list[Any] = []
        try:
            for index in range(history.frames):
                # A fresh detached frame is passed on every call.  The adapter
                # may move it to CUDA, but cannot mutate the immutable history.
                frame = history.frame(index)
                output = self.adapter.forward_frame(frame, index)
                if not _nonempty(output):
                    raise RuntimeError(f"empty matched replay output at frame {index}")
                output_copy = _detach_cpu(output)
                steps.append(ReplayStep(index, frame.clone(), output_copy))
                if observer is not None:
                    observer(output, index, frame)
            if not steps:
                raise RuntimeError("matched replay produced no steps")
            if observer is not None and hasattr(observer, "records"):
                records = list(observer.records)
        finally:
            # The adapter owns the actual model cache.  Always reset after a
            # failed replay as well as before the next run.
            self.adapter.reset()
        return ReplayTrace(mode, history.summary(), tuple(steps), tuple(records))

    def qualify(self, history: MatchedHistory) -> dict[str, Any]:
        """Run pristine/OFF/ON and reject empty or divergent evidence."""
        pristine = self.replay(history, mode="pristine")
        off = self.replay(history, mode="observer_off")
        collector = RecordingObserver(max_records=history.frames)
        on = self.replay(history, mode="observer_on", observer=collector)
        signatures = {
            "pristine": pristine.output_signature(),
            "observer_off": off.output_signature(),
            "observer_on": on.output_signature(),
        }
        if not all(trace.nonempty for trace in (pristine, off, on)):
            raise RuntimeError("matched replay qualification produced empty evidence")
        if len(collector.records) != history.frames:
            raise RuntimeError("observer did not record every matched frame")
        if not signatures["pristine"] == signatures["observer_off"] == signatures["observer_on"]:
            raise RuntimeError("observer changed matched-history trajectory")
        return {
            "status": "qualified",
            "history": history.summary(),
            "codebooks": CODEBOOK_COUNT,
            "frames": history.frames,
            "pristine_nonempty": pristine.nonempty,
            "observer_off_nonempty": off.nonempty,
            "observer_on_nonempty": on.nonempty,
            "observer_records": len(collector.records),
            "trajectory_equivalence": "exact",
            "kv_cache_isolation": "adapter_reset_before_and_after_each_run",
        }


def load_history(path: Path) -> MatchedHistory:
    """Load a CPU ``.pt``/``.npy`` history for a real-model runner."""
    if path.suffix.lower() == ".npy":
        import numpy as np  # type: ignore[import-not-found]

        values = np.load(path, allow_pickle=False)
    else:
        values = _torch().load(path, map_location="cpu", weights_only=True)
    if isinstance(values, Mapping):
        values = values.get("codes", values.get("history"))
    if values is None:
        raise ValueError("history file must contain a tensor or codes/history field")
    return MatchedHistory.from_tensor(values)


def write_qualification(path: Path, qualification: Mapping[str, Any]) -> None:
    path.write_text(
        json.dumps(qualification, ensure_ascii=False, indent=2, allow_nan=False) + "\n",
        encoding="utf-8",
    )

