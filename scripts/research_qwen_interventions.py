"""Bounded, reversible PyTorch interventions for the offline Qwen source lab.

These tools never reuse or manage a KV cache. The caller must create a fresh
cache for each forward trajectory, including the baseline after restoration.
Pass the actual Talker (``model.talker``), not a generation wrapper.
"""

import math
import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Any


@dataclass(frozen=True, slots=True)
class ActivationTarget:
    """An exact decoder layer and hook site, before the final model RMSNorm.

    ``residual`` is the layer output; ``residual_input`` is its input.
    ``attention`` and ``mlp`` are branch outputs before residual addition.
    ``mlp_intermediate`` is the input to down_proj (gated MLP neurons),
    not the hidden-width output of the complete MLP.
    """

    layer: int
    component: str

    def __post_init__(self) -> None:
        if type(self.layer) is not int or self.layer < 0:
            raise ValueError("layer must be a non-negative integer")
        if self.component not in {
            "residual_input", "residual", "attention", "mlp", "mlp_intermediate"
        }:
            raise ValueError(f"unsupported activation component: {self.component}")


@dataclass(frozen=True, slots=True)
class ActivationRecord:
    """An owned, detached CPU snapshot; call_index is local to its hook site."""

    target: ActivationTarget
    call_index: int
    tensor: Any


def _torch() -> Any:
    import torch  # type: ignore[import-not-found]

    return torch


def _positive_limit(value: int, name: str) -> None:
    if type(value) is not int or value <= 0:
        raise ValueError(f"{name} must be a positive integer")


def _positions(values: Sequence[int] | None) -> tuple[int, ...] | None:
    if values is None:
        return None
    result = tuple(values)
    if not result or any(type(value) is not int or value < 0 for value in result):
        raise ValueError("token_positions must contain non-negative integers")
    if len(set(result)) != len(result):
        raise ValueError("token_positions must be unique")
    return result


def _select(tensor: Any, positions: tuple[int, ...] | None) -> Any:
    if tensor.ndim < 2:
        raise ValueError("activation must have sequence and feature dimensions")
    if positions is None:
        return tensor
    if max(positions) >= tensor.shape[-2]:
        raise ValueError("token position exceeds the current sequence length")
    indices = _torch().tensor(positions, device=tensor.device)
    return tensor.index_select(-2, indices)


def _replace_selection(
    tensor: Any, replacement: Any, positions: tuple[int, ...] | None
) -> Any:
    selected = _select(tensor, positions)
    if selected.shape != replacement.shape or selected.dtype != replacement.dtype:
        raise ValueError("activation replacement must match shape and dtype")
    replacement = replacement.to(device=tensor.device)
    if positions is None:
        return replacement
    indices = _torch().tensor(positions, device=tensor.device)
    result = tensor.clone()
    result.index_copy_(-2, indices, replacement)
    return result


def _output_tensor(output: Any) -> Any:
    if _torch().is_tensor(output):
        return output
    if isinstance(output, (tuple, list)) and output and _torch().is_tensor(output[0]):
        return output[0]
    raise TypeError("hooked module must return a Tensor or a Tensor-first tuple/list")


def _with_tensor(output: Any, tensor: Any) -> Any:
    if _torch().is_tensor(output):
        return tensor
    if isinstance(output, tuple):
        return (tensor, *output[1:])
    return [tensor, *output[1:]]


