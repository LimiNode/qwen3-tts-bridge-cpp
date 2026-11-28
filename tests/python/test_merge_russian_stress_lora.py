"""Model-free checks for the research-only LoRA merge helper.

The merger intentionally lives outside the worker package and depends on the
optional research stack (PyTorch and safetensors).  The tests are skipped in
the regular worker-only environment and run when that stack is installed.
"""

from __future__ import annotations

import importlib.util
import json
import math
import tempfile
import unittest
from pathlib import Path
from typing import Any
from unittest.mock import patch

try:
    import torch as torch_module  # type: ignore[import-not-found]
    from safetensors.torch import (  # type: ignore[import-not-found]
        load_file as load_file_function,
    )
    from safetensors.torch import (  # type: ignore[import-not-found]
        save_file as save_file_function,
    )
except ModuleNotFoundError:  # pragma: no cover - exercised by worker-only CI
    torch_module = None
    load_file_function = None
    save_file_function = None

# The research stack is optional in the normal worker environment.  Keep the
# imported handles dynamic so Pyright does not turn every synthetic fixture
# into an Optional-member diagnostic when the modules are unavailable.
torch: Any = torch_module
load_file: Any = load_file_function
save_file: Any = save_file_function


def _load_merger() -> Any:
    root = Path(__file__).parents[2]
    module_path = root / "scripts" / "merge-russian-stress-lora.py"
    spec = importlib.util.spec_from_file_location(
        "merge_russian_stress_lora", module_path
    )
    if spec is None or spec.loader is None:
        raise RuntimeError(f"cannot load merger module: {module_path}")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@unittest.skipUnless(
    torch is not None, "research PyTorch/safetensors stack is unavailable"
)
class MergeRussianStressLoraTests(unittest.TestCase):
    def setUp(self) -> None:
        self._temporary_directory = tempfile.TemporaryDirectory()
        self.root = Path(self._temporary_directory.name)
        self.merger = _load_merger()
        self.base_dir = self.root / "base"
        self.adapter_dir = self.root / "adapter"
        self.base_dir.mkdir()
        self.adapter_dir.mkdir()
        self.target_key = "talker.model.layers.0.self_attn.q_proj.weight"
        self.adapter_a_key = "layers.0.self_attn.q_proj.lora_A.weight"
        self.adapter_b_key = "layers.0.self_attn.q_proj.lora_B.weight"
        self.base_tensors = {
            self.target_key: torch.tensor(
                [[1.0, 2.0], [3.0, 4.0]], dtype=torch.float32
            ),
            "talker.code_predictor.control.weight": torch.tensor(
                [[7.0, 8.0]], dtype=torch.float32
            ),
            "speaker_encoder.control.weight": torch.tensor(
                [[9.0, 10.0]], dtype=torch.float32
            ),
        }
        self.adapter_tensors = {
            self.adapter_a_key: torch.tensor(
                [[0.5, 1.0], [-1.0, 0.25]], dtype=torch.float32
            ),
            self.adapter_b_key: torch.tensor(
                [[0.2, -0.3], [0.4, 0.1]], dtype=torch.float32
            ),
        }
        save_file(self.base_tensors, str(self.base_dir / "model.safetensors"))
        save_file(self.adapter_tensors, str(self.adapter_dir / "adapter.safetensors"))
        (self.base_dir / "config.json").write_text("{}", encoding="utf-8")
        for name in self.merger.CONVERTER_METADATA_FILES[1:]:
            (self.base_dir / name).write_text("metadata", encoding="utf-8")
        (self.adapter_dir / "adapter.json").write_text(
            json.dumps(
                {
                    "base": "Qwen/Qwen3-TTS-12Hz-1.7B-Base",
                    "base_revision": "test-revision",
                    "applied_to": "talker.model",
                    "r": 2,
                    "alpha": 4,
                    "target_modules": self.merger.TARGET_MODULE_PATTERN,
                }
            ),
            encoding="utf-8",
        )

    def tearDown(self) -> None:
        self._temporary_directory.cleanup()

    def _merge(
        self, strength: float, name: str = "candidate"
    ) -> tuple[dict[str, Any], Path]:
        output_dir = self.root / name
        receipt_path = self.root / f"{name}.json"
        receipt = self.merger.merge_checkpoint(
            self.base_dir,
            self.adapter_dir,
            output_dir,
            "test-revision",
            receipt_path,
            expected_base_sha256=self.merger.sha256_file(
                self.base_dir / "model.safetensors"
            ),
            expected_adapter_sha256=self.merger.sha256_file(
                self.adapter_dir / "adapter.safetensors"
            ),
            expected_pair_count=1,
            adapter_strength=strength,
        )
        return receipt, output_dir

    def test_strength_endpoints_and_intermediate_values(self) -> None:
        raw_delta = torch.matmul(
            self.adapter_tensors[self.adapter_b_key],
            self.adapter_tensors[self.adapter_a_key],
        ) * 2.0
        for strength in (0.0, 0.25, 0.5, 0.75, 1.0):
            receipt, output_dir = self._merge(strength, f"candidate-{strength}")
            output = load_file(str(output_dir / "model.safetensors"))
            expected_target = (
                self.base_tensors[self.target_key] + raw_delta * strength
            )
            torch.testing.assert_close(output[self.target_key], expected_target)
            self.assertTrue(
                torch.equal(
                    output["talker.code_predictor.control.weight"],
                    self.base_tensors["talker.code_predictor.control.weight"],
                )
            )
            self.assertTrue(
                torch.equal(
                    output["speaker_encoder.control.weight"],
                    self.base_tensors["speaker_encoder.control.weight"],
                )
            )
            self.assertEqual(receipt["target_tensor_count"], 1)
            self.assertEqual(
                receipt["modified_tensor_count"], 0 if strength == 0 else 1
            )
            self.assertEqual(receipt["adapter_strength"], strength)
            self.assertEqual(receipt["effective_scale"], 2.0 * strength)

    def test_invalid_strength_and_nonfinite_adapter_are_rejected(self) -> None:
        for strength in (-0.1, 1.1, math.nan, math.inf, -math.inf):
            with self.subTest(strength=strength):
                with self.assertRaisesRegex(ValueError, "adapter_strength"):
                    self._merge(strength, f"invalid-{str(strength).replace('-', 'm')}")

        invalid_sources = {
            "adapter-a": (self.adapter_a_key, math.nan),
            "adapter-b": (self.adapter_b_key, math.inf),
        }
        for label, (key, value) in invalid_sources.items():
            with self.subTest(source=label):
                invalid_adapter = dict(self.adapter_tensors)
                invalid_adapter[key] = torch.tensor(
                    [[value, 1.0], [0.0, 1.0]], dtype=torch.float32
                )
                save_file(
                    invalid_adapter,
                    str(self.adapter_dir / "adapter.safetensors"),
                )
                with self.assertRaisesRegex(ValueError, "non-finite"):
                    self._merge(1.0, f"nonfinite-{label}")

        invalid_base = dict(self.base_tensors)
        invalid_base[self.target_key] = torch.tensor(
            [[1.0, 2.0], [3.0, math.nan]], dtype=torch.float32
        )
        save_file(invalid_base, str(self.base_dir / "model.safetensors"))
        with self.assertRaisesRegex(ValueError, "non-finite"):
            self._merge(1.0, "nonfinite-base")

    def test_zero_source_delta_is_rejected_but_zero_strength_is_valid(self) -> None:
        zero_adapter = {
            self.adapter_a_key: torch.zeros((2, 2), dtype=torch.float32),
            self.adapter_b_key: torch.zeros((2, 2), dtype=torch.float32),
        }
        save_file(zero_adapter, str(self.adapter_dir / "adapter.safetensors"))
        with self.assertRaisesRegex(ValueError, "all-zero delta"):
            self._merge(0.0, "zero-source")

    def test_shape_and_provenance_mismatches_are_rejected(self) -> None:
        invalid_adapter = dict(self.adapter_tensors)
        invalid_adapter[self.adapter_b_key] = torch.ones((3, 2), dtype=torch.float32)
        save_file(invalid_adapter, str(self.adapter_dir / "adapter.safetensors"))
        with self.assertRaisesRegex(ValueError, "shape mismatch"):
            self._merge(1.0, "bad-shape")

        save_file(self.adapter_tensors, str(self.adapter_dir / "adapter.safetensors"))
        (self.adapter_dir / "adapter.json").write_text(
            json.dumps(
                {
                    "base": "Qwen/Qwen3-TTS-12Hz-1.7B-Base",
                    "base_revision": "wrong-revision",
                    "applied_to": "talker.model",
                    "r": 2,
                    "alpha": 4,
                    "target_modules": self.merger.TARGET_MODULE_PATTERN,
                }
            ),
            encoding="utf-8",
        )
        with self.assertRaisesRegex(ValueError, "revision mismatch"):
            self._merge(1.0, "bad-provenance")

    def test_nonfinite_alpha_is_rejected(self) -> None:
        for alpha in (math.nan, math.inf, -math.inf):
            with self.subTest(alpha=alpha):
                (self.adapter_dir / "adapter.json").write_text(
                    json.dumps(
                        {
                            "base": "Qwen/Qwen3-TTS-12Hz-1.7B-Base",
                            "base_revision": "test-revision",
                            "applied_to": "talker.model",
                            "r": 2,
                            "alpha": alpha,
                            "target_modules": self.merger.TARGET_MODULE_PATTERN,
                        }
                    ),
                    encoding="utf-8",
                )
                with self.assertRaisesRegex(ValueError, "invalid LoRA alpha"):
                    self._merge(
                        1.0,
                        f"invalid-alpha-{str(alpha).replace('-', 'm')}",
                    )

    def test_existing_output_and_receipt_are_not_overwritten(self) -> None:
        self._merge(0.0, "protected")
        with self.assertRaises(FileExistsError):
            self._merge(1.0, "protected")
        empty_output = self.root / "empty-output"
        empty_output.mkdir()
        with self.assertRaises(FileExistsError):
            self._merge(1.0, "empty-output")
        nested_output = self.base_dir / "nested-output"
        with self.assertRaises(ValueError):
            self.merger.merge_checkpoint(
                self.base_dir,
                self.adapter_dir,
                nested_output,
                "test-revision",
                self.root / "nested.json",
                expected_base_sha256=self.merger.sha256_file(
                    self.base_dir / "model.safetensors"
                ),
                expected_adapter_sha256=self.merger.sha256_file(
                    self.adapter_dir / "adapter.safetensors"
                ),
                expected_pair_count=1,
            )

    def test_partial_output_is_removed_when_writing_fails(self) -> None:
        output_dir = self.root / "partial"
        receipt_path = self.root / "partial.json"
        with patch.object(
            self.merger, "save_file", side_effect=RuntimeError("disk full")
        ):
            with self.assertRaisesRegex(RuntimeError, "disk full"):
                self._merge(1.0, "partial")
        self.assertFalse(output_dir.exists())
        self.assertFalse(receipt_path.exists())


if __name__ == "__main__":
    unittest.main()
