"""Repack local safetensors without mmap or full-checkpoint RAM allocation.

Tensor payloads are copied byte-for-byte in 8 MiB blocks. Every source and
destination tensor is independently hashed; dtype and shape must also agree.
Auxiliary files are hard-linked, not copied, and must be treated as immutable.
This is a research preparation tool, not a model converter.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import math
import os
import struct
from pathlib import Path
from typing import Any, BinaryIO

BLOCK_BYTES = 8 * 1024**2
DTYPE_BYTES = {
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


def read_header(path: Path) -> tuple[dict[str, Any], int]:
    """Validate the dense safetensors layout without mapping its payload."""
    with path.open("rb") as stream:
        prefix = stream.read(8)
        if len(prefix) != 8:
            raise ValueError("missing safetensors header")
        size = struct.unpack("<Q", prefix)[0]
        if not 2 <= size <= min(16 * 1024**2, path.stat().st_size - 8):
            raise ValueError("invalid safetensors header size")
        header = json.loads(stream.read(size))
    if not isinstance(header, dict):
        raise ValueError("expected safetensors object")
    specs = [(key, spec) for key, spec in header.items() if key != "__metadata__"]
    previous_end = 0
    for key, spec in sorted(specs, key=lambda pair: pair[1]["data_offsets"][0]):
        dtype = spec["dtype"]
        shape = spec["shape"]
        start, end = spec["data_offsets"]
        if dtype not in DTYPE_BYTES or not isinstance(shape, list):
            raise ValueError(f"unsupported tensor: {key}")
        if any(type(d) is not int or d < 0 for d in shape):
            raise ValueError(f"invalid shape: {key}")
        if type(start) is not int or type(end) is not int:
            raise ValueError(f"invalid offsets: {key}")
        if (
            start != previous_end
            or end - start != math.prod(shape) * DTYPE_BYTES[dtype]
        ):
            raise ValueError(f"invalid tensor extent: {key}")
        previous_end = end
    if previous_end != path.stat().st_size - 8 - size:
        raise ValueError("payload length does not match tensor extents")
    return header, 8 + size


def hash_range(stream: BinaryIO, start: int, count: int) -> str:
    stream.seek(start)
    digest = hashlib.sha256()
    while count:
        block = stream.read(min(count, BLOCK_BYTES))
        if not block:
            raise ValueError("truncated tensor payload")
        digest.update(block)
        count -= len(block)
    return digest.hexdigest()


def tensor_manifest(path: Path) -> dict[str, dict[str, Any]]:
    header, offset = read_header(path)
    result = {}
    with path.open("rb") as stream:
        for key, spec in header.items():
            if key == "__metadata__":
                continue
            start, end = spec["data_offsets"]
            result[key] = {
                "dtype": spec["dtype"],
                "shape": spec["shape"],
                "bytes": end - start,
                "sha256": hash_range(stream, offset + start, end - start),
            }
    return result


def shard_checkpoint(
    source: Path, destination: Path, max_shard_bytes: int
) -> dict[str, Any]:
    """Write a new HF sharded directory and verify every tensor before return."""
    source = source.resolve(strict=True)
    destination = destination.resolve()
    if max_shard_bytes <= 0:
        raise ValueError("max_shard_bytes must be positive")
    if (
        source == destination
        or source in destination.parents
        or destination in source.parents
    ):
        raise ValueError("source and destination must not overlap")
    if destination.exists():
        raise FileExistsError(f"refusing to overwrite {destination}")
    model = source / "model.safetensors"
    header, data_offset = read_header(model)
    ordered = sorted(
        ((k, v) for k, v in header.items() if k != "__metadata__"),
        key=lambda item: item[1]["data_offsets"][0],
    )
    groups: list[list[tuple[str, Any]]] = []
    current: list[tuple[str, Any]] = []
    size = 0
    for key, spec in ordered:
        start, end = spec["data_offsets"]
        if current and size + end - start > max_shard_bytes:
            groups.append(current)
            current, size = [], 0
        current.append((key, spec))
        size += end - start
    if current:
        groups.append(current)
    destination.mkdir(parents=True)
    weight_map = {}
    manifest = {}
    with model.open("rb") as input_stream:
        for index, group in enumerate(groups, 1):
            name = f"model-{index:05d}-of-{len(groups):05d}.safetensors"
            shard_header: dict[str, Any] = {"__metadata__": {"format": "pt"}}
            cursor = 0
            for key, spec in group:
                start, end = spec["data_offsets"]
                shard_header[key] = {
                    **spec,
                    "data_offsets": [cursor, cursor + end - start],
                }
                cursor += end - start
                weight_map[key] = name
            encoded = json.dumps(shard_header, separators=(",", ":")).encode("utf-8")
            encoded += b" " * (-len(encoded) % 8)
            with (destination / name).open("xb") as output_stream:
                output_stream.write(struct.pack("<Q", len(encoded)))
                output_stream.write(encoded)
                for key, spec in group:
                    start, end = spec["data_offsets"]
                    input_stream.seek(data_offset + start)
                    remaining = end - start
                    digest = hashlib.sha256()
                    while remaining:
                        block = input_stream.read(min(remaining, BLOCK_BYTES))
                        if not block:
                            raise ValueError("source truncated during sharding")
                        output_stream.write(block)
                        digest.update(block)
                        remaining -= len(block)
                    manifest[key] = {
                        "dtype": spec["dtype"],
                        "shape": spec["shape"],
                        "bytes": end - start,
                        "sha256": digest.hexdigest(),
                    }
            if tensor_manifest(destination / name) != {
                key: manifest[key] for key, _ in group
            }:
                raise ValueError(f"tensor identity mismatch: {name}")
    # Never copy the monolith or a stale index. Link only regular auxiliary files.
    for item in source.rglob("*"):
        relative = item.relative_to(source)
        if (
            ".cache" in relative.parts
            or item.name in ("model.safetensors", "model.safetensors.index.json")
            and len(relative.parts) == 1
        ):
            continue
        target = destination / relative
        if item.is_symlink():
            raise ValueError(f"auxiliary symlink is not supported: {relative}")
        if item.is_dir():
            target.mkdir(exist_ok=True)
        elif item.is_file():
            target.parent.mkdir(parents=True, exist_ok=True)
            os.link(item, target)
    index_value = {
        "metadata": {"total_size": sum(v["bytes"] for v in manifest.values())},
        "weight_map": weight_map,
    }
    (destination / "model.safetensors.index.json").write_text(
        json.dumps(index_value, indent=2) + "\n", encoding="utf-8"
    )
    return {
        "status": "all_tensors_byte_identical",
        "tensor_count": len(manifest),
        "shard_count": len(groups),
        "max_shard_bytes": max_shard_bytes,
        "largest_tensor_bytes": max(v["bytes"] for v in manifest.values()),
        "io_block_bytes": BLOCK_BYTES,
        "auxiliary_files": "immutable_hardlinks",
        "tensors": manifest,
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source", type=Path, required=True)
    parser.add_argument("--destination", type=Path, required=True)
    parser.add_argument("--receipt", type=Path, required=True)
    parser.add_argument("--max-shard-mib", type=int, default=256)
    args = parser.parse_args()
    if args.receipt.exists():
        raise FileExistsError(args.receipt)
    result = shard_checkpoint(
        args.source, args.destination, args.max_shard_mib * 1024**2
    )
    args.receipt.parent.mkdir(parents=True, exist_ok=True)
    with args.receipt.open("x", encoding="utf-8") as stream:
        json.dump(result, stream, indent=2)
        stream.write("\n")
    print(
        f"Verified {result['tensor_count']} tensors in {result['shard_count']} shards"
    )


if __name__ == "__main__":
    main()
