"""Frozen materialized-target experiment using the qualified Qwen generator.

No second loader/sampler, training or checkpoint exports. Compare actual BF16
weight replacements, not dynamic gates. Each trajectory owns a fresh cache.
"""

from __future__ import annotations

import json
import random
import time
from pathlib import Path
from typing import Any

ATTENTION = "talker.model.layers.1.self_attn.o_proj.weight"
MLP = "talker.model.layers.1.mlp.gate_proj.weight"
STATES = (
    "ru-unchanged",
    "remove-attention",
    "remove-mlp",
    "remove-pair",
    "random-matched-pair",
    "norm-matched-pair",
)
CONTEXTS = (
    {"case": "ru-ladno", "history": "ru-stress", "frames": 2},
    {"case": "ru-no", "history": "ru-stress", "frames": 3},
    {"case": "ru-ladno", "history": "base", "frames": 12},
)
EXPECTED_COUNTS = {"free": 0, "development": 0}


def random_pair(seed: int) -> list[str]:
    """One fixed random layer control, constrained to equal projection shapes."""
    rng = random.Random(seed)
    return [
        f"talker.model.layers.{rng.choice((0, 2))}.{projection}.weight"
        for projection in ("self_attn.o_proj", "mlp.gate_proj")
    ]


def configurations(keys: Any, groups: dict) -> dict:
    """Use existing Base/full-RU anchors without adding hybrid configurations."""
    if set(keys) != set(groups["early"] + groups["late"]):
        raise ValueError("unexpected adapter inventory")
    return {}


def trajectory_schedule(cases: list[dict], development: list[dict]) -> list:
    """The bounded intervention block owns its free and forced schedule."""
    del cases, development
    return []


def validate_plan(plan: dict, original: dict, legacy: Any) -> list[dict]:
    """Inherit exact sampler/resources and freeze the small causal comparison."""
    inherited = {
        **plan,
        "states": list(legacy.STATES),
        "active_targets": legacy.ACTIVE_TARGETS,
    }
    cases = legacy.validate_plan(inherited, original)
    target = plan["targeted"]
    if (
        plan["states"]
        or plan["active_targets"]
        or target["states"] != list(STATES)
        or target["targets"] != [ATTENTION, MLP]
        or target["contexts"] != list(CONTEXTS)
        or target["random_seed"] != 73021
        or target["random_targets"] != random_pair(73021)
        or target["norm_seed"] != 73022
        or target["norm_relative_tolerance"] != 0.03
        or target["max_backup_bytes"] != 64 * 1024**2
        or target["expected_free"] != 24
        or target["expected_forced"] != 18
    ):
        raise ValueError("frozen target/control workload differs")
    corpus = Path(__file__).parents[1] / plan["development_manifest"]
    from lora_beta_pilot import sha256_file

    if sha256_file(corpus) != plan["development_manifest_sha256"]:
        raise ValueError("development input identity differs")
    frozen = json.loads(corpus.read_text(encoding="utf-8"))
    if plan["development_cases"] != frozen:
        raise ValueError("source development texts differ")
    gradient = Path(__file__).parents[1] / plan["gradient_report"]
    if sha256_file(gradient) != plan["gradient_report_sha256"]:
        raise ValueError("qualified gradient evidence changed")
    if json.loads(gradient.read_text(encoding="utf-8"))["gradient"]["status"] != "pass":
        raise ValueError("real-model gradient path is not qualified")
    extras = [
        c for c in frozen if c["name"] in ("ru-stress-contrast", "ru-natural-ending")
    ]
    if target["free_cases"] != cases + extras or len(extras) != 2:
        raise ValueError("free cases/conditioning differ")
    return cases


def norm_matched_replacement(
    anchor: Any, delta: Any, *, seed: int, tolerance: float = 0.03
) -> tuple[Any, dict]:
    """Match realized BF16 change norm, not merely the pre-rounding noise norm."""
    import torch

    base = anchor.detach().to(device="cpu", copy=True)
    delta = delta.detach().to(device="cpu", dtype=torch.float32)
    wanted = float(delta.norm())
    if (
        base.shape != delta.shape
        or not torch.isfinite(base).all()
        or not torch.isfinite(delta).all()
        or wanted <= 0
        or not 0 < tolerance <= 0.03
    ):
        raise ValueError("finite positive reference norm and matched shapes required")
    generator = torch.Generator(device="cpu").manual_seed(seed)
    noise = torch.randn(base.shape, generator=generator, dtype=torch.float32)
    noise *= wanted / float(noise.norm())
    original = base.float()

    def candidate(scale: float) -> tuple[Any, float]:
        value = (original + noise * scale).to(base.dtype)
        return value, float((value.float() - original).norm())

    low, high = 0.0, 1.0
    for _ in range(16):
        _, norm = candidate(high)
        if norm >= wanted:
            break
        high *= 2
    else:
        raise ValueError("cannot bracket materialized random-control norm")
    for iteration in range(32):
        scale = (low + high) / 2
        value, norm = candidate(scale)
        error = abs(norm - wanted) / wanted
        if error <= tolerance:
            return value, {
                "seed": seed,
                "reference_change_norm": wanted,
                "realized_change_norm": norm,
                "relative_error": error,
                "noise_scale": scale,
                "iterations": iteration + 1,
                "tolerance": tolerance,
            }
        if norm < wanted:
            low = scale
        else:
            high = scale
    raise ValueError("realized random-control norm outside frozen tolerance")