class _HookContext:
    def __init__(self, talker: Any, targets: Sequence[ActivationTarget]) -> None:
        self.talker = talker
        self.targets = tuple(targets)
        if not self.targets or len(set(self.targets)) != len(self.targets):
            raise ValueError("targets must be non-empty and unique")
        self._handles: list[Any] = []
        self._active = False
        self._calls: dict[ActivationTarget, int] = {}

    def _site(self, target: ActivationTarget) -> tuple[Any, bool]:
        layers = self.talker.model.layers
        if target.layer >= len(layers):
            raise ValueError(f"layer {target.layer} does not exist")
        layer = layers[target.layer]
        if target.component == "residual_input":
            return layer, True
        if target.component == "residual":
            return layer, False
        if target.component == "attention":
            return layer.self_attn, False
        if target.component == "mlp":
            return layer.mlp, False
        return layer.mlp.down_proj, True

    def _transform(self, target: ActivationTarget, call: int, tensor: Any) -> Any:
        raise NotImplementedError

    def _dispatch(self, target: ActivationTarget, tensor: Any) -> Any:
        call = self._calls.get(target, 0)
        self._calls[target] = call + 1
        return self._transform(target, call, tensor)

    def _hook(self, target: ActivationTarget, pre: bool) -> Any:
        if pre:
            def before(module: Any, args: tuple[Any, ...], kwargs: Any) -> Any:
                del module
                if args:
                    return (self._dispatch(target, args[0]), *args[1:]), kwargs
                if "hidden_states" not in kwargs:
                    raise ValueError("hook site has no hidden_states input")
                updated = dict(kwargs)
                updated["hidden_states"] = self._dispatch(
                    target, kwargs["hidden_states"]
                )
                return args, updated

            return before

        def after(module: Any, args: Any, output: Any) -> Any:
            del module, args
            tensor = _output_tensor(output)
            changed = self._dispatch(target, tensor)
            return output if changed is tensor else _with_tensor(output, changed)

        return after

    def __enter__(self) -> Any:
        if self._active:
            raise RuntimeError("hook context is already active")
        self._calls.clear()
        # Resolve every target before installing any hooks.
        sites = [(target, *self._site(target)) for target in self.targets]
        self._active = True
        try:
            for target, module, pre in sites:
                hook = self._hook(target, pre)
                handle = (
                    module.register_forward_pre_hook(hook, with_kwargs=True)
                    if pre else module.register_forward_hook(hook)
                )
                self._handles.append(handle)
        except BaseException:
            self._remove_hooks()
            raise
        return self

    def _remove_hooks(self) -> None:
        for handle in reversed(self._handles):
            handle.remove()
        self._handles.clear()
        self._active = False

    def __exit__(self, exc_type: Any, exc: Any, traceback: Any) -> bool:
        self._remove_hooks()
        return False


class ActivationCollector(_HookContext):
    """Collect only explicitly requested sites, with hard pre-copy budgets.

    A budget overrun raises instead of silently emitting incomplete evidence.
    Context reuse clears prior records; snapshots never alias model buffers.
    """

    def __init__(
        self, talker: Any, targets: Sequence[ActivationTarget], *,
        max_records: int = 256, max_bytes: int = 64 * 1024 * 1024,
        token_positions: Sequence[int] | None = None,
    ) -> None:
        super().__init__(talker, targets)
        _positive_limit(max_records, "max_records")
        _positive_limit(max_bytes, "max_bytes")
        self.max_records = max_records
        self.max_bytes = max_bytes
        self.token_positions = _positions(token_positions)
        self.records: list[ActivationRecord] = []
        self.bytes_recorded = 0

    def __enter__(self) -> Any:
        if self._active:
            raise RuntimeError("collector is already active")
        self.records.clear()
        self.bytes_recorded = 0
        return super().__enter__()

    def _transform(self, target: ActivationTarget, call: int, tensor: Any) -> Any:
        if len(self.records) >= self.max_records:
            raise RuntimeError("activation record budget exceeded")
        # Check selected size before index_select allocates a selected buffer.
        shape = list(tensor.shape)
        if len(shape) < 2:
            raise ValueError("activation must have sequence and feature dimensions")
        if self.token_positions is not None:
            if max(self.token_positions) >= shape[-2]:
                raise ValueError("token position exceeds the sequence length")
            shape[-2] = len(self.token_positions)
        byte_count = math.prod(shape) * tensor.element_size()
        if self.bytes_recorded + byte_count > self.max_bytes:
            raise RuntimeError("activation byte budget exceeded")
        snapshot = _select(tensor, self.token_positions).detach().to(
            device="cpu", copy=True
        )
        self.records.append(ActivationRecord(target, call, snapshot))
        self.bytes_recorded += byte_count
        return tensor

    def patches(self) -> dict[ActivationTarget, dict[int, Any]]:
        """Return snapshots indexed exactly as ActivationPatch expects."""
        result: dict[ActivationTarget, dict[int, Any]] = {}
        for record in self.records:
            result.setdefault(record.target, {})[record.call_index] = record.tensor
        return result

    def summary(self) -> list[dict[str, Any]]:
        """Return compact layer-wise diagnostics without serializing activations."""
        return [
            {
                "layer": record.target.layer,
                "component": record.target.component,
                "call_index": record.call_index,
                "shape": list(record.tensor.shape),
                "dtype": str(record.tensor.dtype),
                "l2_norm": float(record.tensor.float().norm().item()),
                "finite": bool(record.tensor.isfinite().all().item()),
            }
            for record in self.records
        ]


