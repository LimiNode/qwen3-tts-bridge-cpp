"""Model-free fixtures for pre-trim Talker EOS observation."""

from __future__ import annotations

import importlib.util
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from typing import Any

try:
    import torch as torch_module  # type: ignore[import-not-found]
    import transformers as transformers_module  # type: ignore[import-not-found]
    from transformers.generation.logits_process import (  # type: ignore[import-not-found]
        LogitsProcessorList,
        MinNewTokensLengthLogitsProcessor,
        SuppressTokensLogitsProcessor,
    )
    from transformers.generation.stopping_criteria import (  # type: ignore[import-not-found]
        EosTokenCriteria,
        MaxLengthCriteria,
        StoppingCriteriaList,
    )
except ImportError:
    torch_module = None
    transformers_module = None

torch: Any = torch_module
transformers: Any = transformers_module


def load_observer():
    path = Path(__file__).parents[2] / "scripts" / "research_qwen_eos.py"
    spec = importlib.util.spec_from_file_location("research_qwen_eos", path)
    if spec is None or spec.loader is None:
        raise RuntimeError("could not load EOS observer")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


observer = load_observer()


class StopClassificationTests(unittest.TestCase):
    def test_early_eos_is_not_hidden_by_trimmed_codec_history(self):
        result = observer.classify_stop([0, 1, 3], 3, ["EosTokenCriteria"], 2, 2)
        self.assertEqual(result["stop_reason"], "EOS")
        self.assertEqual(result["eos_timing"], "early_eos")
        self.assertEqual(result["semantic_completeness"], "not_assessed")

    def test_normal_eos_candidate_is_not_quality_pass(self):
        result = observer.classify_stop([0, 1, 0, 1, 3], 3, ["EosTokenCriteria"], 4, 2)
        self.assertEqual(result["stop_reason"], "EOS")
        self.assertEqual(result["eos_timing"], "natural_eos_candidate")
        self.assertEqual(result["semantic_completeness"], "not_assessed")

    def test_generation_cap_is_not_eos(self):
        result = observer.classify_stop([0, 1, 0, 1], 3, ["MaxLengthCriteria"], 3, 2)
        self.assertEqual(result["stop_reason"], "MAX_TOKENS")
        self.assertEqual(result["eos_timing"], "not_applicable")


