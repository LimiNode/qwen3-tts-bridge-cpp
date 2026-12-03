"""Small differentiable seams for fixed-history LoRA attribution, not training.

Gate derivatives rank candidates; they do not establish causal importance or
speech quality. Dynamic FP32 delta application is numerically distinct from a
materialized BF16 merge. Real-model parity must be measured before ranking.
"""

from __future__ import annotations

import math
from collections.abc import Callable, Mapping, Sequence
from typing import Any


def _torch() -> Any:
    import torch  # type: ignore[import-not-found]

    return torch


def eos_log_odds(logits: Any, eos_id: int, continuation_ids: Sequence[int]) -> Any:
    """Smooth EOS-versus-audio log odds; retain the autograd graph."""
    torch = _torch()
    ids = tuple(continuation_ids)
    if (
        logits.ndim != 1 or not ids or len(set(ids)) != len(ids)
        or eos_id in ids or min(ids) < 0 or max(ids) >= logits.numel()
        or not 0 <= eos_id < logits.numel() or not torch.isfinite(logits).all()
    ):
        raise ValueError("finite scores and disjoint valid audio/EOS IDs required")
    row = logits.float()
    return row[eos_id] - torch.logsumexp(row[list(ids)], dim=0)


def audio_kl(reference: Any, edited: Any, eos_id: int,
             continuation_ids: Sequence[int]) -> Any:
    """KL(Base || edited) over explicit audio IDs only, with a fixed donor.

    This diagnostic must use identical history/conditioning. It is not a loss
    to minimize globally: useful stress adaptation may differ from Base.
    """
    torch = _torch()
    ids = tuple(continuation_ids)
    # Share the finite-score / disjoint-ID contract with the EOS metric.
    eos_log_odds(reference, eos_id, ids)
    eos_log_odds(edited, eos_id, ids)
    if reference.shape != edited.shape:
        raise ValueError("matched reference/edited vocabulary required")
    donor = reference.detach().float()[list(ids)].to(edited.device)
    log_p = torch.log_softmax(donor, dim=-1)
    log_q = torch.log_softmax(edited.float()[list(ids)], dim=-1)
    return (log_p.exp() * (log_p - log_q)).sum()


class DecoderInputTape:
    """Capture actual inputs of a qualified full-16-codebook forced replay.

    No old KV cache is retained. Captured embeddings are fixed conditioning;
    weights outside the Talker decoder must not change when reusing the tape.
    The caller binds the tape to the full history and verifies original logits.
    """

    def __init__(self, talker: Any, *, max_calls: int = 17,
                 max_bytes: int = 8 * 1024**2) -> None:
        if max_calls < 1 or max_bytes < 1:
            raise ValueError("positive tape budgets required")
        self.talker = talker
        self.max_calls = max_calls
        self.max_bytes = max_bytes
        self.steps: list[dict] = []
        self.cache_lengths: list[int] = []
        self.bytes = 0
        self._handle = None

    def _capture(self, module: Any, args: Any, kwargs: dict) -> None:
        del module
        if args or len(self.steps) >= self.max_calls:
            raise RuntimeError("unsupported positional inputs or tape call budget")
        cache = kwargs.get("past_key_values")
        length = int(cache.get_seq_length()) if cache is not None else 0
        if not self.steps and length:
            raise ValueError("capture must start with an empty KV cache")
        torch = _torch()
        record = {}
        for key, value in kwargs.items():
            if key == "past_key_values":
                continue
            if torch.is_tensor(value):
                size = value.numel() * value.element_size()
                if self.bytes + size > self.max_bytes:
                    raise RuntimeError("decoder input tape byte budget exceeded")
                # The original generator runs under inference_mode. Copies used
                # by autograd must be ordinary tensors, not inference tensors.
                with torch.inference_mode(False):
                    record[key] = value.detach().to("cpu", copy=True)
                self.bytes += size
            elif value is None or isinstance(value, (str, int, float, bool)):
                record[key] = value
            else:
                raise ValueError(f"unsupported decoder input: {key}")
        if any(record.get(k) is None for k in (
            "inputs_embeds", "attention_mask", "position_ids", "cache_position"
        )):
            raise ValueError("required exact decoder conditioning missing")
        self.steps.append(record)
        self.cache_lengths.append(length)

    def __enter__(self) -> DecoderInputTape:
        if self._handle is not None:
            raise RuntimeError("input tape already capturing")
        self.steps.clear()
        self.cache_lengths.clear()
        self.bytes = 0
        self._handle = self.talker.model.register_forward_pre_hook(
            self._capture, with_kwargs=True
        )
        return self

    def __exit__(self, *_: Any) -> None:
        if self._handle is not None:
            self._handle.remove()
            self._handle = None


