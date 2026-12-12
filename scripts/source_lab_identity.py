"""Identity and immutability checks for the source-lab model directory.

The source lab deliberately loads a directory while historical receipts often
refer to a separate monolithic checkpoint.  This module binds those two views
by hashing the tensors that the directory's HF index actually names, together
with the tokenizer/codec/config files used by ``from_pretrained``.
"""

from __future__ import annotations

import hashlib
import json
import math
import struct
import sys
from pathlib import Path
from typing import Any

_DTYPE_BYTES = {
    "BOOL": 1,
    "U8": 1,
    "I8": 1,
    "I16": 2,
    "U16": 2,
    "BF16": 2,
    "F16": 2,
    "I32": 4,
    "U32": 4,
    "F32": 4,
    "I64": 8,
    "U64": 8,
    "F64": 8,
}


def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        while block := stream.read(1024 * 1024):
            digest.update(block)
    return digest.hexdigest()


def _header(path: Path) -> tuple[dict[str, Any], int]:
    size_on_disk = path.stat().st_size
    with path.open("rb") as stream:
        prefix = stream.read(8)
        if len(prefix) != 8:
            raise ValueError(f"missing safetensors header: {path}")
        header_size = struct.unpack("<Q", prefix)[0]
        if not 2 <= header_size <= min(16 * 1024**2, size_on_disk - 8):
            raise ValueError(f"invalid safetensors header size: {path}")
        header = json.loads(stream.read(header_size))
    if not isinstance(header, dict):
        raise ValueError(f"invalid safetensors header object: {path}")
    previous_end = 0
    for name, spec in header.items():
        if name == "__metadata__":
            continue
        if not isinstance(spec, dict):
            raise ValueError(f"invalid tensor specification: {name}")
        dtype = spec.get("dtype")
        shape = spec.get("shape")
        offsets = spec.get("data_offsets")
        if dtype not in _DTYPE_BYTES or not isinstance(shape, list):
            raise ValueError(f"unsupported tensor specification: {name}")
        if any(type(item) is not int or item < 0 for item in shape):
            raise ValueError(f"invalid tensor shape: {name}")
        if (
            not isinstance(offsets, list)
            or len(offsets) != 2
            or any(type(item) is not int or item < 0 for item in offsets)
        ):
            raise ValueError(f"invalid tensor offsets: {name}")
        start, end = offsets
        if (
            start != previous_end
            or end - start != math.prod(shape) * _DTYPE_BYTES[dtype]
        ):
            raise ValueError(f"non-dense tensor payload: {name}")
        previous_end = end
    if previous_end != size_on_disk - 8 - header_size:
        raise ValueError(f"safetensors payload length mismatch: {path}")
    return header, 8 + header_size


def _tensor_manifest(path: Path) -> dict[str, dict[str, Any]]:
    header, data_offset = _header(path)
    result: dict[str, dict[str, Any]] = {}
    with path.open("rb") as stream:
        for name, spec in header.items():
            if name == "__metadata__":
                continue
            start, end = spec["data_offsets"]
            stream.seek(data_offset + start)
            digest = hashlib.sha256()
            remaining = end - start
            while remaining:
                block = stream.read(min(1024 * 1024, remaining))
                if not block:
                    raise ValueError(f"truncated tensor payload: {name}")
                digest.update(block)
                remaining -= len(block)
            result[name] = {
                "dtype": spec["dtype"],
                "shape": spec["shape"],
                "bytes": end - start,
                "sha256": digest.hexdigest(),
            }
    return result


def _is_weight_file(path: Path) -> bool:
    return path.name.endswith(".safetensors") and (
        path.name == "model.safetensors" or path.name.startswith("model-")
    )