def replacements(pilot: Any, state: str, plan: dict) -> tuple[dict, list[dict]]:
    """Construct only the selected real replacements relative to full RU."""
    from source_lab_identity import resident_tensor_identity

    selected = {
        "ru-unchanged": [ATTENTION],
        "remove-attention": [ATTENTION],
        "remove-mlp": [MLP],
        "remove-pair": [ATTENTION, MLP],
        "random-matched-pair": plan["random_targets"],
        "norm-matched-pair": [ATTENTION, MLP],
    }[state]
    result, stats = {}, []
    for index, name in enumerate(selected):
        anchor = pilot._state[name].detach().to(device="cpu", copy=True)
        original = pilot._originals[name]
        detail = {"tensor": name, "before": resident_tensor_identity(anchor)}
        if state == "ru-unchanged":
            value = anchor.clone()
        elif state == "norm-matched-pair":
            value, numerical = norm_matched_replacement(
                anchor,
                original.float() - anchor.float(),
                seed=plan["norm_seed"] + index,
                tolerance=plan["norm_relative_tolerance"],
            )
            detail["norm_control"] = numerical
        else:
            value = original.clone()
        if state == "random-matched-pair":
            intended = pilot._state[[ATTENTION, MLP][index]]
            if anchor.shape != intended.shape or anchor.dtype != intended.dtype:
                raise ValueError("random control is not shape/dtype matched")
        result[name] = value
        detail.update(
            after=resident_tensor_identity(value),
            realized_change_norm=float((value.float() - anchor.float()).norm()),
            changed_elements=int((value != anchor).sum()),
        )
        stats.append(detail)
    return result, stats


def verify_scoped_weights(model: Any, expected: dict, edits: dict) -> dict:
    """Hash the entire resident state; only selected exact replacements differ."""
    from source_lab_identity import resident_tensor_identity

    state = model.state_dict()
    if set(state) != set(expected) or set(edits) - set(expected):
        raise ValueError("resident state inventory differs")
    for name, value in state.items():
        identity = (
            resident_tensor_identity(edits[name]) if name in edits else expected[name]
        )
        if resident_tensor_identity(value) != identity:
            raise ValueError(f"out-of-scope or incorrect weight edit: {name}")
    return {
        "selected_exact": len(edits),
        "other_tensors_exact": len(state) - len(edits),
    }


def paired_metrics(run: dict, donor: dict, eos: int, ids: Any) -> list[dict]:
    """Audio-only KL on identical full inputs, before free-history divergence."""
    import torch
    from research_qwen_gradients import audio_kl, eos_log_odds

    if run["inputs"] != donor["inputs"] or not run["logits"]:
        raise ValueError("matched-history conditioning differs from Base donor")
    if len(run["logits"]) != len(donor["logits"]):
        raise ValueError("matched-history decision count differs")
    with torch.inference_mode():
        return [
            {
                "decision": i,
                "eos_log_odds": float(eos_log_odds(row, eos, ids)),
                "base_eos_log_odds": float(eos_log_odds(base, eos, ids)),
                "audio_kl_base_to_edited": float(audio_kl(base, row, eos, ids)),
            }
            for i, (row, base) in enumerate(
                zip(run["logits"], donor["logits"], strict=True)
            )
        ]


