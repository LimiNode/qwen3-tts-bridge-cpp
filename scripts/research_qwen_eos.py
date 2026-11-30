"""Observe the pinned Transformers Talker sampler before Qwen trims EOS.

Research only: single request, eager sampling, Transformers 4.57.3. The real
processors, stopping criteria and sampler still run exactly once. No global
Torch or Transformers functions are replaced, and Predictor is not instrumented.
"""

from __future__ import annotations

import inspect
from types import MethodType
from typing import Any


def _scalar(value: Any) -> Any:
    if hasattr(value, "detach"):
        value = value.detach().cpu().tolist()
    if isinstance(value, float):
        return _json_score(value)
    if isinstance(value, (str, int, bool, list, type(None))):
        return value
    return str(value)


def _json_score(value: float) -> float | str:
    import math

    return value if math.isfinite(value) else str(value)


def classify_stop(
    selected_ids: list[int],
    eos_token_id: int,
    triggered_criteria: list[str],
    complete_frames: int,
    early_eos_max_frames: int,
) -> dict[str, Any]:
    """Separate observed stopping decisions from unassessed speech quality."""
    eos = bool(selected_ids and selected_ids[-1] == eos_token_id)
    if eos and "EosTokenCriteria" in triggered_criteria:
        reason = "EOS"
        timing = (
            "early_eos"
            if complete_frames <= early_eos_max_frames
            else "natural_eos_candidate"
        )
    elif "MaxLengthCriteria" in triggered_criteria:
        reason, timing = "MAX_TOKENS", "not_applicable"
    else:
        reason, timing = "OTHER", "not_applicable"
    return {
        "stop_reason": reason,
        "eos_timing": timing,
        "triggered_criteria": triggered_criteria,
        "early_eos_max_complete_frames": early_eos_max_frames,
        "semantic_completeness": "not_assessed",
        "classification_note": (
            "EOS timing is a frame-count diagnostic, not proof of complete speech. "
            "A longer EOS is only a natural-EOS candidate."
        ),
    }


class _Processor:
    def __init__(self, original: Any, observer: TalkerObservation):
        self.original = original
        self.observer = observer
        # Preserve the actual LogitsProcessorList dispatch contract. The pinned
        # Qwen profile uses only two-argument processors; reject unknown seams.
        if len(inspect.signature(original.__call__).parameters) != 2:
            raise ValueError(
                f"unsupported processor signature: {type(original).__name__}"
            )

    def __call__(self, input_ids: Any, scores: Any) -> Any:
        import torch

        before = scores.detach().clone()
        result = self.original(input_ids, scores)
        newly_masked = torch.isneginf(result) & ~torch.isneginf(before)
        self.observer.steps[-1]["processors"].append(
            {
                "type": type(self.original).__name__,
                "eos_score_before": _json_score(float(before[0, self.observer.eos_id])),
                "eos_score_after": _json_score(float(result[0, self.observer.eos_id])),
                "newly_masked_token_ids": newly_masked[0]
                .nonzero()
                .flatten()
                .cpu()
                .tolist(),
            }
        )
        return result


class _Processors:
    def __init__(self, original: Any, observer: TalkerObservation):
        self.observer = observer
        self.delegate = type(original)(
            [_Processor(item, observer) for item in original]
        )

    def __call__(self, input_ids: Any, scores: Any, **kwargs: Any) -> Any:
        self.observer.begin_step(input_ids, scores)
        result = self.delegate(input_ids, scores, **kwargs)
        self.observer.effective.append(result[0].detach().cpu().clone())
        # Same dtype/device/operation as Transformers _sample; no RNG is used.
        probabilities = result.softmax(dim=-1)
        self.observer.probabilities.append(probabilities[0].detach().cpu().clone())
        return result


class _Criterion:
    def __init__(self, original: Any, observer: TalkerObservation):
        self.original = original
        self.observer = observer

    def __getattr__(self, name: str) -> Any:
        # _sample checks eos_token_id to preserve finished-sequence padding.
        return getattr(self.original, name)

    def __call__(self, input_ids: Any, scores: Any, **kwargs: Any) -> Any:
        result = self.original(input_ids, scores, **kwargs)
        self.observer.steps[-1]["stopping_criteria"].append(
            {
                "type": type(self.original).__name__,
                "triggered": bool(result[0])
                if hasattr(result, "shape")
                else bool(result),
            }
        )
        return result


class _Criteria(list):
    def __init__(self, original: Any, observer: TalkerObservation):
        super().__init__([_Criterion(item, observer) for item in original])
        self.delegate = type(original)(self)
        self.observer = observer

    def __call__(self, input_ids: Any, scores: Any, **kwargs: Any) -> Any:
        # This is the actual chosen token, after multinomial/argmax and padding,
        # not a second draw or an argmax used as a sampling proxy.
        self.observer.steps[-1]["selected_token_id"] = int(input_ids[0, -1])
        return self.delegate(input_ids, scores, **kwargs)


