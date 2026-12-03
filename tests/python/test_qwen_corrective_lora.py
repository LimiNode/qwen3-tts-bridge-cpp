"""CPU smoke with the pinned Qwen classes at tiny, synthetic dimensions."""

import hashlib
import importlib.util
import json
import sys
import tempfile
import time
import unittest
import wave
from pathlib import Path
from typing import Any
from unittest.mock import patch

try:
    import torch as torch_module  # type: ignore[import-not-found]
except ImportError:
    torch_module = None

torch: Any = torch_module


@unittest.skipUnless(
    torch is not None and importlib.util.find_spec("qwen_tts"),
    "optional locked Qwen research runtime unavailable",
)
class CorrectiveSmokeTests(unittest.TestCase):
    def setUp(self):
        from qwen_tts.core.models.configuration_qwen3_tts import (  # type: ignore
            Qwen3TTSTalkerCodePredictorConfig,
            Qwen3TTSTalkerConfig,
        )
        from qwen_tts.core.models.modeling_qwen3_tts import (  # type: ignore
            Qwen3TTSTalkerForConditionalGeneration,
        )

        self.enterContext(patch.dict(sys.modules))
        scripts = Path(__file__).resolve().parents[2] / "scripts"
        for name in (
            "lora_beta_pilot",
            "qwen_corrective_corpus",
            "qwen_predictor_probe",
            "research_qwen_gradients",
            "qwen_corrective_lora",
        ):
            spec = importlib.util.spec_from_file_location(name, scripts / f"{name}.py")
            assert spec is not None and spec.loader is not None
            value = importlib.util.module_from_spec(spec)
            sys.modules[name] = value
            spec.loader.exec_module(value)
        self.mod: Any = sys.modules["qwen_corrective_lora"]
        self.replay: Any = sys.modules["research_qwen_gradients"]
        self.predictor: Any = sys.modules["qwen_predictor_probe"]
        self.key = "talker.model.layers.0.self_attn.o_proj.weight"
        nt = torch.get_num_threads()
        torch.set_num_threads(1)
        self.addCleanup(torch.set_num_threads, nt)
        config = Qwen3TTSTalkerConfig(
            code_predictor_config=Qwen3TTSTalkerCodePredictorConfig(
                hidden_size=16,
                vocab_size=32,
                intermediate_size=24,
                num_hidden_layers=1,
                num_attention_heads=4,
                num_key_value_heads=2,
                head_dim=4,
                num_code_groups=16,
                attn_implementation="eager",
            ),
            num_hidden_layers=1,
            hidden_size=16,
            text_hidden_size=16,
            text_vocab_size=48,
            intermediate_size=24,
            num_attention_heads=4,
            num_key_value_heads=2,
            head_dim=4,
            num_code_groups=16,
            vocab_size=40,
            codec_eos_token_id=36,
            attn_implementation="eager",
            rope_scaling={
                "rope_type": "default",
                "mrope_section": [1, 1, 0],
                "interleaved": True,
            },
        )
        model = torch.nn.Module()
        with torch.random.fork_rng(devices=[]):
            torch.random.default_generator.manual_seed(94)
            model.talker = Qwen3TTSTalkerForConditionalGeneration(config)
            model.speaker_encoder = torch.nn.Linear(8, 8)
            model.codec_decoder = torch.nn.Linear(8, 8)
        self.model = model.eval()
        self.target = self.model.get_submodule(self.key.removesuffix(".weight"))
        self.codes = torch.arange(16).repeat(2, 1)
        self.codes[1] += 16

    def tape(self, seed: int, *, contrast: bool = False):
        seq = torch.Generator(device="cpu").manual_seed(seed)
        tape = self.replay.DecoderInputTape(self.model.talker)
        offset = 0
        for count in (3, 1, 1):
            emb = torch.randn(1, count, 16, generator=seq)
            if contrast and offset == 0:
                emb[:, -1] *= -1
            pos = torch.arange(offset, offset + count)
            tape.steps.append(
                {
                    "inputs_embeds": emb,
                    "attention_mask": torch.ones(1, offset + count),
                    "position_ids": pos.view(1, 1, -1).expand(3, 1, -1),
                    "cache_position": pos,
                }
            )
            tape.cache_lengths.append(offset)
            offset += count
        return tape

    def test_exact_alignment_label_mask_and_terminal_without_double_shift(self):
        tape = self.tape(5)
        sample = self.mod.CompiledTeacher(self.codes, tape)
        with torch.no_grad():
            terms, _ = self.mod.loss_terms(self.model.talker, sample)
            rows = self.replay.forward_tape_rows(self.model.talker, tape, {0, 1, 2})
            all_values = torch.stack([x[0] for x in rows.values()])
            joint_vocab = [*range(32), 36]
            audio_or_eos = all_values[:, joint_vocab].log_softmax(-1)
            joint = -audio_or_eos[:2].gather(1, self.codes[:, :1]).mean()
            torch.testing.assert_close(terms["coarse"] + terms["continue"], joint)
            torch.testing.assert_close(terms["terminal_eos"], -audio_or_eos[-1, -1])
            hidden = torch.cat([rows[0][1], rows[1][1]])
            predictor = self.predictor.predictor_logits(
                self.model.talker, hidden, self.codes, sequential=True
            )
            expected = (
                -predictor.log_softmax(-1).gather(2, self.codes[:, 1:, None]).mean()
            )
            torch.testing.assert_close(terms["residual"], expected)
            mask = torch.tensor([False, True, True])
            masked = self.mod.CompiledTeacher(self.codes, tape, label_mask=mask)
            a, _ = self.mod.loss_terms(self.model.talker, masked)
            changed = self.codes.clone()
            changed[0] ^= 1
            b, _ = self.mod.loss_terms(
                self.model.talker,
                self.mod.CompiledTeacher(changed, tape, label_mask=mask),
            )
            self.assertTrue(all(torch.equal(a[key], b[key]) for key in a))
            masked_eos = self.mod.CompiledTeacher(
                self.codes, tape, label_mask=torch.tensor([True, True, False])
            )
            with self.assertRaisesRegex(ValueError, "terminal EOS"):
                self.mod.loss_terms(self.model.talker, masked_eos)
            eos_in_audio = self.codes.clone()
            eos_in_audio[0, 0] = 36
            with self.assertRaisesRegex(ValueError, "never EOS"):
                self.mod.loss_terms(
                    self.model.talker, self.mod.CompiledTeacher(eos_in_audio, tape)
                )

    def test_frozen_predictor_reaches_correction_and_restore_on_exception(self):
        sample = self.mod.CompiledTeacher(self.codes, self.tape(2))
        correction = self.mod.CorrectiveLoRA(self.model, [self.key], rank=4, seed=4)
        flags = [p.requires_grad for p in self.model.parameters()]
        with self.assertRaisesRegex(RuntimeError, "deliberate"):
            with correction:
                self.assertFalse(any(p.requires_grad for p in self.model.parameters()))
                terms, _ = self.mod.loss_terms(self.model.talker, sample)
                terms["residual"].backward()
                b, a = correction.factors[self.key]
                self.assertGreater(float(b.grad.norm()), 0)
                self.assertEqual(float(a.grad.norm()), 0)  # initial B=0
                self.assertTrue(all(p.grad is None for p in self.model.parameters()))
                raise RuntimeError("deliberate")
        self.assertEqual([p.requires_grad for p in self.model.parameters()], flags)
        self.assertFalse(self.target._forward_hooks)

    def test_multi_example_overfit_roundtrip_and_effective_target(self):
        corpus = [
            (
                "marked",
                "stress",
                self.mod.CompiledTeacher(
                    self.codes,
                    self.tape(5),
                    self.tape(5, contrast=True),
                ),
            ),
            (
                "short",
                "supervised",
                self.mod.CompiledTeacher(
                    self.codes.flip(0),
                    self.tape(17),
                ),
            ),
            (
                "preserve",
                "preservation",
                self.mod.CompiledTeacher(
                    self.codes,
                    self.tape(19),
                ),
            ),
        ]
        frozen = {k: v.clone() for k, v in self.model.state_dict().items()}
        correction = self.mod.CorrectiveLoRA(self.model, [self.key], rank=8, seed=4)
        result = self.mod.overfit(
            self.model,
            correction,
            corpus,
            steps=18,
            learning_rate=0.01,
            deadline=time.monotonic() + 30,
        )
        initial, final = result["initial"], result["final"]
        for case in ("marked", "short"):
            self.assertLess(
                sum(final[case][k] for k in ("coarse", "residual")),
                sum(initial[case][k] for k in ("coarse", "residual")),
            )
        self.assertIn("stress_margin", final["marked"])
        self.assertAlmostEqual(initial["preserve"]["preservation"], 0)
        self.assertEqual(result["speech_quality"], "not_assessed")
        self.assertTrue(
            all(torch.equal(v, frozen[k]) for k, v in self.model.state_dict().items())
        )
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / "correction.safetensors"
            correction.save(path)
            changed = self.mod.CorrectiveLoRA(
                self.model,
                [self.key],
                rank=8,
                seed=17,
                anchor={"beta": 1.0},
            )
            with self.assertRaisesRegex(ValueError, "anchor"):
                changed.load(path)
            restored = self.mod.CorrectiveLoRA(self.model, [self.key], rank=8, seed=17)
            restored.load(path)
        self.assertTrue(
            all(
                torch.equal(a, b)
                for a, b in zip(
                    correction.parameters(),
                    restored.parameters(),
                    strict=True,
                )
            )
        )
        b, a = correction.factors[self.key]
        self.assertGreater(float(a.grad.norm()), 0)
        merged = restored.merge_values()
        self.assertTrue(torch.equal(merged[self.key], frozen[self.key] + b @ a))
        self.assertFalse(torch.equal(merged[self.key], frozen[self.key]))
        value = torch.arange(16).float().view(1, 16) / 16
        with restored:
            activated = self.target(value)
        actual = torch.nn.functional.linear(value, merged[self.key])
        torch.testing.assert_close(actual, activated)

    def test_hash_bound_compiled_tapes_preserve_labels_and_reject_wrong_cohort(self):
        from safetensors.torch import save_file  # type: ignore[import-not-found]

        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp).resolve()

            def bound(path: Path) -> dict:
                return {
                    "path": path.name,
                    "sha256": hashlib.sha256(path.read_bytes()).hexdigest(),
                }

            def wav(name: str, data: bytes) -> dict:
                path = root / name
                with wave.open(str(path), "wb") as stream:
                    stream.setnchannels(1)
                    stream.setsampwidth(2)
                    stream.setframerate(24_000)
                    stream.writeframes(data)
                return bound(path)

            dataset = root / "dataset.json"
            row = {
                "id": "test",
                "split": "train",
                "purpose": "stress",
                "text": "Тут му́ка.",
                "wrong_text": "Тут мука́.",
                "ref_text": "Иная фраза.",
                "voice_id": "fixture",
                "audio": wav("test.wav", b"\x01\x00" * 800),
                "reference": wav("reference.wav", b"\x02\x00" * 800),
                "group": {"text_family": "fixture-muka", "source_work": "mock"},
                "origin": "real",
                "rights": {
                    "source_url": "https://example.invalid",
                    "source_revision": "a",
                    "source_item_id": "a",
                    "reference_item_id": "b",
                    "license": "test fixture",
                    "attribution": "test",
                    "reviewer": "test",
                    "training_use": "verified",
                    "voice_use": "verified",
                },
                "review": {
                    **dict.fromkeys(
                        (
                            "text_alignment",
                            "final_tail",
                            "reference_alignment",
                            "same_speaker",
                            "stress",
                        ),
                        "pass",
                    ),
                    "observer": "test",
                },
            }
            dataset.write_text(
                json.dumps({"schema_version": 1, "examples": [row]}), encoding="utf-8"
            )
            source = self.tape(5)
            wrong = self.tape(5, contrast=True)
            tensors = {
                "codes": self.codes,
                "label_mask": torch.tensor([True, True, True]),
            }
            slots = {}
            for name, tape in (("correct", source), ("wrong", wrong)):
                for i, step in enumerate(tape.steps):
                    for key, value in step.items():
                        tensors[f"{name}.{i}.{key}"] = value.contiguous()
                slots[name] = {
                    "steps": [{} for _ in tape.steps],
                    "cache_lengths": tape.cache_lengths,
                }
            payload = root / "example.safetensors"
            save_file(tensors, payload)
            entry = {
                k: row[k] for k in ("id", "split", "purpose", "text", "wrong_text")
            }
            entry.update(payload=bound(payload), **slots)
            manifest = root / "compiled.json"
            data = {
                "schema_version": 1,
                "anchor": self.mod.ANCHOR,
                "dataset_manifest": bound(dataset),
                "examples": [entry],
            }

            def write() -> None:
                manifest.write_text(json.dumps(data), encoding="utf-8")

            write()
            name, purpose, teacher = self.mod.load_compiled(root, manifest)[0]
            self.assertEqual((name, purpose), ("test", "stress"))
            self.assertTrue(torch.equal(teacher.codes, self.codes))
            expected, _ = self.mod.loss_terms(
                self.model.talker, self.mod.CompiledTeacher(self.codes, source, wrong)
            )
            actual, _ = self.mod.loss_terms(self.model.talker, teacher)
            self.assertTrue(all(torch.equal(expected[k], actual[k]) for k in expected))
            entry["split"] = "held_out"
            write()
            with self.assertRaisesRegex(ValueError, "differs from curated corpus"):
                self.mod.load_compiled(root, manifest)
            entry["split"] = "train"
            write()
            with payload.open("ab") as stream:
                stream.write(b"changed")
            with self.assertRaisesRegex(ValueError, "SHA-256"):
                self.mod.load_compiled(root, manifest)
