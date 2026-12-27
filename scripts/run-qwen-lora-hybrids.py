"""Run the frozen early/late LoRA split with the qualified Qwen generator.

Research only: one resident model, scoped weight changes, fresh generation
caches, no checkpoints. Launch under run-source-lab-window.py after approval.
Free trajectories precede forced-history diagnostics, irrespective of whether
the hybrids reduce EOS on a forced history. Speech quality remains unassessed.
"""

from __future__ import annotations

import argparse
import importlib.util
import json
import re
import site
import sys
import time
from collections.abc import Callable, Iterable
from pathlib import Path
from typing import Any

STATES = ("base", "ru-stress", "hybrid-a", "hybrid-b")
ACTIVE_TARGETS = {"base": 0, "ru-stress": 196, "hybrid-a": 175, "hybrid-b": 21}
CASES = {"ru-no": ("Нет.", 64, 3), "ru-ladno": ("Ладно.", 2027, 2)}
MODULES = {
    "self_attn.q_proj",
    "self_attn.k_proj",
    "self_attn.v_proj",
    "self_attn.o_proj",
    "mlp.gate_proj",
    "mlp.up_proj",
    "mlp.down_proj",
}


def load_script(name: str) -> Any:
    path = Path(__file__).with_name(name)
    spec = importlib.util.spec_from_file_location(path.stem.replace("-", "_"), path)
    if spec is None or spec.loader is None:
        raise RuntimeError(f"cannot load research helper: {path}")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def target_groups(keys: Iterable[str]) -> dict[str, list[str]]:
    """Require the complete seven-projection, 28-layer adapter inventory."""
    names = list(keys)
    if len(names) != 196 or len(set(names)) != 196:
        raise ValueError("expected 196 unique LoRA targets")
    expected = {
        f"talker.model.layers.{layer}.{module}.weight"
        for layer in range(28)
        for module in MODULES
    }
    if set(names) != expected:
        raise ValueError("LoRA inventory differs from the frozen 28 x 7 targets")
    early = sorted(name for name in names if int(name.split(".")[3]) < 3)
    late = sorted(set(names) - set(early))
    return {"early": early, "late": late}


def configurations(keys: Iterable[str]) -> dict[str, dict[str, Any]]:
    groups = target_groups(keys)
    return {
        state: {
            "default": 0.0,
            "layer_strengths": {
                layer: float(
                    state == "ru-stress"
                    or (state == "hybrid-a" and layer >= 3)
                    or (state == "hybrid-b" and layer < 3)
                )
                for layer in range(28)
            },
            "active_target_count": ACTIVE_TARGETS[state],
            "inactive_target_count": 196 - ACTIVE_TARGETS[state],
            "groups": groups,
        }
        for state in STATES
    }


