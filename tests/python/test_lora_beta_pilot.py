"""Model-free tests for the in-memory LoRA beta pilot."""

from __future__ import annotations

import importlib.util
import json
import math
import tempfile
import unittest
from pathlib import Path
from typing import Any

try:
    import torch as torch_module  # type: ignore[import-not-found]
    from safetensors.torch import (  # type: ignore[import-not-found]
        save_file as save_file_function,
    )
except ModuleNotFoundError:  # pragma: no cover
    torch_module = None
    save_file_function = None

torch: Any = torch_module
save_file: Any = save_file_function


def load_module() -> Any:
    path = Path(__file__).parents[2] / "scripts" / "lora_beta_pilot.py"
    spec = importlib.util.spec_from_file_location("lora_beta_pilot", path)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@unittest.skipUnless(
    torch is not None, "research PyTorch/safetensors stack is unavailable"
)
class InMemoryLoRABetaPilotTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.root = Path(self.temporary.name)
        self.adapter = self.root / "adapter.safetensors"
        self.base_dir = self.root / "base"
        self.base_dir.mkdir()
        self.a_key = "layers.0.self_attn.q_proj.lora_A.weight"
        self.b_key = "layers.0.self_attn.q_proj.lora_B.weight"
        save_file(
            {
                self.a_key: torch.eye(2, dtype=torch.float32),
                self.b_key: torch.eye(2, dtype=torch.float32) / 256,
            },
            str(self.adapter),
        )
        save_file(
            {
                "talker.model.layers.0.self_attn.q_proj.weight": torch.ones(
                    (2, 2), dtype=torch.bfloat16
                )
            },
            str(self.base_dir / "model.safetensors"),
        )
        self.provenance = {
            "scale": 2.0,
            "lora_pair_count": 1,
            "pairs": {
                "layers.0.self_attn.q_proj": (self.a_key, self.b_key),
            },
        }
        self.module = load_module()
        merger = self.module._load_merger()
        for name in merger.CONVERTER_METADATA_FILES:
            (self.base_dir / name).write_text("metadata", encoding="utf-8")
        (self.root / "adapter.json").write_text(
            json.dumps(
                {
                    "base": "Qwen/Qwen3-TTS-12Hz-1.7B-Base",
                    "base_revision": "test-revision",
                    "applied_to": "talker.model",
                    "r": 2,
                    "alpha": 4,
                    "target_modules": merger.TARGET_MODULE_PATTERN,
                }
            ),
            encoding="utf-8",
        )

        class Model:
            def __init__(model_self: Any) -> None:
                model_self.parameters = {
                    "talker.model.layers.0.self_attn.q_proj.weight": torch.ones(
                        (2, 2), dtype=torch.bfloat16
                    )
                }

            def state_dict(model_self: Any) -> dict[str, Any]:
                return model_self.parameters

        self.model = Model()

    def test_rounding_and_restore(self) -> None:
        pilot = self.module.InMemoryLoRABetaPilot(
            self.model, self.adapter, self.provenance
        )
        original = self.model.parameters[next(iter(self.model.parameters))].clone()
        result = pilot.run((0.25, 0.50))
        self.assertEqual(result["betas"], [0.25, 0.5])
        self.assertTrue(result["base_state_restored_after_pilot"])
        self.assertFalse(result["checkpoint_writes"])
        self.assertTrue(
            torch.equal(
                self.model.parameters[next(iter(self.model.parameters))], original
            )
        )
        stats = result["results"]
        self.assertEqual(stats[0]["modified_tensor_count"], 0)
        self.assertEqual(stats[1]["modified_tensor_count"], 0)

    def test_restore_is_verified_after_apply_failure(self) -> None:
        pilot = self.module.InMemoryLoRABetaPilot(
            self.model, self.adapter, self.provenance
        )
        target = self.model.parameters[next(iter(self.model.parameters))]

        def fail_after_mutation(beta: float) -> dict[str, Any]:
            del beta
            with torch.no_grad():
                target.add_(1)
            raise RuntimeError("synthetic generation failure")

        pilot.apply = fail_after_mutation  # type: ignore[method-assign]
        with self.assertRaisesRegex(RuntimeError, "synthetic generation failure"):
            pilot.run((0.35,))
        self.assertTrue(pilot.verify_restored())
        self.assertTrue(torch.equal(target, torch.ones_like(target)))

    def test_resident_targets_match_frozen_base_checkpoint(self) -> None:
        pilot = self.module.InMemoryLoRABetaPilot(
            self.model, self.adapter, self.provenance
        )
        identity = self.module.validate_resident_base_identity(
            pilot, self.base_dir / "model.safetensors"
        )
        self.assertTrue(identity["verified"])
        self.assertEqual(identity["target_tensor_count"], 1)

    def test_provenance_hashes_and_metadata_are_required(self) -> None:
        merger = self.module._load_merger()
        provenance = self.module.validate_provenance(
            self.base_dir,
            self.root,
            expected_base_revision="test-revision",
            expected_base_sha256=self.module.sha256_file(
                self.base_dir / "model.safetensors"
            ),
            expected_adapter_sha256=self.module.sha256_file(self.adapter),
            expected_pair_count=1,
        )
        self.assertEqual(provenance["lora_pair_count"], 1)
        self.assertEqual(
            len(provenance["converter_metadata"]),
            len(merger.CONVERTER_METADATA_FILES),
        )

    def test_invalid_beta_and_manifest_output_are_rejected(self) -> None:
        pilot = self.module.InMemoryLoRABetaPilot(
            self.model, self.adapter, self.provenance
        )
        for beta in (-0.1, 1.1, math.nan):
            with self.subTest(beta=beta):
                with self.assertRaises(ValueError):
                    pilot.apply(beta)
        with self.assertRaisesRegex(ValueError, "JSON"):
            self.module.write_manifest(
                self.root / "model.safetensors", self.provenance, {}
            )

    def test_manifest_is_compact_and_omits_adapter_pairs(self) -> None:
        path = self.root / "manifest.json"
        self.module.write_manifest(
            path,
            self.provenance,
            {"scope": "research_only", "checkpoint_writes": False},
        )
        value = json.loads(path.read_text(encoding="utf-8"))
        self.assertNotIn("pairs", value["provenance"])
        self.assertFalse(value["checkpoint_writes"])


if __name__ == "__main__":
    unittest.main()

