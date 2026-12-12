"""Bounded byte-level sharding, independent of the research torch runtime."""

from __future__ import annotations

import importlib.util
import json
import os
import struct
import tempfile
import unittest
from pathlib import Path
from typing import Any


def load_sharder() -> Any:
    path = Path(__file__).parents[2] / "scripts" / "shard-qwen-checkpoint.py"
    spec = importlib.util.spec_from_file_location("shard_qwen_checkpoint", path)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class ShardQwenCheckpointTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.root = Path(self.temporary.name)
        self.source = self.root / "source"
        self.source.mkdir()
        self.destination = self.root / "sharded"
        self.sharder = load_sharder()
        # Hand-encoded BF16 data avoids requiring torch in normal worker CI.
        header = {
            "__metadata__": {"format": "pt"},
            "small": {"dtype": "BF16", "shape": [2], "data_offsets": [0, 4]},
            "large": {"dtype": "BF16", "shape": [5], "data_offsets": [4, 14]},
            "scalar": {"dtype": "I32", "shape": [], "data_offsets": [14, 18]},
        }
        encoded = json.dumps(header).encode()
        encoded += b" " * (-len(encoded) % 8)
        (self.source / "model.safetensors").write_bytes(
            struct.pack("<Q", len(encoded))
            + encoded
            + struct.pack("<7Hi", 0x3F80, 0x4000, 0, 1, 2, 3, 4, 42)
        )
        (self.source / "config.json").write_text("{}", encoding="utf-8")
        codec = self.source / "speech_tokenizer"
        codec.mkdir()
        (codec / "model.safetensors").write_bytes(b"codec-control")

    def test_round_trip_all_tensors_and_oversized_tensor(self) -> None:
        receipt = self.sharder.shard_checkpoint(self.source, self.destination, 8)
        self.assertEqual(receipt["shard_count"], 3)
        self.assertEqual(receipt["tensor_count"], 3)
        self.assertEqual(receipt["largest_tensor_bytes"], 10)
        expected = self.sharder.tensor_manifest(self.source / "model.safetensors")
        self.assertEqual(receipt["tensors"], expected)
        observed = {}
        for shard in self.destination.glob("*.safetensors"):
            observed.update(self.sharder.tensor_manifest(shard))
        self.assertEqual(observed, expected)
        index = json.loads(
            (self.destination / "model.safetensors.index.json").read_text()
        )
        self.assertEqual(set(index["weight_map"]), set(expected))
        self.assertFalse((self.destination / "model.safetensors").exists())
        self.assertTrue(
            os.path.samefile(
                self.source / "speech_tokenizer/model.safetensors",
                self.destination / "speech_tokenizer/model.safetensors",
            )
        )

    def test_rejects_existing_or_overlapping_output(self) -> None:
        with self.assertRaises(ValueError):
            self.sharder.shard_checkpoint(self.source, self.source / "nested", 8)
        self.destination.mkdir()
        with self.assertRaises(FileExistsError):
            self.sharder.shard_checkpoint(self.source, self.destination, 8)

    def test_truncated_payload_rejected_before_output(self) -> None:
        path = self.source / "model.safetensors"
        path.write_bytes(path.read_bytes()[:-1])
        with self.assertRaises(ValueError):
            self.sharder.shard_checkpoint(self.source, self.destination, 8)
        self.assertFalse(self.destination.exists())

    def test_hash_detects_corrupt_tensor(self) -> None:
        self.sharder.shard_checkpoint(self.source, self.destination, 8)
        shard = next(self.destination.glob("*.safetensors"))
        before = self.sharder.tensor_manifest(shard)
        value = bytearray(shard.read_bytes())
        value[-1] ^= 1
        shard.write_bytes(value)
        self.assertNotEqual(self.sharder.tensor_manifest(shard), before)


if __name__ == "__main__":
    unittest.main()
