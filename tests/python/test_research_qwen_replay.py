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
        with self.assertRaisesRegex(ValueError, r"shape \[frames, 16\]"):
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

    def talker(self, *, corrupt_codebook=None, fail_at_decision=None):
        """Exercise prefill -> select -> materialise -> next decision on CPU."""

        class Predictor:
            def generate(self, **kwargs):
                del kwargs
                return SimpleNamespace(
                    sequences=torch.zeros((1, 15), dtype=torch.int64)
                )

        class MaskAndScale:
            def __call__(self, input_ids, scores):
                del input_ids
                result = scores.mul_(2)
                # These include every forced frame token and the terminal EOS.
                # Forcing before this processor would fail to select them.
                result[:, [0, 16, 32, 99]] = float("-inf")
                return result

        class Talker(torch.nn.Module):
            def __init__(self):
                super().__init__()
                self.code_predictor = Predictor()
                self.config = SimpleNamespace(codec_eos_token_id=99)
                self.native_processors = [MaskAndScale()]
                self.seen_frames = []

            def _get_logits_processor(self, *args, **kwargs):
                del args, kwargs
                return self.native_processors

            def forward(self, input_ids=None):
                frame = None
                if input_ids is not None:
                    result = self.code_predictor.generate(
                        inputs_embeds=torch.zeros((1, 2, 3)), max_new_tokens=15
                    )
                    frame = torch.cat((input_ids, result.sequences), dim=-1)
                    if corrupt_codebook is not None:
                        frame[:, corrupt_codebook] += 1
                    self.seen_frames.append(frame.clone())
                # A diagnostic that changes only after all sixteen books have
                # actually been materialised, including the final input frame.
                state = 0 if frame is None else frame.sum().item()
                logits = torch.arange(100, dtype=torch.float32) + state
                return SimpleNamespace(
                    logits=logits.reshape(1, 1, -1), hidden_states=((), frame)
                )

            def generate(self, *, max_new_tokens):
                processors = self._get_logits_processor()
                ids = torch.zeros((1, 1), dtype=torch.int64)
                hidden_states = []
                scores = []
                for step in range(max_new_tokens):
                    if step == fail_at_decision:
                        raise RuntimeError("fixture failure")
                    output = self(None if step == 0 else ids[:, -1:])
                    hidden_states.append(output.hidden_states)
                    effective = output.logits[:, -1, :].clone()
                    for processor in processors:
                        effective = processor(ids, effective)
                    scores.append(effective.clone())
                    selected = effective.argmax(dim=-1).unsqueeze(1)
                    ids = torch.cat((ids, selected), dim=1)
                    if selected.item() == self.config.codec_eos_token_id:
                        break
                return SimpleNamespace(
                    sequences=ids,
                    hidden_states=tuple(hidden_states),
                    scores=tuple(scores),
                )

        return Talker()

    def test_forced_history_runs_n_plus_one_decisions_and_all_codebooks(self):
        talker = self.talker()
        history = self.history()
        original = talker.code_predictor.generate
        with replay.ForcedCodecHistory(talker, history) as forced:
            result = talker.generate(max_new_tokens=history.frames + 1)
        self.assertEqual(result.sequences.tolist(), [[0, 0, 16, 32, 99]])
        self.assertEqual(len(forced.raw), history.frames + 1)
        self.assertEqual(forced.forward_calls, history.frames + 1)
        self.assertEqual(forced.predictor_calls, history.frames)
        self.assertTrue(torch.equal(forced.actual_codes, history.values))
        self.assertEqual(forced.summary()["status"], "matched_prefix_verified")
        self.assertEqual(
            forced.summary()["decisions"][0]["phase"], "prefill_first_selection"
        )
        self.assertEqual(forced.summary()["decisions"][-1]["phase"], "end_of_prefix")
        # Final model scores are after frame N-1, not before it.
        expected = torch.arange(100, dtype=torch.float32) + history.frame(2).sum()
        self.assertTrue(torch.equal(forced.raw[-1], expected))
        self.assertEqual(talker.code_predictor.generate.__func__, original.__func__)
        self.assertNotIn("generate", talker.code_predictor.__dict__)
        self.assertNotIn("_get_logits_processor", talker.__dict__)
        self.assertEqual(len(talker._forward_hooks), 0)

    def test_normal_effective_scores_are_separate_from_forcing(self):
        talker = self.talker()
        history = self.history()
        with replay.ForcedCodecHistory(talker, history) as forced:
            result = talker.generate(max_new_tokens=history.frames + 1)
        for index, token in enumerate(forced.forced_token_ids):
            self.assertTrue(torch.isfinite(forced.raw[index][token]))
            self.assertTrue(torch.isneginf(forced.effective[index][token]))
            self.assertEqual(result.scores[index][0, token].item(), 0)
            self.assertEqual(torch.isfinite(result.scores[index]).sum().item(), 1)
            self.assertEqual(forced.effective[index][1], forced.raw[index][1] * 2)
        self.assertEqual(len(talker.native_processors), 1)

    def test_forced_history_restores_patches_on_mid_sequence_exception(self):
        talker = self.talker(fail_at_decision=2)
        original = talker.code_predictor.generate
        with self.assertRaisesRegex(RuntimeError, "fixture failure"):
            with replay.ForcedCodecHistory(talker, self.history()):
                talker.generate(max_new_tokens=4)
        self.assertEqual(talker.code_predictor.generate.__func__, original.__func__)
        self.assertNotIn("_get_logits_processor", talker.__dict__)
        self.assertNotIn("generate", talker.code_predictor.__dict__)
        self.assertEqual(len(talker._forward_hooks), 0)

    def test_equal_n_decisions_is_not_a_complete_replay(self):
        talker = self.talker()
        with self.assertRaisesRegex(RuntimeError, r"N\+1 Talker decisions"):
            with replay.ForcedCodecHistory(talker, self.history()) as forced:
                talker.generate(max_new_tokens=3)
        self.assertEqual(forced.predictor_calls, 2)
        self.assertEqual(forced.actual_codes.shape[0], 2)
        self.assertEqual(forced.summary()["status"], "incomplete")
        self.assertNotIn("_get_logits_processor", talker.__dict__)
        self.assertEqual(len(talker._forward_hooks), 0)

    def test_every_actual_book_is_checked_not_only_returned_predictor_ids(self):
        for codebook in range(replay.CODEBOOK_COUNT):
            with self.subTest(codebook=codebook):
                talker = self.talker(corrupt_codebook=codebook)
                with self.assertRaisesRegex(RuntimeError, "actual codec frame 0"):
                    with replay.ForcedCodecHistory(talker, self.history()):
                        talker.generate(max_new_tokens=4)
                self.assertEqual(len(talker._forward_hooks), 0)

    def test_predictor_cannot_run_before_prefill_first_selection(self):
        talker = self.talker()
        with self.assertRaisesRegex(
            RuntimeError, "before the preceding Talker selection"
        ):
            with replay.ForcedCodecHistory(talker, self.history()):
                talker.code_predictor.generate(
                    inputs_embeds=torch.zeros((1, 2, 3)), max_new_tokens=15
                )

    def test_wrapper_defaults_to_n_plus_one_decisions(self):
        talker = self.talker()
        history = replay.MatchedHistory(self.history().values[:1])
        result = replay.generate_with_forced_history(talker, history)
        self.assertEqual(result.sequences.tolist(), [[0, 0, 99]])
        self.assertEqual(len(talker.seen_frames), 1)

    def test_history_rejects_eos_as_a_complete_frame(self):
        history = self.history().values.clone()
        history[0, 0] = 99
        with self.assertRaisesRegex(ValueError, "cannot contain Talker EOS"):
            replay.ForcedCodecHistory(self.talker(), replay.MatchedHistory(history))

    def test_existing_instance_seams_are_restored_exactly(self):
        talker = self.talker()
        original_get = talker._get_logits_processor
        original_predictor = talker.code_predictor.generate
        talker._get_logits_processor = original_get
        talker.code_predictor.generate = original_predictor
        with replay.ForcedCodecHistory(talker, self.history()):
            talker.generate(max_new_tokens=4)
        self.assertIs(talker._get_logits_processor, original_get)
        self.assertIs(talker.code_predictor.generate, original_predictor)
        self.assertEqual(len(talker.native_processors), 1)

    def test_second_generation_uses_fresh_replay_state_after_restore(self):
        talker = self.talker()
        history = self.history()
        with replay.ForcedCodecHistory(talker, history) as first:
            first_result = talker.generate(max_new_tokens=4)
        with replay.ForcedCodecHistory(talker, history) as second:
            second_result = talker.generate(max_new_tokens=4)
        self.assertTrue(torch.equal(first_result.sequences, second_result.sequences))
        self.assertTrue(torch.equal(first.actual_codes, second.actual_codes))
        for first_scores, second_scores in zip(first.raw, second.raw, strict=True):
            self.assertTrue(torch.equal(first_scores, second_scores))
        with self.assertRaisesRegex(RuntimeError, "single-use"):
            with first:
                self.fail("reusing a consumed context must fail")

    def test_pinned_qwen_cpu_own_history_reproduces_all_next_logits(self):
        if importlib.util.find_spec("qwen_tts") is None:
            self.skipTest("optional pinned Qwen source is not installed")
        transformers = importlib.import_module("transformers")

        if transformers.__version__ != "4.57.3":
            self.skipTest("real sampler seam is pinned to Transformers 4.57.3")
        configuration = importlib.import_module(
            "qwen_tts.core.models.configuration_qwen3_tts"
        )
        modeling = importlib.import_module(
            "qwen_tts.core.models.modeling_qwen3_tts"
        )

        # This is the real source execution path with tiny random CPU weights,
        # not qualification of any trained model, checkpoint, voice, or CUDA.
        predictor_config = dict(
            vocab_size=32,
            hidden_size=16,
            intermediate_size=32,
            num_hidden_layers=1,
            num_attention_heads=2,
            num_key_value_heads=1,
            head_dim=8,
            num_code_groups=16,
        )
        config = configuration.Qwen3TTSTalkerConfig(
            code_predictor_config=predictor_config,
            vocab_size=64,
            text_vocab_size=32,
            hidden_size=16,
            text_hidden_size=16,
            intermediate_size=32,
            num_hidden_layers=1,
            num_attention_heads=2,
            num_key_value_heads=1,
            num_code_groups=16,
            codec_eos_token_id=63,
            codec_pad_id=62,
            codec_bos_id=61,
            pad_token_id=62,
            rope_scaling={
                "rope_type": "default",
                "mrope_section": [1, 1, 2],
                "interleaved": False,
            },
        )
        config._attn_implementation = "eager"
        with torch.random.fork_rng(devices=[]), torch.no_grad():
            torch.manual_seed(64)
            talker = modeling.Qwen3TTSTalkerForConditionalGeneration(config).eval()
            kwargs = dict(
                inputs_embeds=torch.randn(1, 3, 16),
                attention_mask=torch.ones(1, 3, dtype=torch.int64),
                trailing_text_hidden=torch.zeros(1, 1, 16),
                tts_pad_embed=torch.zeros(1, 1, 16),
                max_new_tokens=3,
                min_new_tokens=3,
                eos_token_id=63,
                pad_token_id=62,
                do_sample=False,
                subtalker_dosample=False,
                subtalker_top_p=1.0,
                subtalker_top_k=0,
                subtalker_temperature=1.0,
                output_hidden_states=True,
                output_logits=True,
                output_scores=True,
                return_dict_in_generate=True,
            )
            baseline = talker.generate(**kwargs)
            frames = torch.stack(
                [step[-1][0] for step in baseline.hidden_states if step[-1] is not None]
            )
            history = replay.MatchedHistory(frames)
            self.assertEqual(history.frames, 2)
            with replay.ForcedCodecHistory(talker, history) as forced:
                result = talker.generate(**kwargs)
            repeated = talker.generate(**kwargs)
        self.assertEqual(forced.forward_calls, 3)
        self.assertEqual(forced.predictor_calls, 2)
        self.assertTrue(torch.equal(forced.actual_codes, frames))
        self.assertEqual(result.sequences[0, -1].item(), 63)
        self.assertTrue(torch.equal(repeated.sequences, baseline.sequences))
        for step in range(3):
            self.assertTrue(torch.equal(forced.raw[step], baseline.logits[step][0]))
            self.assertTrue(
                torch.equal(forced.effective[step], baseline.scores[step][0])
            )
            self.assertTrue(torch.equal(repeated.logits[step], baseline.logits[step]))


if __name__ == "__main__":
    unittest.main()