class TalkerObservation:
    """Temporarily observe one outer Talker _sample invocation, restoring it on exit.

    Not thread safe: the source lab runs one model request at a time. ``enabled``
    false captures only the real sampler's return, for observation-equivalence
    checks. It does not install processors or criteria wrappers.
    """

    def __init__(
        self,
        talker: Any,
        *,
        enabled: bool = True,
        early_eos_max_frames: int = 2,
        pristine: bool = False,
        max_steps: int = 512,
        max_score_bytes: int = 64 * 1024 * 1024,
    ):
        self.talker = talker
        self.enabled = enabled
        self.pristine = pristine
        if max_steps <= 0:
            raise ValueError("max_steps must be positive")
        if max_score_bytes <= 0:
            raise ValueError("max_score_bytes must be positive")
        self.max_steps = max_steps
        self.max_score_bytes = max_score_bytes
        self._score_bytes = 0
        self.early_eos_max_frames = early_eos_max_frames
        self.eos_id = int(talker.config.codec_eos_token_id)
        self.steps: list[dict[str, Any]] = []
        self.raw: list[Any] = []
        self.effective: list[Any] = []
        self.probabilities: list[Any] = []
        self.configuration: dict[str, Any] = {}
        self.processor_configuration: list[dict[str, Any]] = []
        self.summary: dict[str, Any] = {}
        self.codes: Any = None
        self.raw_codes: Any = None
        self.selected_ids: list[int] = []
        self._calls = 0

    def begin_step(self, input_ids: Any, scores: Any) -> None:
        if len(self.steps) >= self.max_steps:
            raise RuntimeError("activation/token trace step limit exceeded")
        self._score_bytes += int(scores.numel() * scores.element_size())
        if self._score_bytes > self.max_score_bytes:
            raise RuntimeError("activation/token trace byte limit exceeded")
        row = scores[0].detach().clone()
        self.raw.append(row.cpu())
        eos = row[self.eos_id]
        self.steps.append(
            {
                "step": len(self.steps),
                "history_token_count": int(input_ids.shape[1]),
                "raw_eos_logit": _json_score(float(eos)),
                "raw_eos_rank": int((row > eos).sum()) + 1,
                "raw_eos_probability": float(row.softmax(dim=-1)[self.eos_id]),
                "processors": [],
                "stopping_criteria": [],
            }
        )

    def __enter__(self) -> TalkerObservation:
        import transformers

        if transformers.__version__ != "4.57.3":
            raise ValueError(
                "EOS observation is qualified only for Transformers 4.57.3"
            )
        if self.pristine:
            # A pristine baseline must not replace either the Talker sampler or
            # the class method.  The caller can still use this object to record
            # metadata, but no observation code runs in this mode.
            self._patched = False
            return self
        self._patched = True
        self._had_instance_method = "_sample" in self.talker.__dict__
        self._instance_method = self.talker.__dict__.get("_sample")
        self._talker_type = type(self.talker)
        self._class_method = self._talker_type.__dict__.get("_sample")
        original = self.talker._sample

        def observed_sample(
            model: Any,
            input_ids: Any,
            logits_processor: Any,
            stopping_criteria: Any,
            generation_config: Any,
            **kwargs: Any,
        ) -> Any:
            if model is not self.talker:
                # The class-level seam is needed by GenerationMixin on some
                # pinned runtimes, but it must never redirect another Talker
                # instance into this observation.  Dispatch the saved class
                # implementation for foreign instances.
                if self._class_method is None:
                    raise RuntimeError("foreign Talker instance reached observer")
                foreign = MethodType(self._class_method, model)
                return foreign(
                    input_ids,
                    logits_processor=logits_processor,
                    stopping_criteria=stopping_criteria,
                    generation_config=generation_config,
                    **kwargs,
                )
            self._calls += 1
            if self._calls != 1 or input_ids.shape[0] != 1:
                raise ValueError(
                    "EOS lab supports one single-lane Talker sampling call"
                )
            fields = (
                "max_length",
                "max_new_tokens",
                "min_length",
                "min_new_tokens",
                "do_sample",
                "temperature",
                "top_k",
                "top_p",
                "repetition_penalty",
                "eos_token_id",
                "pad_token_id",
                "suppress_tokens",
                "num_beams",
            )
            self.configuration = {
                key: _scalar(getattr(generation_config, key, None)) for key in fields
            }
            for processor in logits_processor:
                attributes = (
                    "min_length",
                    "min_new_tokens",
                    "prompt_length_to_skip",
                    "eos_token_id",
                    "suppress_tokens",
                    "temperature",
                    "top_k",
                    "top_p",
                    "penalty",
                    "filter_value",
                    "min_tokens_to_keep",
                )
                self.processor_configuration.append(
                    {
                        "type": type(processor).__name__,
                        "parameters": {
                            key: _scalar(getattr(processor, key))
                            for key in attributes
                            if hasattr(processor, key)
                        },
                    }
                )
            prompt_length = int(input_ids.shape[1])
            if self.enabled:
                logits_processor = _Processors(logits_processor, self)
                stopping_criteria = _Criteria(stopping_criteria, self)
            result = original(
                input_ids,
                logits_processor=logits_processor,
                stopping_criteria=stopping_criteria,
                generation_config=generation_config,
                **kwargs,
            )
            self.finish(result, prompt_length)
            return result

        self.talker._sample = MethodType(observed_sample, self.talker)
        # Some GenerationMixin implementations resolve the sampling method
        # through the class even when an instance attribute is present. Keep a
        # class-level seam as well; this process owns one Talker instance.
        self._talker_type._sample = observed_sample
        return self

    def finish(self, result: Any, prompt_length: int) -> None:
        import torch

        self.selected_ids = result.sequences[0, prompt_length:].detach().cpu().tolist()
        if self.raw_codes is not None:
            raw_codes = self.raw_codes
        else:
            frames = [
                item[-1] for item in result.hidden_states or () if item[-1] is not None
            ]
            if not frames:
                raise ValueError("Qwen returned no complete codec histories")
            raw_codes = torch.stack(frames, dim=1)[0].detach().cpu()
        stop_rows = (raw_codes[:, 0] == self.eos_id).nonzero().flatten()
        length = int(stop_rows[0]) if stop_rows.numel() else int(raw_codes.shape[0])
        self.codes = raw_codes[:length].clone()
        frame_token_ids = self.codes[:, 0].tolist()
        selected_frame_prefix = self.selected_ids[:length]
        token_frame_alignment = (
            "verified" if frame_token_ids == selected_frame_prefix else "mismatch"
        )
        self.summary = {
            "selected_token_ids": self.selected_ids,
            "selected_talker_tokens": len(self.selected_ids),
            "complete_codec_frames_before_trim": int(raw_codes.shape[0]),
            "complete_audio_frames": length,
            "code_groups": int(raw_codes.shape[1]),
            "eos_token_id": self.eos_id,
            "codec_frame_token_ids": frame_token_ids,
            "token_frame_alignment": token_frame_alignment,
            "observation_enabled": self.enabled,
            "pristine_baseline": self.pristine,
            "activation_trace_limits": {
                "max_steps": self.max_steps,
                "max_score_bytes": self.max_score_bytes,
                "score_bytes": self._score_bytes,
            },
        }
        if token_frame_alignment != "verified":
            raise ValueError(
                "selected token IDs do not align with codec frame first codebook: "
                f"selected={selected_frame_prefix!r}, frames={frame_token_ids!r}"
            )
        self._record_frame_mapping()
        if self.enabled:
            observed = [step["selected_token_id"] for step in self.steps]
            if observed != self.selected_ids:
                raise ValueError(
                    "observed selections differ from pre-trim Talker sequence"
                )
            triggered = [
                item["type"]
                for item in self.steps[-1]["stopping_criteria"]
                if item["triggered"]
            ]
            self.summary.update(
                classify_stop(
                    self.selected_ids,
                    self.eos_id,
                    triggered,
                    length,
                    self.early_eos_max_frames,
                )
            )
        else:
            self.summary["stop_reason"] = "not_observed"

    def capture_raw_codes(self, talker_result: Any) -> None:
        """Capture pre-trim Talker histories without changing generation."""
        import torch

        frames = [
            item[-1]
            for item in talker_result.hidden_states or ()
            if item[-1] is not None
        ]
        if not frames:
            raise ValueError("Talker returned no codec histories")
        self.raw_codes = torch.stack(frames, dim=1)[0].detach().cpu()

    def _record_frame_mapping(self) -> None:
        """Record the autoregressive token/frame offset explicitly.

        The Talker output stores the codec frame produced by the *following*
        forward pass together with the token that was fed to that pass.  Thus
        the first selected token owns frame zero even though that frame is
        materialised by the next forward call.  Keeping this mapping explicit
        prevents treating the final EOS or MAX_TOKENS token as a complete
        audio frame and avoids the old off-by-one assumption.
        """
        frame_count = self.summary.get("complete_audio_frames")
        if frame_count is None:
            self.summary["selected_token_frame_map"] = []
            self.summary["selected_final_token_id"] = (
                self.selected_ids[-1] if self.selected_ids else None
            )
            self.summary["last_selected_talker_token_id"] = (
                self.selected_ids[-1] if self.selected_ids else None
            )
            self.summary["last_full_audio_frame_index"] = None
            self.summary["last_complete_codec_frame_index"] = None
            self.summary["last_complete_codec_frame"] = None
            self.summary["first_full_codec_frame"] = None
            return
        mapping = []
        for selected_token_index, token_id in enumerate(self.selected_ids):
            # The first forward pass selects the first Talker token but has no
            # codec group yet.  The next forward pass materialises the first
            # complete frame for that token.  The returned ``raw_codes`` array
            # contains only those materialised frames, so its frame index is
            # positional with the selected token index, while its forward-pass
            # index is one greater.  An EOS/MAX token at the end has no
            # following pass and therefore maps to no complete frame.
            forward_pass_index = selected_token_index + 1
            frame_index = selected_token_index
            has_frame = 0 <= frame_index < frame_count
            mapping.append(
                {
                    "selected_index": selected_token_index,
                    "selected_token_index": selected_token_index,
                    "token_id": token_id,
                    "forward_pass_index": forward_pass_index,
                    "frame_index": (
                        frame_index if 0 <= frame_index < frame_count else None
                    ),
                    "codec_frame_index": frame_index if has_frame else None,
                    "complete_audio_frame": has_frame,
                }
            )
        self.summary["selected_token_frame_map"] = mapping
        complete_mapping = [item for item in mapping if item["complete_audio_frame"]]
        self.summary["first_full_codec_frame"] = (
            {
                "codec_frame_index": complete_mapping[0]["codec_frame_index"],
                "selected_token_index": complete_mapping[0]["selected_token_index"],
                "forward_pass_index": complete_mapping[0]["forward_pass_index"],
                "token_id": complete_mapping[0]["token_id"],
            }
            if complete_mapping
            else None
        )
        self.summary["selected_final_token_id"] = (
            self.selected_ids[-1] if self.selected_ids else None
        )
        self.summary["last_selected_talker_token_id"] = (
            self.selected_ids[-1] if self.selected_ids else None
        )
        self.summary["last_full_audio_frame_index"] = frame_count - 1
        self.summary["last_complete_codec_frame_index"] = frame_count - 1
        self.summary["last_complete_codec_frame"] = (
            self.codes[-1].tolist() if frame_count and self.codes is not None else None
        )
        self.summary["last_full_audio_frame_token_id"] = next(
            (
                item["token_id"]
                for item in reversed(mapping)
                if item["complete_audio_frame"]
            ),
            None,
        )

    def __exit__(self, *_: Any) -> None:
        if not getattr(self, "_patched", False):
            return
        if self._had_instance_method:
            self.talker._sample = self._instance_method
        else:
            del self.talker._sample
        if self._class_method is None:
            delattr(self._talker_type, "_sample")
        else:
            self._talker_type._sample = self._class_method

    def save(self, directory: Any) -> dict[str, Any]:
        """Write small JSON plus lossless score/codes arrays; never Torch pickle."""
        import json

        import numpy as np

        directory.mkdir(parents=True, exist_ok=False)
        if self.codes is None:
            # A model/runtime that does not expose the Talker histories is a
            # valid diagnostic failure, not permission to infer them from PCM.
            # Keep the selected-token trace and mark complete-frame evidence
            # unavailable instead of aborting the whole bounded run.
            self.summary["complete_codec_frames_before_trim"] = None
            self.summary["complete_audio_frames"] = None
            self.summary["complete_codes_status"] = "not_exposed_by_runtime"
            empty_codes = np.empty((0, 0), dtype=np.int64)
            np.save(directory / "complete-codes.npy", empty_codes, allow_pickle=False)
        else:
            np.save(
                directory / "complete-codes.npy", self.codes.numpy(), allow_pickle=False
            )
        if self.enabled:
            np.savez_compressed(
                directory / "sampler-scores.npz",
                raw_logits=(
                    np.stack([row.numpy() for row in self.raw])
                    if self.raw
                    else np.empty((0, 0), dtype=np.float32)
                ),
                effective_scores=(
                    np.stack([row.numpy() for row in self.effective])
                    if self.effective
                    else np.empty((0, 0), dtype=np.float32)
                ),
                effective_probabilities=(
                    np.stack([row.numpy() for row in self.probabilities])
                    if self.probabilities
                    else np.empty((0, 0), dtype=np.float32)
                ),
            )
        report = {
            **self.summary,
            "prepared_generation_config": self.configuration,
            "processor_configuration": self.processor_configuration,
            "steps": self.steps,
            "probability_note": (
                "Effective probabilities are same-device softmax of the actual "
                "post-processor FP32 scores. With do_sample=false selection is argmax, "
                "not a draw from this diagnostic softmax."
            ),
        }
        (directory / "trace.json").write_text(
            json.dumps(report, ensure_ascii=False, indent=2, allow_nan=False) + "\n",
            encoding="utf-8",
        )
        return report