@unittest.skipUnless(
    torch is not None
    and transformers is not None
    and transformers.__version__ == "4.57.3",
    "source EOS observation requires research torch/Transformers 4.57.3",
)
class TalkerObservationTests(unittest.TestCase):
    def make_talker(self, desired_tokens, frame_tokens=None):
        # The fixture follows the pinned _sample boundaries, not model math.
        # Real HF processor/criteria lists and Torch token selection execute.
        class Talker:
            config = SimpleNamespace(codec_eos_token_id=3)

            def _sample(
                self,
                input_ids,
                logits_processor,
                stopping_criteria,
                generation_config,
                **kwargs,
            ):
                del generation_config, kwargs
                hidden_states = []
                previous = None
                for token in desired_tokens:
                    logits = torch.zeros((1, 5), dtype=torch.float32)
                    logits[0, token] = 10
                    scores = logits_processor(input_ids, logits)
                    selected = scores.argmax(dim=-1)
                    if previous is None:
                        complete = None
                    else:
                        frame_token = (
                            frame_tokens[len(hidden_states) - 1]
                            if frame_tokens is not None
                            else previous
                        )
                        complete = torch.tensor([[frame_token, 2]])
                    hidden_states.append((None, complete))
                    input_ids = torch.cat((input_ids, selected[:, None]), dim=-1)
                    previous = int(selected[0])
                    if bool(stopping_criteria(input_ids, None)[0]):
                        break
                return SimpleNamespace(sequences=input_ids, hidden_states=hidden_states)

        return Talker()

    def sample(self, talker, max_tokens):
        return talker._sample(
            torch.empty((1, 0), dtype=torch.int64),
            logits_processor=LogitsProcessorList(
                [
                    MinNewTokensLengthLogitsProcessor(0, 2, 3),
                    SuppressTokensLogitsProcessor([4]),
                ]
            ),
            stopping_criteria=StoppingCriteriaList(
                [
                    MaxLengthCriteria(max_tokens),
                    EosTokenCriteria(3),
                ]
            ),
            generation_config=SimpleNamespace(do_sample=False, num_beams=1),
        )

    def test_early_normal_and_capped_real_processor_paths(self):
        cases = (
            ([0, 1, 3], 10, "EOS", "early_eos", 2),
            ([0, 1, 0, 1, 3], 10, "EOS", "natural_eos_candidate", 4),
            ([0, 1, 0, 1, 0], 4, "MAX_TOKENS", "not_applicable", 3),
        )
        for tokens, cap, reason, timing, frames in cases:
            with self.subTest(reason=reason, timing=timing):
                talker = self.make_talker(tokens)
                with observer.TalkerObservation(talker) as observation:
                    self.sample(talker, cap)
                self.assertEqual(observation.summary["stop_reason"], reason)
                self.assertEqual(observation.summary["eos_timing"], timing)
                self.assertEqual(observation.summary["complete_audio_frames"], frames)
                self.assertNotIn(3, observation.codes[:, 0].tolist())
                self.assertEqual(
                    observation.summary["token_frame_alignment"], "verified"
                )
                self.assertEqual(
                    observation.summary["codec_frame_token_ids"],
                    tokens[:frames],
                )
                mapping = observation.summary["selected_token_frame_map"]
                self.assertEqual(
                    [item["frame_index"] for item in mapping],
                    [
                        index if index < frames else None
                        for index in range(len(mapping))
                    ],
                )
                self.assertEqual(
                    [item["selected_token_index"] for item in mapping],
                    list(range(len(mapping))),
                )
                self.assertEqual(
                    [item["forward_pass_index"] for item in mapping],
                    list(range(1, len(mapping) + 1)),
                )
                first = observation.summary["first_full_codec_frame"]
                self.assertEqual(first["codec_frame_index"], 0)
                self.assertEqual(first["selected_token_index"], 0)
                self.assertEqual(first["forward_pass_index"], 1)
                self.assertEqual(
                    observation.summary["last_full_audio_frame_token_id"],
                    tokens[frames - 1],
                )
                self.assertEqual(
                    observation.steps[0]["processors"][0]["newly_masked_token_ids"], [3]
                )
                self.assertEqual(
                    observation.steps[0]["processors"][1]["newly_masked_token_ids"], [4]
                )
                self.assertEqual(len(observation.steps[-1]["stopping_criteria"]), 2)
                self.assertNotIn("_sample", talker.__dict__)

    def test_observer_preserves_raw_scores_selected_ids_and_codes(self):
        talker = self.make_talker([3, 1, 3])
        with observer.TalkerObservation(talker, enabled=False) as baseline:
            result = self.sample(talker, 10)
        with observer.TalkerObservation(talker) as observed:
            repeated = self.sample(talker, 10)
        self.assertTrue(torch.equal(result.sequences, repeated.sequences))
        self.assertTrue(torch.equal(baseline.codes, observed.codes))
        self.assertEqual(float(observed.raw[0][3]), 10.0)
        self.assertTrue(torch.isneginf(observed.effective[0][3]))
        self.assertEqual(float(observed.probabilities[0][3]), 0.0)
        self.assertEqual(observed.selected_ids[-1], 3)

    def test_rejects_unverified_token_frame_alignment(self):
        talker = self.make_talker([0, 1, 3], frame_tokens=[9, 8])
        with observer.TalkerObservation(talker):
            with self.assertRaisesRegex(ValueError, "do not align"):
                self.sample(talker, 10)

    def test_restores_preexisting_instance_method_even_on_failure(self):
        talker = self.make_talker([0, 1, 3])
        original = talker._sample
        talker._sample = original
        with self.assertRaisesRegex(RuntimeError, "fixture failure"):
            with observer.TalkerObservation(talker):
                raise RuntimeError("fixture failure")
        self.assertIs(talker._sample, original)

    def test_writes_portable_arrays_and_valid_json(self):
        import json

        import numpy as np  # type: ignore[import-not-found]

        talker = self.make_talker([0, 1, 3])
        with observer.TalkerObservation(talker) as observation:
            self.sample(talker, 10)
        with TemporaryDirectory() as directory:
            target = Path(directory) / "trace"
            observation.save(target)
            trace = json.loads((target / "trace.json").read_text(encoding="utf-8"))
            self.assertEqual(trace["stop_reason"], "EOS")
            with np.load(target / "sampler-scores.npz", allow_pickle=False) as arrays:
                self.assertEqual(arrays["raw_logits"].shape, (3, 5))
                self.assertEqual(arrays["effective_probabilities"][0, 3], 0)


if __name__ == "__main__":
    unittest.main()
