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
        self,
        strength: float,
        name: str = "candidate",
        *,
        expected_pair_count: int = 1,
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
            expected_pair_count=expected_pair_count,
            adapter_strength=strength,
        )
        return receipt, output_dir

    def test_strength_endpoints_and_intermediate_values(self) -> None:
        for dtype in (torch.float32, torch.bfloat16):
            base = {key: value.to(dtype) for key, value in self.base_tensors.items()}
            adapter = {
                key: value.to(dtype) for key, value in self.adapter_tensors.items()
            }
            save_file(base, str(self.base_dir / "model.safetensors"))
            save_file(adapter, str(self.adapter_dir / "adapter.safetensors"))
            raw_delta = (
                torch.matmul(
                    adapter[self.adapter_b_key].float(),
                    adapter[self.adapter_a_key].float(),
                )
                * 2.0
            )
            for strength in (0.0, 0.25, 0.48, 0.5, 0.75, 1.0):
                with self.subTest(dtype=dtype, strength=strength):
                    receipt, output_dir = self._merge(
                        strength, f"candidate-{dtype}-{strength}"
                    )
                    output = load_file(str(output_dir / "model.safetensors"))
                    expected_target = (
                        base[self.target_key].float() + raw_delta * strength
                    ).to(dtype)
                    self.assertEqual(set(output), set(base))
                    for key, tensor in base.items():
                        self.assertEqual(output[key].dtype, dtype)
                        expected = expected_target if key == self.target_key else tensor
                        self.assertTrue(torch.equal(output[key], expected), key)
                    self.assertEqual(receipt["target_tensor_count"], 1)
                    modified = 0 if strength == 0 else 1
                    self.assertEqual(receipt["modified_tensor_count"], modified)
                    self.assertEqual(
                        receipt["unchanged_after_cast_tensor_count"], 1 - modified
                    )
                    self.assertEqual(
                        receipt["target_stats"][0]["changed_after_cast"], bool(modified)
                    )
                    self.assertEqual(
                        receipt["target_stats"][0]["base_dtype"], str(dtype)
                    )
                    self.assertEqual(receipt["adapter_strength"], strength)
                    self.assertEqual(receipt["effective_scale"], 2.0 * strength)

    def test_candidate_preflight_rejects_serialized_drift(self) -> None:
        audit_path = (
            Path(__file__).parents[2] / "scripts" / "preflight-ru-stress-b048.py"
        )
        spec = importlib.util.spec_from_file_location("preflight", audit_path)
        assert spec is not None and spec.loader is not None
        audit = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(audit)
        base = {k: v.bfloat16() for k, v in self.base_tensors.items()}
        save_file(base, str(self.base_dir / "model.safetensors"))
        _, output = self._merge(0.48)
        sha = self.merger.sha256_file
        lab = self.root / "shards"
        for folder in (self.base_dir, lab):
            (folder / "speech_tokenizer").mkdir(parents=True)
            for name in (
                "config.json",
                "configuration.json",
                "model.safetensors",
                "preprocessor_config.json",
            ):
                (folder / "speech_tokenizer" / name).write_bytes(b"fixture")
            for file in self.merger.CONVERTER_METADATA_FILES:
                if folder != self.base_dir:
                    (folder / file).write_bytes((self.base_dir / file).read_bytes())
        index = lab / "model.safetensors.index.json"
        filename = "model-00001-of-00001.safetensors"
        index.write_text(
            json.dumps({"weight_map": dict.fromkeys(base, filename)}), encoding="utf-8"
        )
        save_file(base, str(lab / filename))
        aux = {
            p.relative_to(lab).as_posix(): {"bytes": p.stat().st_size, "sha256": sha(p)}
            for p in lab.rglob("*")
            if p.is_file() and p.name != filename
        }
        tensors = {
            key: {
                "dtype": "BF16",
                "shape": list(v.shape),
                "bytes": v.nbytes,
                "sha256": audit.tensor_sha(v),
            }
            for key, v in base.items()
        }
        checkpoint = output / "model.safetensors"
        candidate = load_file(str(checkpoint))
        controls = {
            "EXPECTED_BASE_SHA256": sha(self.base_dir / "model.safetensors"),
            "EXPECTED_ADAPTER_SHA256": sha(self.adapter_dir / "adapter.safetensors"),
            "EXPECTED_BASE_REVISION": "test-revision",
            "EXPECTED_LORA_PAIRS": 1,
        }
        pins = {
            "INDEX": sha(index),
            "BASE_TENSORS": audit.digest(tensors),
            "AUXILIARY": audit.digest(aux),
            "B048_TARGETS": audit.digest(
                {self.target_key: audit.tensor_sha(candidate[self.target_key])}
            ),
            "ADAPTER_JSON": sha(self.adapter_dir / "adapter.json"),
        }
        with (
            patch.dict(vars(self.merger), controls),
            patch.object(audit.runpy, "run_path", return_value=vars(self.merger)),
            patch.dict(vars(audit), pins),
        ):
            paths = self.base_dir, lab, self.adapter_dir
            self.assertIsNone(audit.verify_sources(*paths)["merged_sha256"])
            verified = audit.verify_sources(*paths, output)
            self.assertEqual(verified["merged_sha256"], sha(checkpoint))
            self.assertEqual(verified["non_targets"], 2)
            for name in candidate:
                changed = dict(candidate)
                changed[name] = candidate[name] + 1
                save_file(changed, str(checkpoint))
                with self.assertRaisesRegex(ValueError, "serialized tensor"):
                    audit.verify_sources(*paths, output)
            save_file(
                {**base, self.target_key: candidate[self.target_key]},
                str(lab / filename),
            )
            with self.assertRaisesRegex(ValueError, "Base bytes"):
                audit.verify_sources(*paths)
            (lab / "speech_tokenizer" / "config.json").write_bytes(b"other codec")
            with self.assertRaisesRegex(ValueError, "auxiliary file"):
                audit.verify_sources(*paths)

    def test_bf16_changed_after_cast_counts_rounded_output_not_raw_delta(self) -> None:
        second_target = "talker.model.layers.0.mlp.down_proj.weight"
        second_a = "layers.0.mlp.down_proj.lora_A.weight"
        second_b = "layers.0.mlp.down_proj.lora_B.weight"
        base = {
            key: value.to(torch.bfloat16) for key, value in self.base_tensors.items()
        }
        base[self.target_key] = torch.ones((2, 2), dtype=torch.bfloat16)
        base[second_target] = torch.ones((2, 2), dtype=torch.bfloat16)
        adapter = {
            self.adapter_a_key: torch.eye(2, dtype=torch.bfloat16),
            self.adapter_b_key: torch.eye(2, dtype=torch.bfloat16) / 256,
            second_a: torch.eye(2, dtype=torch.bfloat16),
            second_b: torch.eye(2, dtype=torch.bfloat16) / 1024,
        }
        save_file(base, str(self.base_dir / "model.safetensors"))
        save_file(adapter, str(self.adapter_dir / "adapter.safetensors"))

        # BF16 spacing above 1 is 1/128. The first delta crosses half an ULP
        # only above beta=.5; the second stays below it even at beta=1.
        for strength in (0.0, 0.25, 0.5, 0.75, 1.0):
            with self.subTest(strength=strength):
                receipt, output_dir = self._merge(
                    strength, f"rounded-{strength}", expected_pair_count=2
                )
                output = load_file(str(output_dir / "model.safetensors"))
                changed = strength > 0.5
                expected = base[self.target_key].clone()
                if changed:
                    expected[0, 0] = 1.0078125
                    expected[1, 1] = 1.0078125
                self.assertTrue(torch.equal(output[self.target_key], expected))
                self.assertTrue(torch.equal(output[second_target], base[second_target]))
                for key in base:
                    self.assertEqual(output[key].dtype, torch.bfloat16)
                    if key != self.target_key:
                        self.assertTrue(torch.equal(output[key], base[key]), key)
                stats = {item["tensor"]: item for item in receipt["target_stats"]}
                self.assertEqual(stats[self.target_key]["changed_after_cast"], changed)
                self.assertFalse(stats[second_target]["changed_after_cast"])
                for item in stats.values():
                    self.assertGreater(item["raw_max_abs_delta"], 0)
                    self.assertEqual(item["max_abs_delta"] > 0, strength > 0)
                self.assertEqual(receipt["target_tensor_count"], 2)
                self.assertEqual(receipt["modified_tensor_count"], int(changed))
                self.assertEqual(
                    receipt["unchanged_after_cast_tensor_count"], 2 - int(changed)
                )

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
