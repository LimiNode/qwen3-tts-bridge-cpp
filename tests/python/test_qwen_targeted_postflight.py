"""Independent numeric postflight checks without a model or CUDA."""

import unittest

from test_qwen_lora_refinement import load, np, torch


@unittest.skipIf(np is None, "optional research numpy unavailable")
class TargetedPostflightTests(unittest.TestCase):
    def setUp(self) -> None:
        self.module = load("audit-qwen-targeted-interventions.py")

    def test_exact_self_distribution_is_zero_kl(self) -> None:
        values = np.array([1.0, 2.0, 0.5, 800.0])
        result = self.module.distribution_metrics(values, values, 2, 2)
        self.assertEqual(result["audio_kl_reference_to_edited"], 0.0)
        self.assertAlmostEqual(
            result["eos_log_odds"], 0.5 - np.log(np.exp(1) + np.exp(2))
        )

    @unittest.skipIf(torch is None, "optional research torch unavailable")
    def test_recorded_fp32_metrics_exact_not_fp64_tolerance(self) -> None:
        row = np.linspace(-12.0, 3.0, 3072, dtype=np.float32)
        eos, count = 2150, 2048
        tensor = torch.from_numpy(row)
        metric = {
            "continuation_token_count": count,
            "raw_eos_probability": float(tensor.softmax(-1)[eos]),
            "raw_eos_margin": float(tensor[eos] - tensor[:count].max()),
            "raw_eos_rank": int((tensor > tensor[eos]).sum()) + 1,
            "best_continuation_id": int(tensor[:count].argmax()),
        }
        self.assertGreaterEqual(self.module.verify_raw_row(row, metric, eos), 0)
        metric["raw_eos_probability"] += 1e-6
        with self.assertRaisesRegex(ValueError, "FP32 raw metric differs"):
            self.module.verify_raw_row(row, metric, eos)

    def test_service_logits_do_not_change_audio_metrics(self) -> None:
        baseline = np.array([0.0, 0.0, -3.0, 999.0])
        edited = np.array([np.log(3), 0.0, 2.0, -999.0])
        result = self.module.distribution_metrics(edited, baseline, 2, 2)
        self.assertAlmostEqual(
            result["audio_kl_reference_to_edited"],
            0.5 * np.log(0.5 / 0.75) + 0.5 * np.log(0.5 / 0.25),
        )
        changed = edited.copy()
        changed[3] = 10000
        self.assertEqual(
            result, self.module.distribution_metrics(changed, baseline, 2, 2)
        )

    def test_nonfinite_shape_and_overlapping_ids_fail_closed(self) -> None:
        for raw, donor, eos, count in (
            ([0.0, 1.0], [1.0], 1, 1),
            ([0.0, float("nan")], [0.0, 0.0], 1, 1),
            ([0.0, 1.0], [0.0, 0.0], 0, 1),
            ([0.0, 1.0], [0.0, 0.0], 1, 0),
        ):
            with self.subTest(raw=raw, eos=eos, count=count):
                with self.assertRaises(ValueError):
                    self.module.distribution_metrics(raw, donor, eos, count)
