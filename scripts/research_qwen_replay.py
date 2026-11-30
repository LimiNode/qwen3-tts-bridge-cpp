"""Matched 16-codebook history replay for the Qwen source laboratory.

``ForcedCodecHistory`` uses the pinned Talker's existing generation loop and
checks the actual full codec frames returned by its forwards. It keeps model
logits, normal sampler scores, and forced selections separate. Callers must
provide fresh generation/cache state and separately qualify real-model replay.

``MatchedHistoryReplay`` is a generic adapter seam for CPU fixtures or explicit
adapters: ``reset()`` discards cache/state and ``forward_frame(frame, index)``
consumes all 16 codebooks. Passing that fixture contract does not establish
correctness of real Qwen execution.
"""

from __future__ import annotations

import hashlib
import json
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from pathlib import Path
from types import SimpleNamespace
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
        return bool(self.steps) and all(_nonempty(step.output) for step in self.steps)

    def output_signature(self) -> tuple[Any, ...]:
        """Return a deterministic CPU signature for equality qualification."""
        torch = _torch()

        def signature(value: Any) -> Any:
            if torch.is_tensor(value):
                data = value.detach().to(device="cpu", copy=False).contiguous()
                # ``Tensor.numpy`` cannot represent BF16 on some Torch/NumPy
                # combinations.  Hash the raw storage view instead; this is
                # also the exact representation used by the model output.
                raw = data.view(torch.uint8).numpy().tobytes()
                return (
                    "tensor",
                    str(data.dtype),
                    tuple(data.shape),
                    hashlib.sha256(raw).hexdigest(),
                )
            if isinstance(value, Mapping):
                return (
                    "mapping",
                    tuple(sorted((str(k), signature(v)) for k, v in value.items())),
                )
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
        if not (
            signatures["pristine"]
            == signatures["observer_off"]
            == signatures["observer_on"]
        ):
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


class _RawReplayScores:
    """Observe model logits before normal processors, without changing them."""

    def __init__(self, owner: ForcedCodecHistory):
        self.owner = owner

    def __call__(self, input_ids: Any, scores: Any) -> Any:
        self.owner._begin_decision(input_ids, scores)
        return scores


class _ForcedReplaySelection:
    """Observe normal effective scores, then force the recorded next token."""

    def __init__(self, owner: ForcedCodecHistory):
        self.owner = owner

    def __call__(self, input_ids: Any, scores: Any) -> Any:
        del input_ids
        owner = self.owner
        step = len(owner.forced_token_ids)
        if len(owner.raw) != step + 1:
            raise RuntimeError("forced selection did not follow raw observation")
        owner.effective.append(scores[0].detach().to(device="cpu", copy=True))
        # The terminal selection is an artificial prefix boundary, not a claim
        # that the model selected EOS. Its *preceding* raw/effective vectors are
        # the real next-decision scores after all N frames have materialised.
        token = (
            int(owner.history.frame(step)[0].item())
            if step < owner.history.frames
            else owner.eos_token_id
        )
        if not 0 <= token < scores.shape[-1]:
            raise ValueError(f"forced token {token} is outside Talker vocabulary")
        result = scores.clone()
        result.fill_(float("-inf"))
        result[:, token] = 0.0
        owner.forced_token_ids.append(token)
        return result