def run_interventions(
    *,
    tts: Any,
    pilot: Any,
    runner: Any,
    legacy: Any,
    prompt: Any,
    cases: list[dict],
    generation: dict,
    histories: dict,
    controls: dict,
    configs: dict,
    identities: dict,
    plan: dict,
    output: Path,
    deadline: float,
) -> dict:
    """Run free speech before full-history diagnostics; never rank quality."""
    from qwen_gradient_qualification import hook_inventory
    from research_qwen_interventions import ReversibleWeightEdit

    output.mkdir(parents=True, exist_ok=False)
    frozen = plan["targeted"]
    result: dict[str, Any] = {
        "status": "running",
        "states": [],
        "donors": [],
        "listening": "not_assessed",
        "checkpoint_writes": False,
    }
    hooks = hook_inventory(tts.model)
    flags = [p.requires_grad for p in tts.model.parameters()]
    case_map = {c["name"]: c for c in cases}
    donor_runs = {}
    eos = int(tts.model.talker.config.codec_eos_token_id)
    ids = range(int(tts.model.talker.config.code_predictor_config.vocab_size))
    early = legacy.load_script("run-qwen-causal-early.py")

    def persist() -> None:
        runner.write_json(output / "results.json", result)

    def admitted() -> None:
        if time.monotonic() >= deadline:
            raise TimeoutError("targeted soft deadline; retain partial evidence")

    def execute(case: dict, directory: Path, history: Any = None) -> dict:
        admitted()
        return runner.trajectory(
            tts, prompt, case, generation, directory, observed=True, history=history
        )

    try:
        # Source-bound Base donors on each complete context. No shortened histories.
        for index, context in enumerate(CONTEXTS):
            history = histories[context["history"], context["case"]]
            if history.frames != context["frames"]:
                raise ValueError("complete history frame count differs")
            path = output / f"donor-base-context{index}"
            donor = execute(case_map[context["case"]], path, history)
            donor_runs[index] = donor
            result["donors"].append(
                {
                    **context,
                    "history_identity": history.summary(),
                    "trace": runner.artifact(path / "trace.json"),
                }
            )
            if context["history"] == "base":
                early.require_saved_equal(path, controls["base", context["case"]])
            persist()
        for state in STATES:
            admitted()
            record: dict[str, Any] = {
                "state": state,
                "free": [],
                "forced": [],
                "restored": False,
            }
            result["states"].append(record)
            persist()
            with pilot.selective(default=1.0):
                legacy.verify_weight_state(pilot, configs["ru-stress"], identities)
                values, record["edits"] = replacements(pilot, state, frozen)
                intervention = ReversibleWeightEdit(
                    tts.model,
                    values,
                    mode="replace",
                    max_backup_bytes=frozen["max_backup_bytes"],
                )
                with intervention:
                    record["weight_identity"] = verify_scoped_weights(
                        tts.model, identities["ru-stress"]["tensors"], values
                    )
                    free_runs = {}
                    for case in frozen["free_cases"]:
                        path = output / f"free-{state}-{case['name']}"
                        run = execute(case, path)
                        free_runs[case["name"]] = run
                        if state == "ru-unchanged" and case["name"] in case_map:
                            early.require_saved_equal(
                                path, controls["ru-stress", case["name"]]
                            )
                        record["free"].append(
                            {
                                "case": case,
                                "trace": runner.artifact(path / "trace.json"),
                                "frames": int(run["codes"].shape[0]),
                                "stop": run["receipt"]["stop"],
                                "listening": "not_assessed",
                            }
                        )
                        persist()
                    for index, context in enumerate(CONTEXTS):
                        path = output / f"forced-{state}-context{index}"
                        run = execute(
                            case_map[context["case"]],
                            path,
                            histories[context["history"], context["case"]],
                        )
                        record["forced"].append(
                            {
                                **context,
                                "trace": runner.artifact(path / "trace.json"),
                                "metrics": paired_metrics(
                                    run, donor_runs[index], eos, ids
                                ),
                            }
                        )
                        persist()
                    # Forced histories may not contaminate the next free request.
                    path = output / f"repeat-{state}-ru-no"
                    repeat = execute(case_map["ru-no"], path)
                    expected = free_runs["ru-no"]
                    import numpy as np
                    import torch

                    if (
                        repeat["inputs"] != expected["inputs"]
                        or not np.array_equal(repeat["codes"], expected["codes"])
                        or not np.array_equal(repeat["pcm"], expected["pcm"])
                        or any(
                            not torch.equal(a, b)
                            for a, b in zip(
                                repeat["logits"], expected["logits"], strict=True
                            )
                        )
                    ):
                        raise ValueError("post-forced free repeat differs")
                    record["free_repeat_exact"] = True
                    record["repeat_trace"] = runner.artifact(path / "trace.json")
                record["selected_restored_exact"] = intervention.restored
                legacy.verify_weight_state(pilot, configs["ru-stress"], identities)
            legacy.verify_weight_state(pilot, configs["base"], identities)
            record["restored"] = True
            persist()
        result["status"] = "pass"
    except TimeoutError as exc:
        result.update(status="partial_soft_deadline", error=str(exc))
    except BaseException as exc:
        result.update(status="failed", error=f"{type(exc).__name__}: {exc}")
        raise
    finally:
        pilot.restore_and_verify()
        result["base_restored"] = True
        result["hooks_restored"] = hook_inventory(tts.model) == hooks
        result["parameter_flags_restored"] = flags == [
            p.requires_grad for p in tts.model.parameters()
        ]
        if not result["hooks_restored"] or not result["parameter_flags_restored"]:
            result["status"] = "failed_restore"
        persist()
    return result