def validate_plan(plan: dict[str, Any], original: dict[str, Any]) -> list[dict]:
    """Fail closed on a changed discovery set, split, sampler, or resource cap."""
    if plan["states"] != list(STATES) or plan["cases"] != list(CASES):
        raise ValueError("frozen configuration/case order differs")
    if plan["active_targets"] != ACTIVE_TARGETS:
        raise ValueError("frozen active target counts differ")
    if plan.get("case_seeds", {k: v[1] for k, v in CASES.items()}) != {
        k: v[1] for k, v in CASES.items()
    } or plan.get("base_frames", {"ru-no": 11, "ru-ladno": 12}) != {
        "ru-no": 11, "ru-ladno": 12
    }:
        raise ValueError("frozen seed/Base history metadata differs")
    if plan["frames"] != {name: value[2] for name, value in CASES.items()}:
        raise ValueError("RU histories must contain 3/2 full codec frames")
    cases = [c for c in original["discovery_cases"] if c["name"] in CASES]
    if [c["name"] for c in cases] != list(CASES):
        raise ValueError("original case order differs")
    for case in cases:
        text, seed, _ = CASES[case["name"]]
        if (
            case["text"] != text
            or case["seed"] != seed
            or case["language"] != "Russian"
            or case["max_new_tokens"] != 128
        ):
            raise ValueError("frozen text/seed/language/generation limit differs")
    expected_generation = {
        "do_sample": True,
        "top_k": 50,
        "top_p": 1.0,
        "temperature": 0.9,
        "subtalker_dosample": True,
        "subtalker_top_k": 50,
        "subtalker_top_p": 1.0,
        "subtalker_temperature": 0.9,
        "repetition_penalty": 1.05,
    }
    if original["generation"] != expected_generation:
        raise ValueError("frozen original sampler differs")
    limits = plan["limits"]
    if not 0 < limits["soft_stop_seconds"] < limits["seconds"] <= 1800:
        raise ValueError("invalid shared deadline")
    if limits["gpu"] != "CMP 50HX" or limits["resident_model_processes"] != 1:
        raise ValueError("one CMP 50HX model process required")
    for key, cap in (("max_vram_bytes", 18 * 1024**3), ("max_output_bytes", 1024**3)):
        if not 0 < limits[key] <= cap:
            raise ValueError(f"invalid resource limit: {key}")
    if limits["min_free_disk_bytes"] < 2 * 1024**3:
        raise ValueError("at least 2 GiB free disk required")
    if limits["min_commit_headroom_bytes"] < 8 * 1024**3:
        raise ValueError("at least 8 GiB Windows commit headroom required")
    return cases


def trajectory_schedule(cases: list[dict]) -> list[tuple[str, str, dict, str | None]]:
    """Schedule all eight free WAVs before any forced-history diagnostic."""
    free: list[tuple[str, str, dict, str | None]] = [
        ("free", state, case, None) for state in STATES for case in cases
    ]
    forced: list[tuple[str, str, dict, str | None]] = [
        ("forced", state, case, source)
        for state in STATES
        for case in cases
        for source in ("base", "ru-stress")
    ]
    return free + forced


def in_configuration(pilot: Any, config: dict, operation: Callable[[dict], Any]) -> Any:
    """Restore Base even if the scoped generation or evidence validation fails."""
    kwargs = {
        "default": config["default"], "layer_strengths": config["layer_strengths"]
    }
    if config.get("target_strengths"):
        kwargs["target_strengths"] = config["target_strengths"]
    with pilot.selective(**kwargs) as applied:
        return operation(applied)


def completion_status(result: dict[str, Any]) -> str:
    if result.get("soft_deadline_reached"):
        return "partial_soft_deadline"
    if ("gradient_qualification" in result
            and result["gradient_qualification"].get("status") != "pass"):
        return "incomplete_gradient_qualification"
    if ("targeted_interventions" in result
            and result["targeted_interventions"].get("status") != "pass"):
        return "incomplete_targeted_interventions"
    if "codebooks" in result and result["codebooks"].get("status") != "pass":
        return "incomplete_codebook_diagnostics"
    if ("codebook_followup" in result
            and result["codebook_followup"].get("status") != "pass"):
        return "incomplete_codebook_followup"
    if ("codebook_dynamic" in result
            and result["codebook_dynamic"].get("status") != "pass"):
        return "incomplete_dynamic_comparison"
    if "adaptive_beta" in result and result["adaptive_beta"].get("status") not in {
        "screen_complete", "qualified_partial",
    }:
        return "incomplete_adaptive_beta_screen"
    if "adaptive_beta_replay" in result and (
        result["adaptive_beta_replay"].get("status") != "matched_complete"
        or result.get("baseline_before_adaptive_exact") is not True
    ):
        return "incomplete_adaptive_beta_replay"
    if "adaptive_beta_quality" in result:
        quality = result["adaptive_beta_quality"]
        quality_status = quality.get("status")
        if (
            quality_status not in {"quality_complete", "quality_partial"}
            or (
                quality.get("stage") in ("shortlist", "contrast", "policy")
                and quality_status != "quality_complete"
            )
            or result.get("baseline_before_adaptive_exact") is not True
        ):
            return "incomplete_adaptive_beta_quality"
    counts = result.get("expected_counts", {"free": 8, "forced": 16})
    if (
        not counts
        or any(len(result.get(phase, [])) != count for phase, count in counts.items())
        or not result.get("baseline_after_restore_exact")
        or not result.get("base_restored")
    ):
        return "incomplete_hybrid_lora_campaign"
    return "completed_hybrid_lora_campaign_not_speech_acceptance"