def forward_tape_rows(talker: Any, tape: DecoderInputTape, decisions: set[int]) -> dict:
    """Return real head scores and inputs at selected steps of one fresh KV chain.

    Uses the actual decoder final RMSNorm and codec_head, not a surrogate.
    Gradients flow through all earlier KV entries; there is no cache detach.
    """
    torch = _torch()
    if torch.is_inference_mode_enabled():
        raise RuntimeError("differentiable replay cannot run in inference_mode")
    if (tape._handle is not None or not decisions or any(
        type(i) is not int or not 0 <= i < len(tape.steps) for i in decisions
    )):
        raise ValueError("closed, nonempty input tape and valid decision required")
    device = next(talker.parameters()).device
    cache = None
    result = {}
    for step in range(max(decisions) + 1):
        length = int(cache.get_seq_length()) if cache is not None else 0
        if length != tape.cache_lengths[step]:
            raise ValueError("differentiable replay cache length differs")
        kwargs = {key: value.to(device=device, copy=True)
                  if torch.is_tensor(value) else value
                  for key, value in tape.steps[step].items()}
        kwargs.update(past_key_values=cache, use_cache=True, return_dict=True)
        output = talker.model(**kwargs)
        cache = output.past_key_values
        if cache is None:
            raise ValueError("decoder did not return a KV cache")
        if step in decisions:
            hidden = output.last_hidden_state
            result[step] = (talker.codec_head(hidden)[0, -1].float(), hidden[:, -1:, :])
    return result


def forward_tape(talker: Any, tape: DecoderInputTape, decision: int) -> Any:
    """Run the exact captured prefix, returning the selected raw score row."""
    return forward_tape_rows(talker, tape, {decision})[decision][0]


class LoRAGates:
    """Freeze model weights; differentiate only scalar gates on FP32 deltas.

    Factors use full state_dict names and (B,A) order as in the beta pilot.
    Zero gates preserve the loaded anchor's forward values. At other strengths
    this is a dynamic additive delta, not the serialized BF16 weight contract.
    On exit hooks and requires_grad flags are restored even after exceptions.
    """

    def __init__(self, model: Any, factors: Mapping[str, tuple[Any, Any]], *,
                 scale: float, initial: float = 0.0, max_targets: int = 21) -> None:
        if not factors or len(factors) > max_targets:
            raise ValueError("nonempty bounded target set required")
        if not math.isfinite(scale) or not math.isfinite(initial):
            raise ValueError("finite gate scale/initial value required")
        self.model = model
        self.names = tuple(sorted(factors))
        self.factors = factors
        self.scale = scale
        torch = _torch()
        self.gates = torch.full((len(factors),), initial, dtype=torch.float32,
                                device=next(model.parameters()).device,
                                requires_grad=True)
        self._handles: list[Any] = []
        self._parameters: list[tuple[Any, bool]] = []

    def __enter__(self) -> LoRAGates:
        if self._parameters:
            raise RuntimeError("LoRA gate scope already active")
        torch = _torch()
        self._parameters = [(p, p.requires_grad) for p in self.model.parameters()]
        try:
            for parameter, _ in self._parameters:
                parameter.requires_grad_(False)
            for index, name in enumerate(self.names):
                if not name.endswith(".weight"):
                    raise ValueError(f"not an exact weight target: {name}")
                try:
                    module = self.model.get_submodule(name.removesuffix(".weight"))
                except AttributeError as exc:
                    raise ValueError(f"unknown gate target: {name}") from exc
                if not isinstance(module, torch.nn.Linear):
                    raise ValueError(f"LoRA gate target is not Linear: {name}")
                b, a = (x.detach().to(device=module.weight.device, dtype=torch.float32)
                        for x in self.factors[name])
                if (
                    b.ndim != 2 or a.ndim != 2 or b.shape[1] != a.shape[0]
                    or (b.shape[0], a.shape[1]) != tuple(module.weight.shape)
                    or not torch.isfinite(b).all() or not torch.isfinite(a).all()
                ):
                    raise ValueError(f"invalid gate factors: {name}")

                def hook(module: Any, args: Any, output: Any, *,
                         index: int = index, b: Any = b, a: Any = a) -> Any:
                    del module
                    delta = torch.nn.functional.linear(
                        torch.nn.functional.linear(args[0].float(), a), b
                    ) * self.scale
                    return (output.float() + self.gates[index] * delta).to(output.dtype)

                self._handles.append(module.register_forward_hook(hook))
        except BaseException:
            self.__exit__(None, None, None)
            raise
        return self

    def __exit__(self, *_: Any) -> None:
        for handle in reversed(self._handles):
            handle.remove()
        self._handles.clear()
        for parameter, flag in self._parameters:
            parameter.requires_grad_(flag)
        self._parameters.clear()