def build_auxiliary_identity(model_dir: Path) -> dict[str, dict[str, Any]]:
    """Hash tokenizer/codec/config inputs without opening model weights."""
    auxiliary: dict[str, dict[str, Any]] = {}
    for path in sorted(model_dir.rglob("*")):
        if path.is_symlink():
            raise ValueError(f"symlink in model directory is not accepted: {path}")
        if not path.is_file():
            continue
        relative = path.relative_to(model_dir)
        if relative.parent == Path(".") and _is_weight_file(path):
            continue
        if path.suffix.lower() in {
            ".json",
            ".txt",
            ".model",
            ".vocab",
            ".merges",
            ".safetensors",
        }:
            auxiliary[relative.as_posix()] = {
                "bytes": path.stat().st_size,
                "sha256": sha256(path),
            }
    return auxiliary


def resident_tensor_identity(
    tensor: Any, *, chunk_bytes: int = 1024 * 1024
) -> dict[str, Any]:
    """Hash raw tensor bytes using bounded CPU transfers, including BF16.

    Non-contiguous inputs fail closed instead of silently allocating a complete
    contiguous copy. Model state tensors are expected to be contiguous. The
    uint8 view preserves BF16 bits and avoids NumPy's unsupported BF16 dtype.
    """
    import torch

    if type(chunk_bytes) is not int or chunk_bytes <= 0:
        raise ValueError("tensor hash chunk_bytes must be positive")
    if sys.byteorder != "little":
        raise ValueError("safetensors raw identity requires little-endian tensors")
    dtype_names = {
        "torch.bool": "BOOL",
        "torch.uint8": "U8",
        "torch.int8": "I8",
        "torch.int16": "I16",
        "torch.uint16": "U16",
        "torch.bfloat16": "BF16",
        "torch.float16": "F16",
        "torch.int32": "I32",
        "torch.uint32": "U32",
        "torch.float32": "F32",
        "torch.int64": "I64",
        "torch.uint64": "U64",
        "torch.float64": "F64",
    }
    dtype = dtype_names.get(str(tensor.dtype))
    if dtype is None or tensor.layout != torch.strided or not tensor.is_contiguous():
        raise ValueError("raw tensor identity requires a supported contiguous tensor")
    raw = tensor.detach().reshape(-1).view(torch.uint8)
    digest = hashlib.sha256()
    for offset in range(0, raw.numel(), chunk_bytes):
        chunk = raw[offset : offset + chunk_bytes].to(device="cpu")
        digest.update(memoryview(chunk.numpy()))
    return {
        "dtype": dtype,
        "shape": list(tensor.shape),
        "bytes": raw.numel(),
        "sha256": digest.hexdigest(),
    }


def build_model_dir_identity(model_dir: Path) -> dict[str, Any]:
    """Hash the exact indexed tensors and auxiliary model inputs."""
    model_dir = model_dir.resolve(strict=True)
    index_path = model_dir / "model.safetensors.index.json"
    monolith = model_dir / "model.safetensors"
    if index_path.exists():
        index = json.loads(index_path.read_text(encoding="utf-8"))
        weight_map = index.get("weight_map")
        if not isinstance(weight_map, dict) or not weight_map:
            raise ValueError("model index has no weight_map")
    elif monolith.exists():
        weight_map = {name: monolith.name for name in _tensor_manifest(monolith)}
        index = {"weight_map": weight_map}
    else:
        raise ValueError("model directory has no safetensors index or monolith")

    shard_manifests: dict[str, dict[str, dict[str, Any]]] = {}
    tensors: dict[str, dict[str, Any]] = {}
    for shard in sorted(set(weight_map.values())):
        shard_path = model_dir / shard
        if not shard_path.is_file() or shard_path.is_symlink():
            raise ValueError(f"indexed weight shard is not a regular file: {shard}")
        manifest = _tensor_manifest(shard_path)
        shard_manifests[shard] = manifest
        tensors.update(manifest)
    if set(tensors) != set(weight_map):
        missing = sorted(set(weight_map) - set(tensors))
        extra = sorted(set(tensors) - set(weight_map))
        raise ValueError(
            f"weight index mismatch (missing={missing[:3]}, extra={extra[:3]})"
        )
    for name, shard in weight_map.items():
        if name not in shard_manifests[shard]:
            raise ValueError(f"weight index points to missing tensor: {name}")

    return {
        "model_dir": str(model_dir),
        "index_sha256": sha256(index_path) if index_path.exists() else None,
        "weight_map": weight_map,
        "tensor_count": len(tensors),
        "tensors": tensors,
        "auxiliary": build_auxiliary_identity(model_dir),
    }


