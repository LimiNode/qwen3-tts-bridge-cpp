"""Verify exact teacher compilation on the pinned Qwen CPU source seam."""

import importlib
import importlib.util
import sys
import unittest
from pathlib import Path
from types import SimpleNamespace
from typing import Any
from unittest.mock import patch

try:
    import torch as torch_module  # type: ignore[import-not-found]
except ImportError:
    torch_module = None

torch: Any = torch_module
SCRIPTS = Path(__file__).resolve().parents[2] / "scripts"


@unittest.skipUnless(
    torch is not None and importlib.util.find_spec("qwen_tts"),
    "optional research Qwen unavailable",
)
class TeacherCompileTests(unittest.TestCase):
    def test_exact_capture_and_different_mark_through_real_icl(self):
        if importlib.import_module("transformers").__version__ != "4.57.3":
            self.skipTest("sampler seam requires pinned Transformers")
        cfg = importlib.import_module("qwen_tts.core.models.configuration_qwen3_tts")
        mod = importlib.import_module("qwen_tts.core.models.modeling_qwen3_tts")
        source = importlib.import_module("qwen_tts.inference.qwen3_tts_model")
        with patch.dict(sys.modules):
            for name in (
                "qwen_codebook_campaign",
                "research_qwen_gradients",
                "research_qwen_replay",
                "research_qwen_causal",
                "qwen_predictor_probe",
                "qwen_corrective_lora",
                "compile-qwen-corrective-teachers",
            ):
                spec = importlib.util.spec_from_file_location(
                    name, SCRIPTS / f"{name}.py"
                )
                assert spec and spec.loader
                module = importlib.util.module_from_spec(spec)
                sys.modules[name] = module
                spec.loader.exec_module(module)
            compiler = sys.modules["compile-qwen-corrective-teachers"]
            predictor = dict(
                vocab_size=32,
                hidden_size=16,
                intermediate_size=32,
                num_hidden_layers=1,
                num_attention_heads=2,
                num_key_value_heads=1,
                head_dim=8,
                num_code_groups=16,
            )
            config = cfg.Qwen3TTSConfig(
                tts_model_type="voice_design",
                tts_pad_token_id=40,
                tts_bos_token_id=41,
                tts_eos_token_id=42,
                talker_config=dict(
                    code_predictor_config=predictor,
                    vocab_size=1060,
                    text_vocab_size=64,
                    hidden_size=16,
                    text_hidden_size=16,
                    intermediate_size=32,
                    num_hidden_layers=1,
                    num_attention_heads=2,
                    num_key_value_heads=1,
                    num_code_groups=16,
                    codec_language_id={"russian": 49},
                    spk_id={},
                    codec_eos_token_id=63,
                    codec_pad_id=62,
                    codec_bos_id=61,
                    codec_think_id=60,
                    codec_think_bos_id=59,
                    codec_think_eos_id=58,
                    pad_token_id=62,
                    rope_scaling={
                        "rope_type": "default",
                        "mrope_section": [1, 1, 2],
                        "interleaved": False,
                    },
                ),
            )
            config._attn_implementation = "eager"
            with torch.random.fork_rng(devices=[]):
                torch.random.default_generator.manual_seed(101)
                model = mod.Qwen3TTSForConditionalGeneration(config).eval()

            def processor(*, text, **_):
                shift = 1 if "мука́" in text else 0
                return {
                    "input_ids": torch.tensor(
                        [[1, 2, 3, 10 + shift, 11, 12, 13, 14, 15, 16, 17]]
                    )
                }

            tts = source.Qwen3TTSModel(
                model=model, processor=processor, generate_defaults={}
            )
            prompt = [
                SimpleNamespace(
                    ref_text="Иная фраза.",
                    ref_code=torch.ones(8, 16, dtype=torch.long),
                    ref_spk_embedding=torch.ones(16),
                    icl_mode=True,
                    x_vector_only_mode=False,
                )
            ]
            history = compiler.MatchedHistory(torch.arange(32).view(2, 16))
            right, signatures = compiler.capture(tts, prompt, "му́ка", history)
            wrong, counterfactual = compiler.capture(tts, prompt, "мука́", history)
            self.assertEqual(len(signatures), 3)
            self.assertTrue(compiler._compare_geometry(signatures, counterfactual))
            tensors = {}
            for prefix, tape in (("correct", right), ("wrong", wrong)):
                info = compiler.tape_payload(tape, prefix, tensors)
                self.assertEqual(len(info["steps"]), 3)
                self.assertEqual(info["cache_lengths"][0], 0)
                self.assertIn(f"{prefix}.2.inputs_embeds", tensors)
                self.assertFalse(tensors[f"{prefix}.2.inputs_embeds"].is_inference())
            self.assertIsNone(
                model.speech_tokenizer
            )  # No synthesis or decoding needed.


if __name__ == "__main__":
    unittest.main()
