"""Model-directory identity and write-protection fixtures."""

from __future__ import annotations

import hashlib
import importlib.util
import json
import shutil
import struct
import tempfile
import unittest
from pathlib import Path
from typing import Any

try:
    import torch as torch_module  # type: ignore[import-not-found]
except ModuleNotFoundError:  # pragma: no cover
    torch_module = None

torch: Any = torch_module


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

    def test_exact_base_auxiliary_identity_allows_only_index_difference(self) -> None:
        source = self.root / "source"
        shutil.copytree(self.model, source)
        (source / "model.safetensors.index.json").unlink()
        checkpoint = source / "model.safetensors"
        (source / "model-00001-of-00001.safetensors").rename(checkpoint)
        identity = self.module.validate_model_dir_identity(
            self.model,
            checkpoint_weights=checkpoint,
            checkpoint_sha256=self.module.sha256(checkpoint),
        )
        self.assertTrue(identity["auxiliary_reference"]["verified"])
        self.assertEqual(identity["auxiliary_reference"]["file_count"], 2)

    def test_exact_base_auxiliary_identity_rejects_tampered_missing_and_extra(
        self,
    ) -> None:
        source = self.root / "source"
        shutil.copytree(self.model, source)
        for relative in ("config.json", "speech_tokenizer/model.safetensors"):
            with self.subTest(relative=relative):
                target = self.model / relative
                original = target.read_bytes()
                target.write_bytes(b"tampered")
                with self.assertRaisesRegex(ValueError, "exact Base auxiliary"):
                    self.module.validate_model_dir_identity(
                        self.model, checkpoint_model_dir=source
                    )
                target.unlink()
                with self.assertRaisesRegex(ValueError, "exact Base auxiliary"):
                    self.module.validate_model_dir_identity(
                        self.model, checkpoint_model_dir=source
                    )
                target.write_bytes(original)
        (self.model / "tokenizer.json").write_text("{}", encoding="utf-8")
        with self.assertRaisesRegex(ValueError, "exact Base auxiliary"):
            self.module.validate_model_dir_identity(
                self.model, checkpoint_model_dir=source
            )

    @unittest.skipIf(torch is None, "research PyTorch is unavailable")
    def test_resident_bf16_hash_uses_raw_bytes_in_bounded_chunks(self) -> None:
        tensor = torch.tensor([1.0, 2.0], dtype=torch.bfloat16)
        identity = self.module.resident_tensor_identity(tensor, chunk_bytes=1)
        self.assertEqual(
            identity,
            {
                "dtype": "BF16",
                "shape": [2],
                "bytes": 4,
                "sha256": hashlib.sha256(
                    struct.pack("<2H", 0x3F80, 0x4000)
                ).hexdigest(),
            },
        )
        disk_identity = self.module.build_model_dir_identity(self.model)
        self.assertEqual(identity, disk_identity["tensors"]["weight"])

    @unittest.skipIf(torch is None, "research PyTorch is unavailable")
    def test_resident_hash_rejects_implicit_full_tensor_copy(self) -> None:
        tensor = torch.zeros((2, 3), dtype=torch.bfloat16).T
        with self.assertRaisesRegex(ValueError, "contiguous"):
            self.module.resident_tensor_identity(tensor)
        with self.assertRaisesRegex(ValueError, "chunk_bytes"):
            self.module.resident_tensor_identity(tensor, chunk_bytes=0)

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
