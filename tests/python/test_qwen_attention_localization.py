"""CPU contracts for D reuse and gradient qualification, not Qwen acceptance."""

import copy
import hashlib
import json
import tempfile
import time
import unittest
from contextlib import nullcontext
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from test_qwen_lora_refinement import ROOT, load, torch


def sha256(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


class AttentionPlanTests(unittest.TestCase):
    def setUp(self):
        self.legacy = load("run-qwen-lora-hybrids.py")
        self.helper = load("qwen_attention_localization.py")
        self.refine = load("qwen_lora_refinement.py")
        directory = ROOT / "docs" / "cmp50hx-research"
        self.plan = json.loads(
            (directory / ("astra-attention-localization-plan-20261202.json")).read_text(
                encoding="utf-8"
            )
        )
        self.original = json.loads(
            (directory / ("astra-causal-stage1-plan-20261130.json")).read_text(
                encoding="utf-8"
            )
        )

    def test_exact_d_schedule_and_reused_configuration(self):
        cases = self.helper.validate_plan(self.plan, self.original, self.legacy)
        schedule = self.helper.trajectory_schedule(
            cases, self.plan["development_cases"]
        )
        self.assertEqual(len(schedule), 10)
        self.assertEqual(
            {(s[0], s[1], s[3]) for s in schedule}, {("development", "hybrid-d", None)}
        )
        self.assertEqual([s[2] for s in schedule], self.plan["development_cases"])
        keys = [
            f"talker.model.layers.{i}.{m}.weight"
            for i in range(28)
            for m in self.legacy.MODULES
        ]
        groups = self.legacy.target_groups(keys)
        with patch.dict("sys.modules", {"qwen_lora_refinement": self.refine}):
            config = self.helper.configurations(keys, groups)
        self.assertEqual(
            config, {"hybrid-d": self.refine.configurations(keys, groups)["hybrid-d"]}
        )
        self.assertEqual(self.helper.EXPECTED_COUNTS, {"development": 10})

    def test_changed_gradient_or_development_workload_rejected(self):
        for field, value in (
            ("anchors", ["base"]),
            ("contexts", []),
            ("layers", [0]),
            ("finite_difference_steps", [0.01]),
            ("materialized_step", 0.5),
            ("max_tape_calls", 100),
            ("max_tape_bytes", 1),
            ("fd_tolerance", {"absolute": 1.0, "relative": 1.0}),
        ):
            changed = copy.deepcopy(self.plan)
            changed["gradient_qualification"][field] = value
            with self.subTest(field=field), self.assertRaises(ValueError):
                self.helper.validate_plan(changed, self.original, self.legacy)
        for field in ("states", "active_targets", "development_cases"):
            changed = copy.deepcopy(self.plan)
            changed[field] = []
            with self.subTest(field=field), self.assertRaises(ValueError):
                self.helper.validate_plan(changed, self.original, self.legacy)

    def test_completion_requires_explicit_gradient_pass(self):
        result = {
            "expected_counts": {"development": 10},
            "development": [{}] * 10,
            "base_restored": True,
            "baseline_after_restore_exact": True,
        }
        for status in (
            None,
            "not_run",
            "failed_qualification",
            "forward_backward_pass_fd_discrepancy",
        ):
            result["gradient_qualification"] = (
                {} if status is None else {"status": status}
            )
            self.assertEqual(
                self.legacy.completion_status(result),
                "incomplete_gradient_qualification",
            )
        result["gradient_qualification"] = {"status": "pass"}
        self.assertTrue(self.legacy.completion_status(result).startswith("completed"))

    def test_accent_counterfactuals_change_only_correctly_placed_marks(self):
        cases = json.loads((ROOT / "docs/cmp50hx-research" / (
            "astra-stress-counterfactuals-20261202.json"
        )).read_text(encoding="utf-8"))
        self.assertEqual(len(cases), 9)
        self.assertEqual(len({case["name"] for case in cases}), 9)
        for word, vowels in (("мука", ("у", "а")), ("атлас", ("а", "а")),
                             ("плачу", ("а", "у"))):
            rows = {case["variant"]: case["text"] for case in cases
                    if case["word"] == word}
            self.assertEqual(set(rows), {"unmarked", "first-vowel", "final-vowel"})
            plain = rows["unmarked"]
            self.assertNotIn("\u0301", plain)
            for variant, vowel in zip(
                ("first-vowel", "final-vowel"), vowels, strict=True
            ):
                text = rows[variant]
                self.assertEqual(text.replace("\u0301", ""), plain)
                self.assertEqual(text.count("\u0301"), 1)
                self.assertEqual(text[text.index("\u0301") - 1], vowel)
            self.assertLess(rows["first-vowel"].index("\u0301"),
                            rows["final-vowel"].index("\u0301"))

    def test_controls_are_rehashed_and_bound_to_exact_case_and_inputs(self):
        temporary_root = ROOT / ".tmp" / "attention-localization-tests"
        temporary_root.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(dir=temporary_root) as directory:
            root = Path(directory)
            case = self.plan["development_cases"][0]
            payload = root / "audio.wav"
            payload.write_bytes(b"synthetic payload, not audio")
            trace = root / "trace.json"
            value = {
                "case": case,
                "inputs": [{"signature": "prefill"}],
                "artifacts": [
                    {
                        "path": str(payload),
                        "bytes": payload.stat().st_size,
                        "sha256": sha256(payload),
                    }
                ],
            }

            def bind():
                trace.write_text(json.dumps(value), encoding="utf-8")
                entry = {
                    "case": case["name"],
                    "state": "beta035",
                    "trace": {
                        "path": str(trace),
                        "bytes": trace.stat().st_size,
                        "sha256": sha256(trace),
                    },
                }
                result = {
                    "development": [entry] + [{"state": "hybrid-a"}] * 19,
                    "base_restored": True,
                    "baseline_after_restore_exact": True,
                }
                (root / "results.json").write_text(json.dumps(result), encoding="utf-8")
                return {
                    "control_campaign": ".",
                    "development_cases": [case],
                    "control_results_sha256": sha256(root / "results.json"),
                }

            plan = bind()
            controls = self.helper.verify_controls(plan, root, sha256)
            self.assertEqual(
                controls[case["name"]]["prefill_inputs"], value["inputs"][0]
            )
            payload.write_bytes(b"corrupt")
            with self.assertRaisesRegex(ValueError, "payload"):
                self.helper.verify_controls(plan, root, sha256)
            payload.write_bytes(b"synthetic payload, not audio")
            for field, replacement in (("inputs", []), ("case", {**case, "seed": 66})):
                broken = copy.deepcopy(value)
                value[field] = replacement
                with (
                    self.subTest(field=field),
                    self.assertRaisesRegex(ValueError, "case/conditioning"),
                ):
                    self.helper.verify_controls(bind(), root, sha256)
                value = broken
            with self.assertRaisesRegex(ValueError, "campaign changed"):
                self.helper.verify_controls(
                    {**plan, "control_results_sha256": "0" * 64}, root, sha256
                )


@unittest.skipIf(torch is None, "optional research Torch unavailable")
class GradientQualificationTests(unittest.TestCase):
    def setUp(self):
        self.gradients = load("research_qwen_gradients.py")
        with patch.dict("sys.modules", {"research_qwen_gradients": self.gradients}):
            self.qualifier = load("qwen_gradient_qualification.py")

    def test_signed_ranking_and_hook_handle_identity(self):
        names = [
            "l0.self_attn.q_proj.weight",
            "l0.mlp.up_proj.weight",
            "l0.self_attn.k_proj.weight",
        ]
        rows = self.qualifier.gradient_rows(names, [-2.0, 1.0, 2.0])
        self.assertEqual(
            [row["tensor"] for row in rows], [names[2], names[0], names[1]]
        )
        self.assertEqual(rows[1]["signed_derivative"], -2.0)
        self.assertEqual([row["group"] for row in rows], ["attention"] * 2 + ["mlp"])
        model = torch.nn.Linear(2, 2)
        baseline = self.qualifier.hook_inventory(model)
        first = model.register_forward_hook(lambda *_: None)
        observed = self.qualifier.hook_inventory(model)
        first.remove()
        second = model.register_forward_hook(lambda *_: None)
        self.assertNotEqual(observed, self.qualifier.hook_inventory(model))
        second.remove()
        self.assertEqual(baseline, self.qualifier.hook_inventory(model))

    def test_backward_checks_parity_cache_ancestry_and_finite_gradients(self):
        # Use the same differentiable cache fixture as the seam tests. CUDA
        # counters are mocked: this test is not a real-model or VRAM receipt.
        from test_research_qwen_gradients import fixture

        model = fixture()
        tape = self.gradients.DecoderInputTape(model.talker)
        with torch.no_grad(), tape:
            cache = None
            for step in range(2):
                output = model.talker.model(
                    inputs_embeds=torch.arange(4).reshape(1, 1, 4).float() / (step + 1),
                    attention_mask=torch.ones(1, step + 1),
                    position_ids=torch.tensor([[[step]]]),
                    cache_position=torch.tensor([step]),
                    past_key_values=cache,
                )
                cache = output.past_key_values
            expected = model.talker.codec_head(output.last_hidden_state)[0, -1].float()
        tape.steps[0]["inputs_embeds"].requires_grad_(True)
        factors = {"talker.model.proj.weight": (torch.eye(4) * 0.1, torch.eye(4))}
        with self.gradients.LoRAGates(model, factors, scale=2) as scope:
            with (
                patch.object(torch.cuda, "synchronize"),
                patch.object(torch.cuda, "reset_peak_memory_stats"),
                patch.object(torch.cuda, "max_memory_allocated", return_value=123),
                patch.object(torch.cuda, "max_memory_reserved", return_value=456),
            ):
                result = self.qualifier._backward(
                    model.talker, tape, 1, scope, expected, expected, 6, range(6)
                )
                self.assertGreater(result["metrics"]["eos"]["prefill_gradient_norm"], 0)
                self.assertEqual(
                    result["metrics"]["eos"]["backward_peak_reserved_bytes"], 456
                )
                with self.assertRaisesRegex(ValueError, "forward differs"):
                    self.qualifier._backward(
                        model.talker,
                        tape,
                        1,
                        scope,
                        expected,
                        expected + 1,
                        6,
                        range(6),
                    )

    def test_finite_differences_restore_gates_on_success_and_failure(self):
        names = ("l0.self_attn.q_proj.weight", "l0.mlp.up_proj.weight")
        gates = torch.zeros(2, requires_grad=True)
        scope = SimpleNamespace(names=names, gates=gates)
        donor = torch.tensor([1.0, 0.0, -1.0, 0.5])

        def replay(*_):
            return donor + torch.stack((gates[0], gates[1], gates.sum(), -gates.sum()))

        metrics = self.qualifier._metrics(replay(), donor, 3, range(3))
        observed = {"metrics": {}}
        for key, loss in metrics.items():
            (derivative,) = torch.autograd.grad(loss, gates, retain_graph=True)
            observed["metrics"][key] = {
                "ranking": self.qualifier.gradient_rows(names, derivative.detach())
            }
        args = (
            None,
            None,
            0,
            scope,
            donor,
            observed,
            3,
            range(3),
            [0.01, 0.02],
            {"absolute": 1e-3, "relative": 0.01},
        )
        with patch.object(self.qualifier, "forward_tape", side_effect=replay):
            rows = self.qualifier._finite_differences(*args, time.monotonic() + 10)
        self.assertEqual(len(rows), 8)
        self.assertTrue(all(row["within_predeclared_tolerance"] for row in rows))
        self.assertTrue(torch.equal(gates, torch.zeros(2)))
        with self.assertRaises(TimeoutError):
            self.qualifier._finite_differences(*args, time.monotonic() - 1)
        self.assertTrue(torch.equal(gates, torch.zeros(2)))
        with patch.object(
            self.qualifier, "forward_tape", side_effect=ValueError("probe")
        ):
            with self.assertRaisesRegex(ValueError, "probe"):
                self.qualifier._finite_differences(*args, time.monotonic() + 10)
        self.assertTrue(torch.equal(gates, torch.zeros(2)))

    def test_partial_and_failed_qualification_preserve_restore_contract(self):
        # Orchestration only: no Qwen forward, device or allocator is used.
        from test_research_qwen_gradients import fixture

        model = fixture()
        model.talker.config = SimpleNamespace(
            codec_eos_token_id=6, code_predictor_config=SimpleNamespace(vocab_size=6)
        )
        factors = {f"target{i}": None for i in range(21)}
        configs = {"base": {"groups": {"early": list(factors)}}}
        calls = []
        pilot = SimpleNamespace(
            _factors=factors, restore_and_verify=lambda: calls.append("restore")
        )
        runner = SimpleNamespace(write_json=lambda *_: calls.append("receipt"))
        legacy = SimpleNamespace(
            in_configuration=lambda p, c, f: f({}),
            verify_weight_state=lambda *_: {"checked": True},
        )
        history = SimpleNamespace(frames=2, summary=lambda: {"frames": 2})
        plan = {
            "contexts": [{"case": "short", "history": "base", "frames": 2}],
            "anchors": ["base"],
            "max_tape_calls": 3,
            "max_tape_bytes": 100,
        }
        empty_tape = SimpleNamespace(steps=[])
        runner.trajectory = lambda *_a, **_kw: {"logits": [], "inputs": []}
        temporary_root = ROOT / ".tmp" / "attention-localization-tests"
        temporary_root.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(dir=temporary_root) as directory:
            kwargs = dict(
                tts=SimpleNamespace(model=model),
                pilot=pilot,
                runner=runner,
                legacy=legacy,
                prompt=None,
                cases=[{"name": "short"}],
                generation={},
                histories={("base", "short"): history},
                controls={},
                configs=configs,
                identities={},
                plan=plan,
            )
            with (
                patch.object(torch.cuda, "empty_cache"),
                patch.dict(
                    "sys.modules",
                    {
                        "research_qwen_causal": SimpleNamespace(
                            tensor_signature=lambda _: {}
                        )
                    },
                ),
            ):
                result = self.qualifier.run_qualification(
                    **kwargs,
                    output=Path(directory) / "deadline",
                    deadline=time.monotonic() - 1,
                )
                self.assertEqual(result["status"], "partial_soft_deadline")
                self.assertTrue(result["base_restored"])
                self.assertTrue(result["hooks_restored"])
                self.assertTrue(result["parameter_flags_restored"])
                with patch.object(
                    self.qualifier,
                    "DecoderInputTape",
                    return_value=(nullcontext(empty_tape)),
                ):
                    result = self.qualifier.run_qualification(
                        **kwargs,
                        output=Path(directory) / "failure",
                        deadline=time.monotonic() + 10,
                    )
                self.assertEqual(result["status"], "failed_qualification")
                self.assertIn("every full-history decision", result["error"])
                self.assertTrue(result["base_restored"])
                self.assertEqual(calls.count("restore"), 2)
