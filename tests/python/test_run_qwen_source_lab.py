"""Model-free checks for source-lab receipt comparisons."""

from __future__ import annotations

import importlib.util
import json
import tempfile
import unittest
from pathlib import Path


def load_runner():
    scripts = Path(__file__).parents[2] / "scripts"
    import sys

    sys.path.insert(0, str(scripts))
    path = scripts / "run-qwen-source-lab.py"
    spec = importlib.util.spec_from_file_location("run_qwen_source_lab", path)
    if spec is None or spec.loader is None:
        raise RuntimeError("could not load source-lab runner")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


runner = load_runner()


class LoaderReceiptComparisonTests(unittest.TestCase):
    def test_exact_identity_and_artifacts_pass(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            current_trace = root / "current-trace.json"
            reference_trace = root / "reference-trace.json"
            current_trace.write_text(
                json.dumps({"selected_token_ids": [1, 2, 3]}), encoding="utf-8"
            )
            reference_trace.write_text(
                json.dumps({"selected_token_ids": [1, 2, 3]}), encoding="utf-8"
            )
            current = {
                "model_identity": {"tensor_sha256": "same"},
                "results": [
                    {
                        "name": "ru-no",
                        "variant": "on",
                        "trace": {"path": str(current_trace)},
                        "pcm": {"sha256": "pcm"},
                        "codes": {"sha256": "codes"},
                    }
                ],
            }
            reference = {
                "model_identity": {"tensor_sha256": "same"},
                "results": [
                    {
                        "name": "ru-no",
                        "variant": "on",
                        "trace": {"path": str(reference_trace)},
                        "pcm": {"sha256": "pcm"},
                        "codes": {"sha256": "codes"},
                    }
                ],
            }
            reference_path = root / "reference.json"
            reference_path.write_text(json.dumps(reference), encoding="utf-8")
            result = runner.compare_loader_receipts(current, reference_path)
            self.assertTrue(result["all_exact"])

    def test_selected_ids_mismatch_fails_closed(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            first = root / "first.json"
            second = root / "second.json"
            first.write_text(json.dumps({"selected_token_ids": [1]}), encoding="utf-8")
            second.write_text(json.dumps({"selected_token_ids": [2]}), encoding="utf-8")
            reference = {
                "model_identity": {"tensor_sha256": "same"},
                "results": [
                    {
                        "name": "ru-no",
                        "variant": "on",
                        "trace": {"path": str(first)},
                        "pcm": {"sha256": "pcm"},
                        "codes": {"sha256": "codes"},
                    }
                ],
            }
            current = {
                "model_identity": {"tensor_sha256": "same"},
                "results": [
                    {
                        "name": "ru-no",
                        "variant": "on",
                        "trace": {"path": str(second)},
                        "pcm": {"sha256": "pcm"},
                        "codes": {"sha256": "codes"},
                    }
                ],
            }
            path = root / "reference.json"
            path.write_text(json.dumps(reference), encoding="utf-8")
            result = runner.compare_loader_receipts(current, path)
            self.assertFalse(result["all_exact"])


if __name__ == "__main__":
    unittest.main()
