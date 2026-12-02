"""Controlled early-layer follow-up using the qualified original Qwen generator.

Run only under the resource supervisor in a freshly authorized window. No
checkpoint writes, adaptive target selection or production defaults.
"""

from __future__ import annotations

import argparse
import importlib.util
import json
import site
import sys
import time
from pathlib import Path
from typing import Any

import numpy as np
import soundfile as sf
import torch as torch_module
from lora_beta_pilot import (
    InMemoryLoRABetaPilot,
    _load_merger,
    sha256_file,
    validate_resident_base_identity,
)
from research_qwen_causal import phase_patch, require_trajectory_equal
from research_qwen_interventions import ActivationPatch, ActivationTarget
from research_qwen_replay import MatchedHistory
from source_lab_identity import validate_model_dir_identity

torch: Any = torch_module


def load_runner() -> Any:
    path = Path(__file__).with_name("run-qwen-causal-stage1.py")
    spec = importlib.util.spec_from_file_location("causal_stage1", path)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def require_saved_equal(current: Path, previous: Path) -> None:
    """Compare complete trajectories, not full PCM against prefix PCM."""
    for name in ("complete-codes.npy", "pcm.npy"):
        a = np.load(current / name, allow_pickle=False)
        b = np.load(previous / name, allow_pickle=False)
        if not a.size or a.dtype != b.dtype or not np.array_equal(a, b):
            raise ValueError(f"saved trajectory differs: {name}")
    with (
        np.load(current / "scores.npz", allow_pickle=False) as a,
        np.load(previous / "scores.npz", allow_pickle=False) as b,
    ):
        for name in ("raw_logits", "effective_scores", "normalized_hidden"):
            if (
                not a[name].size
                or a[name].dtype != b[name].dtype
                or not np.array_equal(a[name], b[name])
            ):
                raise ValueError(f"saved scores differ: {name}")
    traces = [
        json.loads((p / "trace.json").read_text(encoding="utf-8"))
        for p in (current, previous)
    ]
    if not traces[0]["inputs"] or traces[0]["inputs"] != traces[1]["inputs"]:
        raise ValueError("saved decoder inputs differ")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--workspace", required=True, type=Path)
    parser.add_argument("--plan", required=True, type=Path)
    parser.add_argument("--output", required=True, type=Path)
    args = parser.parse_args()
    started = time.monotonic()
    if (
        sys.prefix == sys.base_prefix
        or site.ENABLE_USER_SITE
        or not sys.flags.ignore_environment
    ):
        raise RuntimeError("use locked research venv with -E -s")
    root = args.workspace.resolve(strict=True)
    output = args.output.resolve()
    if root / ".tmp" / "base-acceptance" not in output.parents:
        raise ValueError("output must be inside workspace .tmp/base-acceptance")
    output.mkdir(parents=True, exist_ok=False)
    runner = load_runner()
    plan = json.loads(args.plan.read_text(encoding="utf-8"))
    stage_dir = root / plan["stage1_directory"]
    history_dir = root / plan["history_directory"]
    manifest_path = root / plan["artifact_manifest"]
    for path, expected in (
        (stage_dir / "results.json", plan["stage1_results_sha256"]),
        (history_dir / "results.json", plan["history_results_sha256"]),
        (manifest_path, plan["artifact_manifest_sha256"]),
        (stage_dir / "model-identities.json", plan["model_identities_sha256"]),
    ):
        if sha256_file(path) != expected:
            raise ValueError(f"frozen evidence changed: {path}")
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    for entry in manifest["files"]:
        path = root / manifest["artifact_root"] / entry["path"]
        if (
            path.stat().st_size != entry["bytes"]
            or sha256_file(path) != entry["sha256"]
        ):
            raise ValueError(f"saved payload changed: {path}")
    previous = json.loads((stage_dir / "results.json").read_text(encoding="utf-8"))
    history_result = json.loads(
        (history_dir / "results.json").read_text(encoding="utf-8")
    )
    if not (
        previous.get("baseline_after_all_interventions_exact")
        and history_result.get("baseline_after_restore_exact")
        and history_result.get("base_restored")
    ):
        raise ValueError("previous qualifications/restoration must pass")
    original_path = Path(previous["plan"]["path"])
    if sha256_file(original_path) != previous["plan"]["sha256"]:
        raise ValueError("original plan changed")
    original = json.loads(original_path.read_text(encoding="utf-8"))
    cases = [c for c in original["discovery_cases"] if c["name"] in plan["cases"]]
    if [c["name"] for c in cases] != plan["cases"]:
        raise ValueError("frozen case order differs")
    identities = json.loads(
        (stage_dir / "model-identities.json").read_text(encoding="utf-8")
    )
    result: dict[str, Any] = {
        "status": "running",
        "scope": plan["scope"],
        "plan": runner.artifact(args.plan),
        "scripts": [
            runner.artifact(Path(__file__)),
            runner.artifact(Path(__file__).with_name("research_qwen_causal.py")),
        ],
        "previous_results": [
            runner.artifact(p / "results.json") for p in (stage_dir, history_dir)
        ],
        "reference_text": previous["reference_text"],
        "listening": "not_assessed",
        "screen": [],
        "patches": [],
    }
    pilot = None
    try:
        base_manifest = output / "base-identity.json"
        runner.write_json(base_manifest, identities["base"])
        identity = validate_model_dir_identity(
            Path(identities["base"]["model_dir"]), identity_manifest=base_manifest
        )
        provenance = dict(previous["adapter_provenance"])
        adapter = root / original["adapter_dir"] / "adapter.safetensors"
        if sha256_file(adapter) != provenance["adapter_sha256"]:
            raise ValueError("adapter identity differs")
        provenance["pairs"] = _load_merger()._pair_lora_tensors(
            adapter, provenance["lora_pair_count"]
        )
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
        reference = root / original["reference"]
        if sha256_file(reference) != original["reference_sha256"]:
            raise ValueError("reference WAV differs")
        audio, rate = sf.read(reference, dtype="float32")
        prompt = tts.create_voice_clone_prompt(
            ref_audio=(audio, rate),
            ref_text=previous["reference_text"],
            x_vector_only_mode=False,
        )
        generation = original["generation"]
        baseline = runner.trajectory(
            tts, prompt, cases[0], generation, output / "base-before", observed=True
        )
        require_saved_equal(output / "base-before", stage_dir / "qualification-on")
        result["restart_baseline_exact"] = True
        histories = {}
        for case in cases:
            name = case["name"]
            values = np.load(
                history_dir / f"free-ru-stress-{name}" / "complete-codes.npy",
                allow_pickle=False,
            )
            if values.shape != (plan["frames"][name], 16):
                raise ValueError("expected full RU history length differs")
            histories[name] = MatchedHistory(values)
        targets = [ActivationTarget(i, "residual") for i in plan["residual_layers"]]
        targets += [ActivationTarget(0, "residual_input")]
        targets += [
            ActivationTarget(plan["branch_layer"], c) for c in plan["branch_sites"]
        ]
        phase_target = ActivationTarget(**plan["phase_site"])
        screens = {}
        # Include the exact final-head reconstruction without intervening there.
        observed_targets = targets + [ActivationTarget(27, "residual")]
        for state in plan["states"]:
            runner.apply_state(state, pilot, identities)
            for case in cases:
                name = case["name"]
                dest = output / f"screen-{state}-{name}"
                run = runner.trajectory(
                    tts,
                    prompt,
                    case,
                    generation,
                    dest,
                    history=histories[name],
                    targets=observed_targets,
                )
                screens[state, name] = run
                if state == "ru-stress":
                    require_saved_equal(dest, history_dir / f"free-ru-stress-{name}")
                    if run["inputs"] != screens["base", name]["inputs"]:
                        raise ValueError("same-history weight-state inputs differ")
                arrays = {
                    f"l{target.layer}_{target.component}_call{call}": value.contiguous()
                    .view(torch.uint8)
                    .numpy()
                    for target, calls in run["patches"].items()
                    for call, value in calls.items()
                }
                donor_path = dest / "full-donors.npz"
                np.savez_compressed(donor_path, **arrays)
                result["screen"].append(
                    {
                        "state": state,
                        "case": name,
                        "history": histories[name].summary(),
                        "metrics": run["receipt"]["metrics"],
                        "donors": runner.artifact(donor_path),
                    }
                )
        result["own_full_ru_histories_exact"] = True
        runner.write_json(output / "results.json", result)

        def patch_run(
            source: str,
            recipient: str,
            case: dict,
            target: Any,
            phase: str,
            kind: str,
            runs: dict,
            history: Any,
            label: str,
        ) -> bool:
            if time.monotonic() - started >= plan["limits"]["soft_stop_seconds"]:
                result["soft_deadline_reached"] = True
                return False
            name = case["name"]
            base = runs[recipient, name]
            patches, audit = phase_patch(
                base["patches"][target],
                runs[source, name]["patches"][target],
                phase=phase,
                kind=kind,
                seed=plan["random_seed"] + target.layer * 100,
            )
            intervention = ActivationPatch(tts.model.talker, {target: patches})
            destination = output / (
                f"{label}-{source}-to-{recipient}-{name}-l{target.layer}"
                f"-{target.component}-{phase}-{kind}"
            )
            run = runner.trajectory(
                tts,
                prompt,
                case,
                generation,
                destination,
                history=history,
                intervention=intervention,
            )
            if base["inputs"] != run["inputs"]:
                raise ValueError("patch changed decoder conditioning")
            negative = target.layer == 0 and target.component == "residual_input"
            if kind == "self" or negative:
                require_trajectory_equal(base, run)
                if any(
                    not torch.equal(a, b)
                    for a, b in zip(base["effective"], run["effective"], strict=True)
                ):
                    raise ValueError("control effective scores changed")
            if negative and any(
                n["donor_delta_l2"] != 0 for n in audit["norms"].values()
            ):
                raise ValueError("layer0 input negative-control donor differs")
            before, after = (
                base["receipt"]["metrics"][-1],
                run["receipt"]["metrics"][-1],
            )
            result["patches"].append(
                {
                    "source": source,
                    "recipient": recipient,
                    "case": name,
                    "layer": target.layer,
                    "component": target.component,
                    "label": label,
                    "before": before,
                    "after": after,
                    "margin_change": after["raw_eos_margin"] - before["raw_eos_margin"],
                    "control_exact": kind == "self" or negative,
                    "trace": runner.artifact(destination / "trace.json"),
                    **audit,
                }
            )
            runner.write_json(output / "results.json", result)
            return True

        for source, recipient in plan["directions"]:
            runner.apply_state(recipient, pilot, identities)
            for case in cases:
                for target in targets:
                    for kind in plan["controls"]:
                        if not patch_run(
                            source,
                            recipient,
                            case,
                            target,
                            "all",
                            kind,
                            screens,
                            histories[case["name"]],
                            "early",
                        ):
                            break
                for phase in plan["phases"]:
                    for kind in plan["controls"]:
                        if not patch_run(
                            source,
                            recipient,
                            case,
                            phase_target,
                            phase,
                            kind,
                            screens,
                            histories[case["name"]],
                            "phase",
                        ):
                            break
        if not result.get("soft_deadline_reached"):
            late_history = MatchedHistory(baseline["codes"])
            late = {}
            for state in plan["states"]:
                runner.apply_state(state, pilot, identities)
                late[state, cases[0]["name"]] = runner.trajectory(
                    tts,
                    prompt,
                    cases[0],
                    generation,
                    output / f"late-{state}",
                    history=late_history,
                    targets=[phase_target],
                )
            for source, recipient in plan["directions"]:
                runner.apply_state(recipient, pilot, identities)
                for kind in plan["controls"]:
                    if not patch_run(
                        source,
                        recipient,
                        cases[0],
                        phase_target,
                        "all",
                        kind,
                        late,
                        late_history,
                        "late",
                    ):
                        break
        pilot.restore_and_verify()
        after = runner.trajectory(
            tts, prompt, cases[0], generation, output / "base-after", observed=True
        )
        require_trajectory_equal(baseline, after)
        require_saved_equal(output / "base-after", output / "base-before")
        result["baseline_after_restore_exact"] = True
        result["status"] = (
            "partial_soft_deadline"
            if result.get("soft_deadline_reached")
            else "completed_controlled_early_layer_campaign"
        )
        if result["status"].startswith("completed"):
            if len(result["patches"]) != plan["patch_counts"]["total"]:
                raise ValueError("completed patch count differs from frozen plan")
    except BaseException as exc:
        result["status"] = "failed"
        result["error"] = f"{type(exc).__name__}: {exc}"
        raise
    finally:
        try:
            if pilot is not None:
                pilot.restore_and_verify()
                result["base_restored"] = True
        finally:
            result["elapsed_seconds"] = time.monotonic() - started
            runner.write_json(output / "results.json", result)


if __name__ == "__main__":
    main()