def validate_model_dir_identity(
    model_dir: Path,
    identity_manifest: Path | None = None,
    checkpoint_weights: Path | None = None,
    checkpoint_sha256: str | None = None,
    checkpoint_model_dir: Path | None = None,
) -> dict[str, Any]:
    """Validate the directory actually passed to ``from_pretrained``.

    ``identity_manifest`` may be a sharder receipt (``tensors``), a full
    ``build_model_dir_identity`` result, or a wrapper with ``identity``.
    ``checkpoint_weights`` is compared tensor-by-tensor, not merely by hashing
    an unrelated file. Its source directory also supplies the exact auxiliary
    identity, unless ``checkpoint_model_dir`` is explicitly supplied. Only the
    root sharding index is excluded from that cross-layout comparison.
    """
    actual = build_model_dir_identity(model_dir)
    expected: dict[str, Any] | None = None
    if identity_manifest is not None:
        expected_value = json.loads(identity_manifest.read_text(encoding="utf-8-sig"))
        expected = expected_value.get("identity", expected_value)
        expected_tensors = expected.get("tensors")
        if (
            not isinstance(expected_tensors, dict)
            or expected_tensors != actual["tensors"]
        ):
            raise ValueError("identity manifest tensors differ from loaded model_dir")
        expected_auxiliary = expected.get("auxiliary")
        if expected_auxiliary is not None and expected_auxiliary != actual["auxiliary"]:
            raise ValueError("identity manifest auxiliary files differ from model_dir")
    if checkpoint_weights is not None:
        if not checkpoint_sha256:
            raise ValueError("checkpoint SHA-256 is required with checkpoint weights")
        if sha256(checkpoint_weights) != checkpoint_sha256:
            raise ValueError("checkpoint SHA-256 differs from frozen identity")
        monolith = _tensor_manifest(checkpoint_weights)
        if monolith != actual["tensors"]:
            raise ValueError("checkpoint tensors differ from loaded model_dir")
        actual["checkpoint_reference"] = {
            "path": str(checkpoint_weights.resolve()),
            "sha256": checkpoint_sha256,
            "verified": True,
        }
        if checkpoint_model_dir is None:
            checkpoint_model_dir = checkpoint_weights.parent
    if checkpoint_model_dir is not None:
        source = checkpoint_model_dir.resolve(strict=True)
        expected_auxiliary = build_auxiliary_identity(source)
        actual_auxiliary = dict(actual["auxiliary"])
        for auxiliary in (expected_auxiliary, actual_auxiliary):
            auxiliary.pop("model.safetensors.index.json", None)
        if expected_auxiliary != actual_auxiliary:
            raise ValueError("exact Base auxiliary files differ from loaded model_dir")
        actual["auxiliary_reference"] = {
            "model_dir": str(source),
            "file_count": len(expected_auxiliary),
            "verified": True,
            "excluded_layout_metadata": ["model.safetensors.index.json"],
        }
    return actual


def ensure_read_only_inputs(model_dir: Path) -> dict[str, int]:
    """Reject symlinks and report writable inputs before a diagnostic load.

    The source lab never writes model files.  Hard-linked auxiliaries are
    intentionally not chmod'ed (that would mutate the source cache); callers
    can use this report to fail closed or record the protection decision.
    """
    writable = 0
    files = 0
    for path in model_dir.rglob("*"):
        if path.is_symlink():
            raise ValueError(f"model input symlink is not allowed: {path}")
        if path.is_file():
            files += 1
            if path.stat().st_mode & 0o222:
                writable += 1
    return {
        "files": files,
        "writable_files": writable,
        "hardlink_write_policy": "no_writes",
    }