class ForcedCodecHistory:
    """Temporarily force a real pinned Talker through a complete history.

    Qwen's Talker normally samples codebook 0 and then invokes
    ``code_predictor.generate`` for codebooks 1..15.  This context patches both
    seams: a final Transformers logits processor forces the recorded codebook-0
    token, while the predictor returns the corresponding recorded 15 residual
    tokens. The model's own ``forward`` still builds hidden states and KV
    caches, so activation hooks observe the real path.  All monkey patches are
    removed on normal and exceptional exit.

    There are N+1 Talker decisions for N complete frames: prefill selects frame
    zero's first book; each following forward materialises the previous frame
    and computes the next decision. After frame N-1, an artificial EOS ends the
    prefix. ``raw[-1]`` and ``effective[-1]`` retain the genuine next-decision
    vectors before this forced EOS. The context does not sample a continuation
    or claim natural EOS. All 16 actual codec IDs are checked at every forward.

    The caller must start a fresh generation/cache inside this context, allow
    N+1 decisions, and use one lane. ``raw``/``effective`` are CPU vectors from
    before/after the normal sampler processors; ``forced_token_ids`` records
    the separate selection intervention. Do not label the generate result's
    one-hot ``scores`` as normal effective scores. This context is single-use
    and not thread safe.
    """

    def __init__(self, talker: Any, history: MatchedHistory):
        self.talker = talker
        self.history = history
        self.eos_token_id = int(talker.config.codec_eos_token_id)
        if (history.values[:, 0] == self.eos_token_id).any().item():
            raise ValueError("a complete codec history cannot contain Talker EOS")
        self.raw: list[Any] = []
        self.effective: list[Any] = []
        self.forced_token_ids: list[int] = []
        self._actual_frames: list[Any] = []
        self.predictor_calls = 0
        self.forward_calls = 0
        self._prompt_length: int | None = None
        self._processor_requests = 0
        self._validated = False
        self._original_get = None
        self._had_get_instance = False
        self._original_generate = None
        self._had_generate_instance = False
        self._forward_hook = None
        self._entered = False
        self._used = False

    @property
    def actual_codes(self) -> Any:
        """Return validated complete frames, not reconstructed expected IDs."""
        torch = _torch()
        if not self._actual_frames:
            return torch.empty((0, CODEBOOK_COUNT), dtype=torch.int64)
        return torch.stack(self._actual_frames)

    def summary(self) -> dict[str, Any]:
        return {
            "status": "matched_prefix_verified" if self._validated else "incomplete",
            "history": self.history.summary(),
            "talker_decisions": len(self.forced_token_ids),
            "predictor_calls": self.predictor_calls,
            "forward_calls": self.forward_calls,
            "actual_complete_frames": len(self._actual_frames),
            "all_codebooks_exact": self._validated,
            "forced_token_ids": list(self.forced_token_ids),
            "terminal_selection": "forced_eos_prefix_boundary_not_natural_eos",
            "next_decision_index": self.history.frames,
            "score_contract": "raw -> normal_effective -> forced_selection",
            "decisions": [
                {
                    "index": index,
                    "complete_frames_before_decision": index,
                    "phase": "prefill_first_selection"
                    if index == 0
                    else (
                        "end_of_prefix"
                        if index == self.history.frames
                        else "complete_frame_then_next_selection"
                    ),
                    "forced_token_id": token,
                }
                for index, token in enumerate(self.forced_token_ids)
            ],
        }

    def _begin_decision(self, input_ids: Any, scores: Any) -> None:
        if input_ids.ndim != 2 or scores.ndim != 2:
            raise ValueError("matched history requires rank-two sampler tensors")
        if input_ids.shape[0] != 1 or scores.shape[0] != 1:
            raise ValueError("matched history currently supports one generation lane")
        step = len(self.forced_token_ids)
        if step > self.history.frames:
            raise RuntimeError("Talker continued beyond the matched prefix boundary")
        if self.forward_calls != step + 1 or self.predictor_calls != step:
            raise RuntimeError(
                "Talker decision/predictor autoregressive offset mismatch"
            )
        if len(self._actual_frames) != step or len(self.raw) != step:
            raise RuntimeError("Talker decision lacks its complete codec history")
        if self._prompt_length is None:
            self._prompt_length = int(input_ids.shape[1])
        if input_ids.shape[1] != self._prompt_length + step:
            raise RuntimeError(
                "Talker selected-token history length differs from replay"
            )
        selected = input_ids[0, self._prompt_length :].detach().cpu().tolist()
        if selected != self.forced_token_ids:
            raise RuntimeError("Talker selected tokens differ from forced history")
        self.raw.append(scores[0].detach().to(device="cpu", copy=True))

    def _observe_forward(self, module: Any, args: Any, output: Any) -> None:
        del module, args
        hidden_states = getattr(output, "hidden_states", None)
        if not isinstance(hidden_states, tuple) or len(hidden_states) != 2:
            raise TypeError(
                "Talker must expose pinned (hidden_states, codec_ids) output"
            )
        frame = hidden_states[-1]
        if self.forward_calls == 0:
            if frame is not None or self.predictor_calls or self.forced_token_ids:
                raise RuntimeError("matched replay must start with a fresh prefill")
        else:
            index = self.forward_calls - 1
            if index >= self.history.frames:
                raise RuntimeError(
                    "Talker materialised a frame beyond the matched prefix"
                )
            if self.predictor_calls != index + 1:
                raise RuntimeError(
                    "Talker forward did not materialise one Predictor frame"
                )
            if frame is None or tuple(frame.shape) != (1, CODEBOOK_COUNT):
                raise ValueError("Talker did not return one complete 16-codebook frame")
            actual = frame[0].detach().to(device="cpu", copy=True)
            if not _torch().equal(actual, self.history.frame(index)):
                raise RuntimeError(
                    f"actual codec frame {index} differs from forced history"
                )
            self._actual_frames.append(actual)
        self.forward_calls += 1

    def __enter__(self) -> "ForcedCodecHistory":
        if self._used:
            raise RuntimeError("forced history context is single-use")
        predictor = getattr(self.talker, "code_predictor", None)
        if predictor is None or not callable(getattr(predictor, "generate", None)):
            raise TypeError("talker must expose code_predictor.generate")
        get_processor = getattr(self.talker, "_get_logits_processor", None)
        if not callable(get_processor):
            raise TypeError("talker must expose Transformers _get_logits_processor")
        if not callable(getattr(self.talker, "register_forward_hook", None)):
            raise TypeError("talker must expose the PyTorch forward-hook seam")
        self._entered = True
        self._used = True
        self._had_get_instance = "_get_logits_processor" in self.talker.__dict__
        self._original_get = self.talker.__dict__.get("_get_logits_processor")
        self._had_generate_instance = "generate" in predictor.__dict__
        self._original_generate = predictor.__dict__.get("generate")
        try:

            def patched_get(*args: Any, **kwargs: Any) -> Any:
                self._processor_requests += 1
                if self._processor_requests != 1:
                    raise RuntimeError("forced history supports one Talker generation")
                processors: Any = get_processor(*args, **kwargs)
                # LogitsProcessorList is list-like on the pinned Transformers
                # version; fail closed for an incompatible generation API.
                if not hasattr(processors, "insert") or not hasattr(
                    processors, "append"
                ):
                    raise TypeError("unsupported Transformers logits processor list")
                processors = type(processors)(processors)
                processors.insert(0, _RawReplayScores(self))
                # Append after the real masks/penalties/warpers. Earlier forcing
                # can itself be masked and must never masquerade as raw logits.
                processors.append(_ForcedReplaySelection(self))
                return processors

            self.talker._get_logits_processor = patched_get

            def patched_predictor(*args: Any, **kwargs: Any) -> Any:
                del args
                if self.predictor_calls >= self.history.frames:
                    raise RuntimeError(
                        "code predictor requested more frames than history"
                    )
                if len(self.forced_token_ids) != self.predictor_calls + 1:
                    raise RuntimeError(
                        "Predictor ran before the preceding Talker selection"
                    )
                # ``input_ids`` is the first codebook token and determines the
                # device.  The predictor's normal output shape is [1, 15].
                input_ids = kwargs.get("input_ids")
                embeddings = kwargs.get("inputs_embeds")
                if input_ids is not None:
                    device = input_ids.device
                elif embeddings is not None:
                    device = embeddings.device
                else:
                    device = self.history.values.device
                residual = self.history.frame(self.predictor_calls, device=device)[1:]
                if (
                    int(kwargs.get("max_new_tokens", CODEBOOK_COUNT - 1))
                    != CODEBOOK_COUNT - 1
                ):
                    raise ValueError(
                        "matched history requires 15 residual codebook tokens"
                    )
                self.predictor_calls += 1
                return SimpleNamespace(sequences=residual.unsqueeze(0))

            predictor.generate = patched_predictor
            self._forward_hook = self.talker.register_forward_hook(
                self._observe_forward
            )
        except BaseException:
            self._restore()
            raise
        return self

    def _restore(self) -> None:
        predictor = getattr(self.talker, "code_predictor", None)
        if self._forward_hook is not None:
            self._forward_hook.remove()
            self._forward_hook = None
        if predictor is not None:
            if self._had_generate_instance:
                predictor.generate = self._original_generate
            else:
                predictor.__dict__.pop("generate", None)
        if self._had_get_instance:
            self.talker._get_logits_processor = self._original_get
        else:
            self.talker.__dict__.pop("_get_logits_processor", None)
        self._entered = False

    def __exit__(self, exc_type: Any, exc: Any, traceback: Any) -> bool:
        try:
            if exc_type is None:
                if len(self.forced_token_ids) != self.history.frames + 1:
                    raise RuntimeError(
                        "generation must make N+1 Talker decisions "
                        "for N complete frames"
                    )
                if self.predictor_calls != self.history.frames:
                    raise RuntimeError(
                        "generation did not consume all N Predictor frames"
                    )
                if len(self._actual_frames) != self.history.frames:
                    raise RuntimeError(
                        "generation did not return all complete codec frames"
                    )
                self._validated = True
        finally:
            self._restore()
        return False


def generate_with_forced_history(
    talker: Any, history: MatchedHistory, **generation_kwargs: Any
) -> Any:
    """Run the pinned Talker ``generate`` with every codec book fixed.

    This is the executable bridge for the source-lab runner.  It returns the
    original Transformers generation object; the context validates that all
    frames were consumed and restores both patched seams before returning.
    """
    generate = getattr(talker, "generate", None)
    if not callable(generate):
        raise TypeError("talker must provide generate()")
    generation_kwargs.setdefault("max_new_tokens", history.frames + 1)
    with ForcedCodecHistory(talker, history):
        return generate(**generation_kwargs)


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
