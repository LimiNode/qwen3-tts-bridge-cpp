"""Exact checkpoint loading without a second model or monolithic mmap."""

# The checkpoint fixture imports optional research-only packages that are not
# installed by the worker CI environment.
# pyright: reportMissingImports=false

from __future__ import annotations

import hashlib
import importlib.util
import tempfile
import unittest
from pathlib import Path
from typing import Any

try:
    import torch as torch_module  # type: ignore[import-not-found]
    from safetensors.torch import (
        save_file as save_function,  # type: ignore[import-not-found]
    )
except ModuleNotFoundError:
    torch_module = None
    save_function = None

torch: Any = torch_module
save_file: Any = save_function


@unittest.skipUnless(torch is not None, "optional research stack unavailable")
class ExactCheckpointTests(unittest.TestCase):
    def test_exact_bf16_and_identity_failure(self) -> None:
        module_path = Path(__file__).parents[2] / "scripts/research_qwen_checkpoint.py"
        spec = importlib.util.spec_from_file_location(
            "research_qwen_checkpoint", module_path
        )
        assert spec is not None and spec.loader is not None
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        with tempfile.TemporaryDirectory() as temporary:
            path = Path(temporary) / "model.safetensors"
            model = torch.nn.Linear(3, 2, dtype=torch.bfloat16)
            expected = {
                key: value.detach().clone() + 1
                for key, value in model.state_dict().items()
            }
            save_file(expected, str(path))
            digest = hashlib.sha256(path.read_bytes()).hexdigest()
            receipt = module.load_exact_bf16(model, path, digest)
            self.assertEqual(receipt["tensor_count"], 2)
            for key, value in model.state_dict().items():
                self.assertTrue(torch.equal(value, expected[key]))
            with self.assertRaises(ValueError):
                module.load_exact_bf16(model, path, "0" * 64)


if __name__ == "__main__":
    unittest.main()
