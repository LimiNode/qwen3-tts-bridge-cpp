"""CPU qualification tests for matched 16-codebook history replay."""

from __future__ import annotations

import importlib.util
import sys
import unittest
from pathlib import Path
from types import SimpleNamespace
from typing import Any

try:
    import torch as torch_module  # type: ignore[import-not-found]
except ImportError:  # pragma: no cover - the project runner may omit Torch
    torch_module = None

torch: Any = torch_module


def load_module():
    path = Path(__file__).parents[2] / "scripts" / "research_qwen_replay.py"
    spec = importlib.util.spec_from_file_location("research_qwen_replay", path)
    if spec is None or spec.loader is None:
        raise RuntimeError("could not load matched-history replay module")
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


replay = load_module()


@unittest.skipUnless(torch is not None, "matched replay CPU tests require torch")
class MatchedHistoryTests(unittest.TestCase):
    def history(self):
        return replay.MatchedHistory(
            torch.arange(48, dtype=torch.int64).reshape(3, replay.CODEBOOK_COUNT)
        )

    def test_requires_all_sixteen_codebooks_and_nonempty_frames(self):
        with self.assertRaisesRegex(ValueError, "shape \[frames, 16\]"):
            replay.MatchedHistory(torch.ones((3, 15), dtype=torch.int64))
        with self.assertRaisesRegex(ValueError, "at least one"):
            replay.MatchedHistory(torch.empty((0, 16), dtype=torch.int64))
        with self.assertRaisesRegex(TypeError, "integer"):
            replay.MatchedHistory(torch.ones((1, 16), dtype=torch.float32))

    def test_history_is_detached_and_digest_is_stable(self):
        values = torch.arange(32, dtype=torch.int64).reshape(2, 16)
        history = replay.MatchedHistory(values)
        values[0, 0] = 999
        self.assertEqual(history.frame(0)[0].item(), 0)
        self.assertEqual(history.summary()["codebooks"], 16)
        self.assertEqual(len(history.digest()), 64)

    def test_qualification_runs_pristine_off_and_on_with_all_codebooks(self):
        class Adapter:
            def __init__(self):
                self.resets: int = 0
                self.current: int = 0

            def reset(self):
                self.resets += 1
                self.current = 0

            def forward_frame(self, frame, frame_index):
                self.current += 1
                # A model-like non-empty diagnostic that consumes every book.
                self.assert_frame = frame
                return {
                    "frame_index": torch.tensor([frame_index]),
                    "all_codebooks": frame.clone(),
                    "state": torch.tensor([self.current]),
                }

        adapter = Adapter()
        history = self.history()
        result = replay.MatchedHistoryReplay(adapter).qualify(history)
        self.assertEqual(result["status"], "qualified")
        self.assertEqual(result["codebooks"], 16)
        self.assertEqual(result["frames"], 3)
        self.assertEqual(result["observer_records"], 3)
        self.assertEqual(result["trajectory_equivalence"], "exact")
        # Each replay resets before and after execution.
        self.assertGreaterEqual(adapter.resets, 6)

    def test_failure_resets_adapter_and_does_not_contaminate_next_run(self):
        class FailingAdapter:
            def __init__(self):
                self.resets = 0
                self.fail = True

            def reset(self):
                self.resets += 1

            def forward_frame(self, frame, frame_index):
                del frame
                if self.fail and frame_index == 1:
                    raise RuntimeError("fixture failure")
                return torch.ones(1)

        adapter = FailingAdapter()
        runner = replay.MatchedHistoryReplay(adapter)
        with self.assertRaisesRegex(RuntimeError, "fixture failure"):
            runner.replay(self.history())
        self.assertGreaterEqual(adapter.resets, 2)
        adapter.fail = False
        trace = runner.replay(self.history())
        self.assertTrue(trace.nonempty)

    def test_observer_on_requires_nonempty_records(self):
        class Adapter:
            def reset(self):
                pass

            def forward_frame(self, frame, frame_index):
                del frame, frame_index
                return torch.ones(1)

        runner = replay.MatchedHistoryReplay(Adapter())
        with self.assertRaisesRegex(ValueError, "requires an observer"):
            runner.replay(self.history(), mode="observer_on")

    def test_forced_history_patches_both_first_and_residual_codebooks(self):
        class Predictor:
            def generate(self, **kwargs):
                del kwargs
                return SimpleNamespace(
                    sequences=torch.zeros((1, 15), dtype=torch.int64)
                )

        class Talker:
            def __init__(self):
                self.code_predictor = Predictor()

            def _get_logits_processor(self, *args, **kwargs):
                del args, kwargs
                return []

        talker = Talker()
        history = self.history()
        original = talker.code_predictor.generate
        with replay.ForcedCodecHistory(talker, history) as forced:
            processor = talker._get_logits_processor()
            scores = torch.zeros((1, 100), dtype=torch.float32)
            first = processor[0](torch.zeros((1, 1), dtype=torch.int64), scores)
            self.assertEqual(first.argmax(dim=-1).item(), history.frame(0)[0].item())
            result = talker.code_predictor.generate(
                inputs_embeds=torch.zeros((1, 2, 3)), max_new_tokens=15
            )
            self.assertTrue(torch.equal(result.sequences[0], history.frame(0)[1:]))
            # Complete the context's call-count contract for this fixture.
            forced.first_processor.calls = history.frames
            forced.predictor_calls = history.frames
        self.assertEqual(talker.code_predictor.generate.__func__, original.__func__)

    def test_forced_history_restores_patches_on_exception(self):
        class Predictor:
            def generate(self, **kwargs):
                del kwargs
                return SimpleNamespace(
                    sequences=torch.zeros((1, 15), dtype=torch.int64)
                )

        class Talker:
            def __init__(self):
                self.code_predictor = Predictor()

            def _get_logits_processor(self, *args, **kwargs):
                del args, kwargs
                return []

        talker = Talker()
        original = talker.code_predictor.generate
        with self.assertRaisesRegex(RuntimeError, "fixture failure"):
            with replay.ForcedCodecHistory(talker, self.history()):
                raise RuntimeError("fixture failure")
        self.assertEqual(talker.code_predictor.generate.__func__, original.__func__)
        self.assertNotIn("_get_logits_processor", talker.__dict__)


if __name__ == "__main__":
    unittest.main()