class ActivationPatch(_HookContext):
    """Patch exact sites/calls from another weight state's collected trajectory.

    Token positions, if selected during collection, must also be supplied here.
    Missing expected calls are an error; extras in the recipient run are untouched.
    """

    def __init__(
        self, talker: Any,
        patches: Mapping[ActivationTarget, Mapping[int, Any]], *,
        token_positions: Sequence[int] | None = None,
    ) -> None:
        super().__init__(talker, tuple(patches))
        self.token_positions = _positions(token_positions)
        self._patches: dict[ActivationTarget, dict[int, Any]] = {}
        for target, calls in patches.items():
            if not calls:
                raise ValueError("each patch target must specify at least one call")
            self._patches[target] = {}
            for call, tensor in calls.items():
                if type(call) is not int or call < 0:
                    raise ValueError("patch call indices must be non-negative integers")
                if not _torch().is_tensor(tensor) or not tensor.isfinite().all():
                    raise ValueError("patch must be a finite Tensor")
                self._patches[target][call] = tensor.detach().to("cpu", copy=True)
        self.applied: set[tuple[ActivationTarget, int]] = set()

    def __enter__(self) -> Any:
        if self._active:
            raise RuntimeError("patch is already active")
        self.applied.clear()
        return super().__enter__()

    def _transform(self, target: ActivationTarget, call: int, tensor: Any) -> Any:
        patch = self._patches[target].get(call)
        if patch is None:
            return tensor
        result = _replace_selection(tensor, patch, self.token_positions)
        self.applied.add((target, call))
        return result

    def __exit__(self, exc_type: Any, exc: Any, traceback: Any) -> bool:
        super().__exit__(exc_type, exc, traceback)
        expected = sum(len(calls) for calls in self._patches.values())
        if exc_type is None and len(self.applied) != expected:
            raise RuntimeError("not all requested activation patches were executed")
        return False


class NeuronAblation(_HookContext):
    """Zero selected last-axis neurons, optionally at selected token positions."""

    def __init__(
        self, talker: Any, targets: Sequence[ActivationTarget],
        neuron_indices: Sequence[int], *,
        token_positions: Sequence[int] | None = None,
    ) -> None:
        super().__init__(talker, targets)
        indices = _positions(neuron_indices)
        if indices is None:
            raise ValueError("neuron_indices must be explicit")
        self.neuron_indices = indices
        self.token_positions = _positions(token_positions)

    def _transform(self, target: ActivationTarget, call: int, tensor: Any) -> Any:
        del target, call
        if max(self.neuron_indices) >= tensor.shape[-1]:
            raise ValueError("neuron index exceeds component width")
        selected = _select(tensor, self.token_positions).clone()
        selected[..., list(self.neuron_indices)] = 0
        return _replace_selection(tensor, selected, self.token_positions)


class DirectionAblation(_HookContext):
    """Remove a fixed direction using an FP32 projection, preserving output dtype."""

    def __init__(
        self, talker: Any, targets: Sequence[ActivationTarget], direction: Any, *,
        strength: float = 1.0, token_positions: Sequence[int] | None = None,
    ) -> None:
        super().__init__(talker, targets)
        if not math.isfinite(strength) or not 0 <= strength <= 1:
            raise ValueError("direction strength must be finite and in [0, 1]")
        if (
            not _torch().is_tensor(direction) or direction.ndim != 1
            or not direction.is_floating_point() or not direction.isfinite().all()
        ):
            raise ValueError("direction must be a finite floating-point vector")
        vector = direction.detach().to(device="cpu", dtype=_torch().float32)
        norm = vector.norm().item()
        if not math.isfinite(norm) or norm == 0:
            raise ValueError("direction must have non-zero finite norm")
        self.direction = (vector / norm).clone()
        self.strength = strength
        self.token_positions = _positions(token_positions)

    def _transform(self, target: ActivationTarget, call: int, tensor: Any) -> Any:
        del target, call
        if self.direction.shape[0] != tensor.shape[-1]:
            raise ValueError("direction width does not match the component")
        selected = _select(tensor, self.token_positions)
        if self.strength == 0:
            return tensor
        vector = self.direction.to(tensor.device)
        work = selected.float()
        projection = (work * vector).sum(dim=-1, keepdim=True) * vector
        changed = (work - projection * self.strength).to(tensor.dtype)
        return _replace_selection(tensor, changed, self.token_positions)


def logit_lens(talker: Any, residual: Any) -> Any:
    """Apply the actual final RMSNorm and codec_head to an unnormalized residual."""
    if not _torch().is_tensor(residual) or residual.ndim < 2:
        raise ValueError("logit lens requires a residual Tensor")
    with _torch().no_grad():
        return talker.codec_head(talker.model.norm(residual))