def verify_weight_state(
    pilot: Any, config: dict, identities: dict,
    *, target_digests: dict[str, str] | None = None,
) -> dict[str, int]:
    """Bind every resident tensor to its exact materialized weight state.

    Hash bounded CPU chunks, never a second monolithic checkpoint or full
    resident state copy. Non-target weights must always retain Base identity.
    """
    from source_lab_identity import resident_tensor_identity

    base = identities["base"]["tensors"]
    ru = identities["ru-stress"]["tensors"]
    if set(pilot._state) != set(base) or set(ru) != set(base):
        raise ValueError("resident/checkpoint tensor inventory differs")
    selected = 0
    fractional = 0
    for key, tensor in pilot._state.items():
        beta = 0.0
        if key in pilot._originals:
            beta = config.get("target_strengths", {}).get(
                key, config["layer_strengths"].get(
                    int(key.split(".")[3]), config["default"]
                )
            )
        expected = ru[key] if beta == 1.0 else base[key]
        if beta not in (0.0, 1.0):
            # One CPU matrix at a time; no monolithic checkpoint mapping.
            with pilot._torch.inference_mode():
                b, a = pilot._factors[key]
                original = pilot._originals[key]
                merged = (original.float() + (
                    (b @ a) * float(pilot.provenance["scale"])
                ) * beta).to(original.dtype)
                expected = resident_tensor_identity(merged)
                del merged
            fractional += 1
        actual = resident_tensor_identity(tensor)
        if actual != expected:
            raise ValueError(f"resident hybrid tensor identity differs: {key}")
        if target_digests is not None and key in pilot._originals:
            target_digests[key] = actual["sha256"]
        selected += int(beta != 0.0)
    if selected != config["active_target_count"]:
        raise ValueError("actual selected target count differs")
    result = {
        "selected_targets_exact": selected,
        "base_targets_exact": 196 - selected,
        "non_targets_exact": len(base) - 196,
    }
    if fractional:
        result["fractional_targets_exact"] = fractional
    return result


