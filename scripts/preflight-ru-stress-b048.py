"""Read-only, CPU-only provenance and BF16 parity gate for the b048 experiment."""

from __future__ import annotations

import argparse
import hashlib
import json
import runpy
from collections import defaultdict
from contextlib import nullcontext
from pathlib import Path
from typing import Any

import torch
from safetensors import safe_open

# The immutable projection of run-004's evidence excludes machine-local paths.
# See docs/cmp50hx-research/native-b048-development.md for the source bindings.
BASE_TENSORS = "3ce06bc5a415107e87a18cd1a9412f54cbc037115ca9dbda40e7f6d8c4b7e9d3"
AUXILIARY = "ccf12987eeab805384d3b32fe86dabf328960bbb8d588525b848c16e40f40a15"
B048_TARGETS = "bc62ee4679c215a09a5f10b940beab8f6f2276aea1de8ef3ff6b289c96c9bd18"
INDEX = "9808ee3df117a68aa209c4893b662f1307ec94cc9cece9012ceeb374e6258730"
ADAPTER_JSON = "74739990425f2c4a1f49546ce27525b10bd9f98f3b7592cf3e8be912a5c26aa5"


def digest(rows: dict[str, Any]) -> str:
    payload = json.dumps(rows, sort_keys=True, separators=(",", ":")).encode()
    return hashlib.sha256(payload).hexdigest()


def tensor_sha(value: torch.Tensor) -> str:
    if value.dtype != torch.bfloat16 or not value.is_contiguous():
        raise ValueError("expected contiguous BF16 input")
    return hashlib.sha256(memoryview(value.view(torch.uint8).numpy())).hexdigest()


def verify_files(base: Path, lab: Path, sha: Any) -> dict[str, str]:
    index = lab / "model.safetensors.index.json"
    if sha(index) != INDEX:
        raise ValueError("wrong source-lab index")
    files = {
        "model.safetensors.index.json": {"bytes": index.stat().st_size, "sha256": INDEX}
    }
    for name in (
        "config.json",
        "generation_config.json",
        "merges.txt",
        "tokenizer_config.json",
        "vocab.json",
        "speech_tokenizer/config.json",
        "speech_tokenizer/configuration.json",
        "speech_tokenizer/model.safetensors",
        "speech_tokenizer/preprocessor_config.json",
    ):
        fingerprint = sha(base / name)
        if fingerprint != sha(lab / name):
            raise ValueError(f"mismatched auxiliary file: {name}")
        files[name] = {"bytes": (base / name).stat().st_size, "sha256": fingerprint}
    if digest(files) != AUXILIARY:
        raise ValueError("auxiliary files differ from the frozen source lab")
    return json.loads(index.read_bytes())["weight_map"]


