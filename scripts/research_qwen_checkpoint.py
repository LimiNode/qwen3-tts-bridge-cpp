"""Load an exact local BF16 checkpoint into an existing source-lab model.

Only weight loading is changed: no hooks, weight arithmetic or adapter edits.
The reader never mmap's the monolith and holds at most one tensor in CPU RAM.
The lab must abort a process on any error; a partially loaded model is unusable.
"""

from __future__ import annotations

import hashlib
import json
import struct
from pathlib import Path
from typing import Any


def load_exact_bf16(model: Any, path: Path, expected_sha256: str) -> dict[str, Any]:
    """Copy all saved parameters and verify GPU round-trip bytes for each one."""
    import torch

    with path.open("rb") as stream:
        digest = hashlib.file_digest(stream, "sha256").hexdigest()
    if digest != expected_sha256:
        raise ValueError("checkpoint SHA-256 differs from frozen identity")
    state = model.state_dict()
    with path.open("rb") as stream:
        header_size = struct.unpack("<Q", stream.read(8))[0]
        if header_size > 16 * 1024**2:
            raise ValueError("unreasonable checkpoint header")
        header = json.loads(stream.read(header_size))
        data_offset = 8 + header_size
        specs = {key: spec for key, spec in header.items() if key != "__metadata__"}
        if set(specs) != set(state):
            raise ValueError("saved and resident state keys differ")
        # Validate every entry before the first resident parameter is changed.
        for key, spec in specs.items():
            if spec["dtype"] != "BF16" or state[key].dtype != torch.bfloat16:
                raise ValueError(f"BF16-only source checkpoint loader: {key}")
            start, end = spec["data_offsets"]
            if (
                list(state[key].shape) != spec["shape"]
                or end - start != state[key].numel() * 2
            ):
                raise ValueError(f"tensor shape/byte mismatch: {key}")
        tensors = {}
        with torch.inference_mode():
            for key, spec in specs.items():
                start, end = spec["data_offsets"]
                stream.seek(data_offset + start)
                buffer = bytearray(end - start)
                if stream.readinto(buffer) != len(buffer):
                    raise ValueError(f"truncated tensor: {key}")
                value = torch.frombuffer(buffer, dtype=torch.bfloat16).reshape(
                    spec["shape"]
                )
                source_hash = hashlib.sha256(buffer).hexdigest()
                state[key].copy_(value)
                roundtrip = (
                    state[key].detach().cpu().contiguous().view(torch.uint8).numpy()
                )
                if hashlib.sha256(roundtrip).hexdigest() != source_hash:
                    raise ValueError(f"resident tensor differs after copy: {key}")
                tensors[key] = source_hash
                del value, buffer, roundtrip
    return {
        "checkpoint_sha256": digest,
        "tensor_count": len(tensors),
        "all_resident_tensors_byte_identical": True,
        "largest_tensor_bytes": max(
            spec["data_offsets"][1] - spec["data_offsets"][0] for spec in specs.values()
        ),
        "tensors": tensors,
    }