def resolve_lora_strengths(
    target_names: Sequence[str], *, default: float = 0.0,
    layer_strengths: Mapping[int, float] | None = None,
    target_strengths: Mapping[str, float] | None = None,
) -> dict[str, float]:
    """Resolve exact target > layer > default strength for selective LoRA editing.

    This only resolves coefficients; adapters are not loaded into production.
    The caller supplies verified deltas/factors belonging to the exact Base.
    """
    names = tuple(target_names)
    if not names or len(set(names)) != len(names):
        raise ValueError("LoRA target names must be non-empty and unique")
    layer_strengths = dict(layer_strengths or {})
    target_strengths = dict(target_strengths or {})
    if set(target_strengths) - set(names):
        raise ValueError("strength override names an unknown LoRA target")
    layers: dict[str, int] = {}
    for name in names:
        match = re.search(r"(?:^|\.)layers\.(\d+)\.", name)
        if match is None:
            raise ValueError(f"LoRA target has no decoder layer: {name}")
        layers[name] = int(match.group(1))
    if any(type(layer) is not int for layer in layer_strengths):
        raise ValueError("layer strength keys must be integer layer indices")
    if set(layer_strengths) - set(layers.values()):
        raise ValueError("strength override names a layer without LoRA targets")
    values = [default, *layer_strengths.values(), *target_strengths.values()]
    if any(not math.isfinite(value) or not 0 <= value <= 1 for value in values):
        raise ValueError("LoRA strengths must be finite and in [0, 1]")
    return {
        name: target_strengths.get(name, layer_strengths.get(layers[name], default))
        for name in names
    }


class ReversibleWeightEdit:
    """Edit only named tensors and restore/verify them even after exceptions.

    ``mode='delta'`` adds ``strength[name] * edits[name]`` in FP32 and rounds
    once to the resident dtype. ``mode='replace'`` requires exact replacement
    dtypes and prohibits strengths. Snapshot storage is bounded before copying.
    This deliberately snapshots selected tensors, not the entire model state.
    """

    def __init__(
        self, model: Any, edits: Mapping[str, Any], *, mode: str = "delta",
        strengths: Mapping[str, float] | None = None,
        max_backup_bytes: int = 512 * 1024 * 1024,
    ) -> None:
        if mode not in {"delta", "replace"} or not edits:
            raise ValueError("non-empty edits and delta/replace mode are required")
        _positive_limit(max_backup_bytes, "max_backup_bytes")
        if mode == "replace" and strengths is not None:
            raise ValueError("replacement mode does not accept strengths")
        self.model = model
        self.edits = dict(edits)
        self.mode = mode
        self.strengths = dict(strengths or {})
        if set(self.strengths) - set(edits):
            raise ValueError("strength names a tensor that is not edited")
        if any(not math.isfinite(value) for value in self.strengths.values()):
            raise ValueError("weight-edit strengths must be finite")
        self.max_backup_bytes = max_backup_bytes
        self.backup_bytes = 0
        self.restored = False
        self._active = False
        self._originals: dict[str, Any] = {}
        self._state: dict[str, Any] = {}

    def __enter__(self) -> Any:
        if self._active:
            raise RuntimeError("weight edit is already active")
        state = self.model.state_dict()
        byte_count = 0
        for name, edit in self.edits.items():
            if name not in state:
                raise ValueError(f"unknown weight tensor: {name}")
            resident = state[name]
            if (
                not _torch().is_tensor(edit) or not edit.is_floating_point()
                or not resident.is_floating_point() or not edit.isfinite().all()
                or edit.shape != resident.shape
            ):
                raise ValueError(f"invalid weight edit tensor: {name}")
            if self.mode == "replace" and edit.dtype != resident.dtype:
                raise ValueError(f"replacement dtype mismatch: {name}")
            byte_count += resident.numel() * resident.element_size()
        if byte_count > self.max_backup_bytes:
            raise RuntimeError("weight backup byte budget exceeded")
        self._state = {name: state[name] for name in self.edits}
        self._originals = {
            name: tensor.detach().to(device="cpu", copy=True)
            for name, tensor in self._state.items()
        }
        self.backup_bytes = byte_count
        self.restored = False
        self._active = True
        try:
            with _torch().no_grad():
                for name, resident in self._state.items():
                    strength = self.strengths.get(name, 1.0)
                    if self.mode == "delta" and strength == 0:
                        continue
                    edit = self.edits[name].detach().to(resident.device)
                    replacement = (
                        resident.float() + edit.float() * strength
                        if self.mode == "delta" else edit
                    )
                    resident.copy_(replacement.to(resident.dtype))
        except BaseException:
            self.restore_and_verify()
            raise
        return self

    def restore_and_verify(self) -> None:
        """Restore every selected tensor, then verify byte-identical values."""
        if not self._active:
            return
        try:
            with _torch().no_grad():
                for name, original in self._originals.items():
                    self._state[name].copy_(original.to(self._state[name].device))
            for name, original in self._originals.items():
                actual = self._state[name].detach().to("cpu")
                if not _torch().equal(actual, original):
                    raise RuntimeError(
                        f"weight restoration verification failed: {name}"
                    )
            self.restored = True
        finally:
            self._active = False
            self._originals.clear()
            self._state.clear()

    def __exit__(self, exc_type: Any, exc: Any, traceback: Any) -> bool:
        self.restore_and_verify()
        return False