def verify_sources(
    base: Path, lab: Path, adapter: Path, merged_dir: Path | None = None
) -> dict[str, Any]:
    """Bind the pinned monolith to the lab and reconstruct without saving."""
    merge = runpy.run_path(
        str(Path(__file__).with_name("merge-russian-stress-lora.py"))
    )
    sha = merge["sha256_file"]
    weights = base / "model.safetensors"
    factors = adapter / "adapter.safetensors"
    metadata = adapter / "adapter.json"
    if sha(weights) != merge["EXPECTED_BASE_SHA256"]:
        raise ValueError("unexpected Base checkpoint")
    if (
        sha(factors) != merge["EXPECTED_ADAPTER_SHA256"]
        or sha(metadata) != ADAPTER_JSON
    ):
        raise ValueError("unexpected adapter or adapter metadata")
    rank, alpha = merge["_validate_provenance"](
        json.loads(metadata.read_bytes()), merge["EXPECTED_BASE_REVISION"]
    )
    pairs = merge["_pair_lora_tensors"](factors, merge["EXPECTED_LORA_PAIRS"])
    weight_map = verify_files(base, lab, sha)
    shards: dict[str, set[str]] = defaultdict(set)
    for name, file_name in weight_map.items():
        shards[file_name].add(name)
    talker = {"talker.model." + stem + ".weight": keys for stem, keys in pairs.items()}
    tensors: dict[str, dict[str, Any]] = {}
    targets: dict[str, str] = {}
    checkpoint = merged_dir / "model.safetensors" if merged_dir is not None else None
    if merged_dir is not None:
        for name in merge["CONVERTER_METADATA_FILES"]:
            if sha(base / name) != sha(merged_dir / name):
                raise ValueError(f"unverified merged metadata: {name}")
    candidate = (
        safe_open(str(checkpoint), framework="pt", device="cpu")
        if checkpoint is not None
        else nullcontext()
    )
    with (
        safe_open(str(weights), framework="pt", device="cpu") as source,
        safe_open(str(factors), framework="pt", device="cpu") as lora,
        candidate as saved,
    ):
        if (
            set(weight_map) != set(source.keys())
            or not talker.keys() <= weight_map.keys()
        ):
            raise ValueError("Base tensor names differ")
        if saved is not None and set(saved.keys()) != set(source.keys()):
            raise ValueError("merged checkpoint tensor names differ")
        for file_name, keys in shards.items():
            with safe_open(str(lab / file_name), framework="pt", device="cpu") as shard:
                if set(shard.keys()) != keys:
                    raise ValueError(f"unexpected shard contents: {file_name}")
                for key in sorted(keys):
                    tensor = source.get_tensor(key)
                    other = shard.get_tensor(key)
                    if (
                        tensor.shape != other.shape
                        or other.dtype != tensor.dtype
                        or not torch.equal(
                            tensor.view(torch.uint8), other.view(torch.uint8)
                        )
                    ):
                        raise ValueError(f"Base bytes, shape or dtype differ: {key}")
                    tensors[key] = {
                        "dtype": "BF16",
                        "shape": list(tensor.shape),
                        "bytes": tensor.nbytes,
                        "sha256": tensor_sha(tensor),
                    }
                    expected = tensors[key]["sha256"]
                    if key in talker:
                        a_key, b_key = talker[key]
                        a = lora.get_tensor(a_key).float()
                        b = lora.get_tensor(b_key).float()
                        if a.shape != (rank, tensor.shape[1]) or b.shape != (
                            tensor.shape[0],
                            rank,
                        ):
                            raise ValueError(f"unexpected factor shape: {key}")
                        raw_delta = torch.matmul(b, a) * (alpha / rank)
                        merged = (tensor.float() + raw_delta * 0.48).to(tensor.dtype)
                        expected = targets[key] = tensor_sha(merged)
                    if saved is not None:
                        actual = saved.get_tensor(key)
                        if (
                            actual.shape != tensor.shape
                            or tensor_sha(actual) != expected
                        ):
                            raise ValueError(f"serialized tensor differs: {key}")
    if digest(tensors) != BASE_TENSORS or digest(targets) != B048_TARGETS:
        raise ValueError("raw Base or reconstructed beta=.48 differs from the lab")
    return {
        "stage": "cpu_preflight_only",
        "torch": torch.__version__,
        "base_sha256": merge["EXPECTED_BASE_SHA256"],
        "adapter_sha256": merge["EXPECTED_ADAPTER_SHA256"],
        "adapter_json_sha256": ADAPTER_JSON,
        "lab_index_sha256": INDEX,
        "auxiliary_sha256": AUXILIARY,
        "base_tensors_sha256": BASE_TENSORS,
        "target_sha256": B048_TARGETS,
        "tensors": len(tensors),
        "targets": len(targets),
        "non_targets": len(tensors) - len(targets),
        "shards": len(shards),
        "adapter_strength": 0.48,
        "merged_sha256": sha(checkpoint) if checkpoint else None,
        "checkpoint_written": False,
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--base-dir", required=True, type=Path)
    parser.add_argument("--adapter-dir", required=True, type=Path)
    parser.add_argument("--lab-base-dir", required=True, type=Path)
    parser.add_argument(
        "--merged-dir", type=Path, help="optionally verify a separate merged checkpoint"
    )
    args = parser.parse_args()
    torch.set_num_threads(3)
    result = verify_sources(
        args.base_dir, args.lab_base_dir, args.adapter_dir, args.merged_dir
    )
    print(json.dumps(result, indent=2))