def validate_evidence(plan: dict, root: Path, sha256_file: Callable) -> tuple:
    """Rehash historical evidence and follow its frozen original plan."""
    stage = root / plan["stage1_directory"]
    history = root / plan["history_directory"]
    manifest_path = root / plan["artifact_manifest"]
    for path, expected in (
        (stage / "results.json", plan["stage1_results_sha256"]),
        (history / "results.json", plan["history_results_sha256"]),
        (manifest_path, plan["artifact_manifest_sha256"]),
        (stage / "model-identities.json", plan["model_identities_sha256"]),
    ):
        if not re.fullmatch(r"[0-9a-f]{64}", expected) or sha256_file(path) != expected:
            raise ValueError(f"frozen evidence changed: {path}")
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    if not manifest["files"]:
        raise ValueError("empty historical artifact manifest")
    for entry in manifest["files"]:
        path = root / manifest["artifact_root"] / entry["path"]
        if (
            path.stat().st_size != entry["bytes"]
            or sha256_file(path) != entry["sha256"]
        ):
            raise ValueError(f"historical payload changed: {path}")
    previous = json.loads((stage / "results.json").read_text(encoding="utf-8"))
    historical = json.loads((history / "results.json").read_text(encoding="utf-8"))
    if not (
        previous.get("baseline_after_all_interventions_exact")
        and historical.get("baseline_after_restore_exact")
        and historical.get("base_restored")
    ):
        raise ValueError("previous qualifications/restoration must pass")
    original_path = Path(previous["plan"]["path"])
    if sha256_file(original_path) != previous["plan"]["sha256"]:
        raise ValueError("original plan changed")
    original = json.loads(original_path.read_text(encoding="utf-8"))
    identities = json.loads(
        (stage / "model-identities.json").read_text(encoding="utf-8")
    )
    return stage, history, previous, original, identities


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--workspace", required=True, type=Path)
    parser.add_argument("--plan", required=True, type=Path)
    parser.add_argument("--output", required=True, type=Path)
    args = parser.parse_args()
    if (
        sys.prefix == sys.base_prefix
        or site.ENABLE_USER_SITE
        or not sys.flags.ignore_environment
    ):
        raise RuntimeError("use locked isolated research venv with -E -s")
    root = args.workspace.resolve(strict=True)
    output = args.output.resolve()
    if root / ".tmp" / "base-acceptance" not in output.parents:
        raise ValueError("output must be inside workspace .tmp/base-acceptance")
    output.mkdir(parents=True, exist_ok=False)

    import numpy as np
    import soundfile as sf
    import torch as torch_module
    from lora_beta_pilot import (
        InMemoryLoRABetaPilot,
        _load_merger,
        sha256_file,
        validate_resident_base_identity,
    )
    from research_qwen_replay import MatchedHistory
    from source_lab_identity import validate_model_dir_identity

    torch: Any = torch_module
    early = load_script("run-qwen-causal-early.py")
    runner = early.load_runner()
    started = time.monotonic()
    plan = json.loads(args.plan.read_text(encoding="utf-8"))
    result: dict[str, Any] = {
        "status": "running",
        "scope": plan["scope"],
        "plan": runner.artifact(args.plan),
        "free": [],
        "forced": [],
        "development": [],
        "weight_checks": [],
        "listening": "not_assessed",
        "checkpoint_writes": False,
        "release_status": "blocked",
        "scripts": [
            runner.artifact(Path(__file__).with_name(name))
            for name in (
                "run-qwen-lora-hybrids.py",
                "run-qwen-causal-early.py",
                "run-qwen-causal-stage1.py",
                "research_qwen_causal.py",
                "research_qwen_replay.py",
                "research_qwen_eos.py",
                "lora_beta_pilot.py",
                "source_lab_identity.py",
            )
        ],
    }
    pilot = None
    try:
        stage, history_dir, previous, original, identities = validate_evidence(
            plan, root, sha256_file
        )
        helper_name = {
            "selective-refinement-v1": "qwen_lora_refinement.py",
            "attention-localization-v1": "qwen_attention_localization.py",
            "targeted-interventions-v1": "qwen_targeted_interventions.py",
            "all-codebooks-v1": "qwen_codebook_campaign.py",
            "all-codebooks-followup-v1": "qwen_codebook_candidate.py",
            "all-codebooks-dynamic-v1": "qwen_codebook_dynamic.py",
            "adaptive-global-beta-v1": "qwen_adaptive_beta.py",
            "adaptive-global-beta-quality-v1": "qwen_adaptive_beta_quality.py",
            "adaptive-global-beta-replay-v1": "qwen_adaptive_beta_replay.py",
        }.get(plan.get("campaign"))
        refinement = load_script(helper_name) if helper_name else None
        cases = (
            refinement.validate_plan(plan, original, sys.modules[__name__])
            if refinement else validate_plan(plan, original)
        )
        if refinement:
            assert helper_name is not None
            result["scripts"].append(runner.artifact(
                Path(__file__).with_name(helper_name)
            ))
            result["development_manifest"] = runner.artifact(
                Path(__file__).parents[1] / plan["development_manifest"]
            )
        paired_controls = {}
        codebook_result = {
            "all-codebooks-v1": "codebooks",
            "all-codebooks-followup-v1": "codebook_followup",
            "all-codebooks-dynamic-v1": "codebook_dynamic",
            "adaptive-global-beta-v1": "adaptive_beta",
            "adaptive-global-beta-quality-v1": "adaptive_beta_quality",
            "adaptive-global-beta-replay-v1": "adaptive_beta_replay",
        }.get(plan.get("campaign"))
        adaptive = codebook_result in {
            "adaptive_beta", "adaptive_beta_quality", "adaptive_beta_replay",
        }
        if codebook_result:
            result[codebook_result] = {"status": "not_run"}
        if codebook_result and not adaptive:
            result["scripts"].extend(
                runner.artifact(Path(__file__).with_name(name)) for name in (
                    "research_qwen_gradients.py", "qwen_predictor_probe.py",
                    "qwen_gradient_qualification.py", "qwen_lora_refinement.py",
                )
            )
            if codebook_result == "codebook_followup":
                result["scripts"].extend(
                    runner.artifact(Path(__file__).with_name(name)) for name in (
                        "qwen_codebook_campaign.py", "qwen_targeted_interventions.py",
                        "research_qwen_interventions.py",
                    )
                )
            if codebook_result == "codebook_dynamic":
                result["scripts"].extend(
                    runner.artifact(Path(__file__).with_name(name)) for name in (
                        "qwen_codebook_candidate.py", "qwen_codebook_campaign.py",
                    )
                )
        if adaptive:
            dependencies = ["qwen_beta_search.py"]
            if codebook_result in {"adaptive_beta_quality", "adaptive_beta_replay"}:
                dependencies.append("qwen_adaptive_beta.py")
            if codebook_result == "adaptive_beta_replay":
                dependencies.append("qwen_adaptive_beta_quality.py")
            result["scripts"].extend(
                runner.artifact(Path(__file__).with_name(name))
                for name in dependencies
            )
        if plan.get("campaign") == "attention-localization-v1":
            assert refinement is not None
            paired_controls = refinement.verify_controls(plan, root, sha256_file)
            result["reused_beta_controls"] = paired_controls
            result["gradient_qualification"] = {"status": "not_run"}
            result["scripts"].extend(
                runner.artifact(Path(__file__).with_name(name)) for name in (
                    "qwen_lora_refinement.py", "research_qwen_gradients.py",
                    "qwen_gradient_qualification.py",
                )
            )
        if plan.get("campaign") == "targeted-interventions-v1":
            result["targeted_interventions"] = {"status": "not_run"}
            result["scripts"].extend(
                runner.artifact(Path(__file__).with_name(name)) for name in (
                    "research_qwen_interventions.py", "research_qwen_gradients.py",
                    "qwen_gradient_qualification.py",
                )
            )
        base_manifest = output / "base-identity.json"
        runner.write_json(base_manifest, identities["base"])
        identity = validate_model_dir_identity(
            Path(identities["base"]["model_dir"]), identity_manifest=base_manifest
        )
        adapter = root / original["adapter_dir"] / "adapter.safetensors"
        provenance = dict(previous["adapter_provenance"])
        if sha256_file(adapter) != provenance["adapter_sha256"]:
            raise ValueError("adapter identity differs")
        provenance["pairs"] = _load_merger()._pair_lora_tensors(
            adapter, provenance["lora_pair_count"]
        )
        reference = root / original["reference"]
        if sha256_file(reference) != original["reference_sha256"]:
            raise ValueError("reference WAV differs")
        if not previous["reference_text"].endswith("\n"):
            raise ValueError("historical reference text lost its terminal LF")
        if adaptive:
            assert refinement is not None
            refinement.validate_transcript(plan, previous["reference_text"])
        result["reference"] = runner.artifact(reference)
        result["reference_text"] = previous["reference_text"]
        result["previous_results"] = [
            runner.artifact(p / "results.json") for p in (stage, history_dir)
        ]
        controls = {
            ("base", "ru-no"): stage / "qualification-on",
            ("base", "ru-ladno"): stage / "ru-ladno-base-free",
            **{
                ("ru-stress", c["name"]): history_dir / f"free-ru-stress-{c['name']}"
                for c in cases
            },
        }
        histories = {}
        for (source, name), directory in controls.items():
            values = np.load(directory / "complete-codes.npy", allow_pickle=False)
            expected_frames = (
                CASES[name][2]
                if source == "ru-stress"
                else {"ru-no": 11, "ru-ladno": 12}[name]
            )
            if values.shape != (expected_frames, 16):
                raise ValueError("full historical codec history shape differs")
            histories[source, name] = MatchedHistory(values)
        result["history_inputs"] = {
            f"{source}/{name}": runner.artifact(path / "complete-codes.npy")
            for (source, name), path in controls.items()
        }
        if torch.cuda.get_device_name(0) != "NVIDIA CMP 50HX":
            raise ValueError("CMP 50HX required")
        from qwen_tts import Qwen3TTSModel

        tts = Qwen3TTSModel.from_pretrained(
            identities["base"]["model_dir"],
            device_map="cuda:0",
            dtype=torch.bfloat16,
            local_files_only=True,
            low_cpu_mem_usage=True,
            offload_state_dict=True,
        )
        pilot = InMemoryLoRABetaPilot(tts.model, adapter, provenance)
        result["resident_base"] = validate_resident_base_identity(pilot, identity)
        configs = configurations(pilot._originals)
        if refinement:
            configs.update(refinement.configurations(
                pilot._originals, configs["base"]["groups"]
            ))
            result["expected_counts"] = refinement.EXPECTED_COUNTS
        result["configurations"] = configs
        result["initial_state"] = verify_weight_state(
            pilot, configs["base"], identities
        )
        audio, rate = sf.read(reference, dtype="float32")
        prompt = tts.create_voice_clone_prompt(
            ref_audio=(audio, rate),
            ref_text=previous["reference_text"],
            x_vector_only_mode=False,
        )
        if adaptive:
            before = output / "base-before"
            runner.trajectory(
                tts, prompt, cases[0], original["generation"], before, observed=True
            )
            early.require_saved_equal(before, controls["base", "ru-no"])
            result["baseline_before_adaptive_exact"] = True
            runner.write_json(output / "results.json", result)
        schedule = (
            refinement.trajectory_schedule(cases, plan["development_cases"])
            if refinement else trajectory_schedule(cases)
        )
        phases = ("free", "development") if refinement else ("free", "forced")
        for phase in phases:
            states = list(dict.fromkeys(s[1] for s in schedule if s[0] == phase))
            for state in states:
                if time.monotonic() - started >= plan["limits"]["soft_stop_seconds"]:
                    result["soft_deadline_reached"] = True
                    break

                def execute(
                    applied: dict, phase: str = phase, state: str = state
                ) -> None:
                    check = verify_weight_state(pilot, configs[state], identities)
                    result["weight_checks"].append(
                        {"phase": phase, "state": state, "applied": applied, **check}
                    )
                    for kind, current, case, source in schedule:
                        if kind != phase or current != state:
                            continue
                        if (
                            time.monotonic() - started
                            >= plan["limits"]["soft_stop_seconds"]
                        ):
                            result["soft_deadline_reached"] = True
                            break
                        name = case["name"]
                        destination = output / f"{phase}-{state}-{name}"
                        if source:
                            destination = (
                                output / f"forced-{state}-{name}-history-{source}"
                            )
                        run = runner.trajectory(
                            tts,
                            prompt,
                            case,
                            original["generation"],
                            destination,
                            observed=True,
                            history=histories[source, name] if source else None,
                        )
                        if not source and state in ("base", "ru-stress"):
                            early.require_saved_equal(
                                destination, controls[state, name]
                            )
                        if paired_controls and phase == "development":
                            prefill = paired_controls[name]["prefill_inputs"]
                            if run["inputs"][0] != prefill:
                                raise ValueError("D/beta prefill conditioning differs")
                        if source == state:
                            early.require_saved_equal(
                                destination, controls[state, name]
                            )
                        if source:
                            expected_inputs = json.loads(
                                (controls[source, name] / "trace.json").read_text(
                                    encoding="utf-8"
                                )
                            )["inputs"]
                            if run["inputs"] != expected_inputs:
                                raise ValueError(
                                    "forced-history decoder conditioning differs"
                                )
                        metrics = []
                        eos = tts.model.talker.config.codec_eos_token_id
                        vocab = tts.model.talker.config.code_predictor_config.vocab_size
                        for row, scores in zip(
                            run["receipt"]["metrics"], run["effective"], strict=True
                        ):
                            best = int(scores[:vocab].argmax())
                            effective_margin = float(scores[eos] - scores[best])
                            metrics.append(
                                {
                                    **row,
                                    "best_continuation_logit": row["raw_eos_logit"]
                                    - row["raw_eos_margin"],
                                    "effective_best_continuation_id": best,
                                    "effective_eos_margin": effective_margin
                                    if abs(effective_margin) != float("inf")
                                    else None,
                                    "effective_eos_suppressed": bool(
                                        torch.isneginf(scores[eos])
                                    ),
                                }
                            )
                        result[phase].append(
                            {
                                "state": state,
                                "case": name,
                                "seed": case["seed"],
                                "history_source": source,
                                "code_shape": list(run["codes"].shape),
                                "stop": run["receipt"]["stop"],
                                "metrics": metrics,
                                "listening": "not_assessed",
                                "trace": runner.artifact(destination / "trace.json"),
                                "artifacts": run["receipt"]["artifacts"],
                            }
                        )
                        runner.write_json(output / "results.json", result)

                in_configuration(pilot, configs[state], execute)
                verify_weight_state(pilot, configs["base"], identities)
                if result.get("soft_deadline_reached"):
                    break
            if result.get("soft_deadline_reached"):
                break
        pilot.restore_and_verify()
        result["base_restored"] = True
        if codebook_result:
            assert refinement is not None
            result[codebook_result] = refinement.run_campaign(
                root=root, tts=tts, pilot=pilot, runner=runner, early=early,
                legacy=sys.modules[__name__], prompt=prompt, cases=cases,
                generation=original["generation"], histories=histories,
                controls=controls, configs=configs, identities=identities,
                plan=plan, output=output / codebook_result,
                deadline=started + plan["limits"]["soft_stop_seconds"],
            )
            runner.write_json(output / "results.json", result)
        if plan.get("campaign") == "targeted-interventions-v1":
            assert refinement is not None
            result["targeted_interventions"] = refinement.run_interventions(
                tts=tts, pilot=pilot, runner=runner, legacy=sys.modules[__name__],
                prompt=prompt, cases=cases, generation=original["generation"],
                histories=histories, controls=controls, configs=configs,
                identities=identities, plan=plan, output=output / "targeted",
                deadline=started + plan["limits"]["soft_stop_seconds"],
            )
            runner.write_json(output / "results.json", result)
        if "gradient_qualification" in plan and not result.get("soft_deadline_reached"):
            from qwen_gradient_qualification import run_qualification

            result["gradient_qualification"] = run_qualification(
                tts=tts, pilot=pilot, runner=runner, legacy=sys.modules[__name__],
                prompt=prompt, cases=cases, generation=original["generation"],
                histories=histories, controls=controls, configs=configs,
                identities=identities, plan=plan["gradient_qualification"],
                output=output / "gradient", deadline=(
                    started + plan["limits"]["soft_stop_seconds"]
                ),
            )
            runner.write_json(output / "results.json", result)
        # Reserved soft/hard-deadline gap is for restoration and this control.
        after = output / "base-after"
        runner.trajectory(
            tts, prompt, cases[0], original["generation"], after, observed=True
        )
        early.require_saved_equal(after, controls["base", "ru-no"])
        result["baseline_after_restore_exact"] = True
        result["final_state"] = verify_weight_state(pilot, configs["base"], identities)
        result["status"] = completion_status(result)
    except BaseException as exc:
        result["status"] = "failed"
        result["error"] = f"{type(exc).__name__}: {exc}"
        raise
    finally:
        try:
            if pilot is not None:
                try:
                    pilot.restore_and_verify()
                    result["base_restored"] = True
                except BaseException as exc:
                    result["status"] = "failed_restore"
                    result["base_restored"] = False
                    result["restore_error"] = f"{type(exc).__name__}: {exc}"
                    raise
        finally:
            result["elapsed_seconds"] = time.monotonic() - started
            runner.write_json(output / "results.json", result)
    if not result["status"].startswith("completed"):
        raise SystemExit(2)


if __name__ == "__main__":
    main()