class MLPActivationGradients:
    """Retain selected gated-neuron tensors without detaching LoRA gradients.

    The site is the input to down_proj, not the hidden-width MLP output. This
    scope does not alter values. Use autograd.grad(metric, records) to obtain
    derivatives, then multiply by a specified donor-minus-recipient change for
    an attribution estimate. Gradients alone are not neuron importance scores.
    """

    def __init__(self, talker: Any, layers: Sequence[int], *, max_records: int = 51):
        if (not layers or len(set(layers)) != len(layers) or max_records < 1
                or any(type(i) is not int or i < 0 for i in layers)):
            raise ValueError("unique nonnegative layers and positive cap required")
        self.talker = talker
        self.layers = tuple(layers)
        self.max_records = max_records
        self.records: list[tuple[int, Any]] = []
        self._handles: list[Any] = []

    def __enter__(self) -> MLPActivationGradients:
        if self._handles:
            raise RuntimeError("activation gradient scope already active")
        self.records.clear()
        try:
            for layer in self.layers:
                module = self.talker.model.layers[layer].mlp.down_proj

                def hook(module: Any, args: tuple, *, layer: int = layer) -> tuple:
                    del module
                    if len(self.records) >= self.max_records:
                        raise RuntimeError("activation gradient record budget exceeded")
                    value = args[0]
                    if not value.requires_grad:
                        value = value.detach().requires_grad_(True)
                    self.records.append((layer, value))
                    return (value, *args[1:])

                self._handles.append(module.register_forward_pre_hook(hook))
        except BaseException:
            self.__exit__(None, None, None)
            raise
        return self

    def __exit__(self, *_: Any) -> None:
        for handle in reversed(self._handles):
            handle.remove()
        self._handles.clear()


def integrated_gate_attribution(evaluate: Callable[[], Any], gates: Any,
                                start: Any, end: Any, *, steps: int = 8) -> dict:
    """Trapezoid IG on scalar gates with completeness residual, not EAP-IG.

    Restore gate values even if evaluation fails. Callers must also compare
    bounded finite differences and actual materialized edits on real models.
    """
    torch = _torch()
    if steps < 2 or start.shape != gates.shape or end.shape != gates.shape:
        raise ValueError("matching gate endpoints and at least two intervals required")
    original = gates.detach().clone()
    total = torch.zeros_like(gates)
    values = []
    try:
        for step in range(steps + 1):
            with torch.no_grad():
                gates.copy_(start + (end - start) * (step / steps))
            metric = evaluate()
            gradient, = torch.autograd.grad(metric, gates)
            if not torch.isfinite(gradient).all() or not torch.isfinite(metric):
                raise ValueError("nonfinite gate derivative or metric")
            total += gradient.detach() * (0.5 if step in (0, steps) else 1.0)
            values.append(float(metric.detach()))
        attribution = (end - start) * total / steps
        return {"attribution": attribution.detach(), "metrics": values,
                "completeness_residual": values[-1] - values[0]
                - float(attribution.sum())}
    finally:
        with torch.no_grad():
            gates.copy_(original)
