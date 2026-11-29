"""Model-directory identity and write-protection fixtures."""

from __future__ import annotations

import importlib.util
import json
import struct
import tempfile
import unittest
from pathlib import Path
from typing import Any


def load_module() -> Any:
    path = Path(__file__).parents[2] / "scripts" / "source_lab_identity.py"
    spec = importlib.util.spec_from_file_location("source_lab_identity", path)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class SourceLabIdentityTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.root = Path(self.temporary.name)
        self.model = self.root / "model"
        self.model.mkdir()
        header = {
            "__metadata__": {"format": "pt"},
            "weight": {"dtype": "BF16", "shape": [2], "data_offsets": [0, 4]},
        }
        encoded = json.dumps(header, separators=(",", ":")).encode()
        encoded += b" " * (-len(encoded) % 8)
        payload = struct.pack("<2H", 0x3F80, 0x4000)
        shard = self.model / "model-00001-of-00001.safetensors"
        shard.write_bytes(struct.pack("<Q", len(encoded)) + encoded + payload)
        (self.model / "model.safetensors.index.json").write_text(
            json.dumps({"weight_map": {"weight": shard.name}}), encoding="utf-8"
        )
        (self.model / "config.json").write_text(
            '{"model_type":"fixture"}', encoding="utf-8"
        )
        codec = self.model / "speech_tokenizer"
        codec.mkdir()
        (codec / "model.safetensors").write_bytes(b"codec")
        self.module = load_module()

    def test_identity_binds_indexed_tensor_and_auxiliary(self) -> None:
        identity = self.module.build_model_dir_identity(self.model)
        self.assertEqual(identity["tensor_count"], 1)
        self.assertIn("config.json", identity["auxiliary"])
        self.assertIn("speech_tokenizer/model.safetensors", identity["auxiliary"])
        manifest = self.root / "identity.json"
        manifest.write_text(json.dumps(identity), encoding="utf-8")
        validated = self.module.validate_model_dir_identity(self.model, manifest)
        self.assertEqual(validated["tensors"], identity["tensors"])

    def test_identity_rejects_changed_auxiliary(self) -> None:
        identity = self.module.build_model_dir_identity(self.model)
        manifest = self.root / "identity.json"
        manifest.write_text(json.dumps(identity), encoding="utf-8")
        (self.model / "config.json").write_text(
            '{"model_type":"changed"}', encoding="utf-8"
        )
        with self.assertRaisesRegex(ValueError, "auxiliary"):
            self.module.validate_model_dir_identity(self.model, manifest)

    def test_identity_rejects_indexed_tensor_change(self) -> None:
        identity = self.module.build_model_dir_identity(self.model)
        manifest = self.root / "identity.json"
        manifest.write_text(json.dumps(identity), encoding="utf-8")
        shard = self.model / "model-00001-of-00001.safetensors"
        value = bytearray(shard.read_bytes())
        value[-1] ^= 1
        shard.write_bytes(value)
        with self.assertRaisesRegex(ValueError, "tensors"):
            self.module.validate_model_dir_identity(self.model, manifest)

    def test_symlink_is_rejected(self) -> None:
        link = self.model / "tokenizer.json"
        try:
            link.symlink_to(self.model / "config.json")
        except (OSError, NotImplementedError):
            self.skipTest("symlink creation unavailable")
        with self.assertRaisesRegex(ValueError, "symlink"):
            self.module.build_model_dir_identity(self.model)


if __name__ == "__main__":
    unittest.main()

