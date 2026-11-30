"""Bounded history-mediation follow-up, inside the original authorized deadline.

Reuse the stage-1 generator/observers. No second inference loop or checkpoint
write. Compare healthy and model-generated first-two-frame histories, then
split the earliest coarse residual effect at its input/Attention/MLP sites.
"""

from __future__ import annotations

import argparse
import importlib.util
import json
import site
import sys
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
from research_qwen_causal import require_trajectory_equal
from research_qwen_interventions import ActivationPatch, ActivationTarget
from research_qwen_replay import MatchedHistory
from source_lab_identity import validate_model_dir_identity

torch: Any = torch_module


def stage1_module() -> Any:
    path = Path(__file__).with_name("run-qwen-causal-stage1.py")
    spec = importlib.util.spec_from_file_location("causal_stage1", path)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--workspace", type=Path, required=True)
    parser.add_argument("--plan", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    if (
        sys.prefix == sys.base_prefix
        or site.ENABLE_USER_SITE
        or not sys.flags.ignore_environment
    ):
        raise RuntimeError("use the locked research venv with -E -s")
    root = args.workspace.resolve(strict=True)
    output = args.output.resolve()
    if root / ".tmp" / "base-acceptance" not in output.parents:
        raise ValueError("output must be in workspace .tmp/base-acceptance")
    output.mkdir(parents=True, exist_ok=False)
    runner = stage1_module()
    plan = json.loads(args.plan.read_text(encoding="utf-8"))
    previous_dir = root / plan["stage1_directory"]
    previous = json.loads((previous_dir / "results.json").read_text(encoding="utf-8"))
    if previous[
        "status"
    ] != "completed_scoped_research_not_speech_acceptance" or not previous.get(
        "baseline_after_all_interventions_exact"
    ):
        raise ValueError("stage1 qualification and final restored baseline must pass")
    identities_file = previous_dir / "model-identities.json"
    if sha256_file(identities_file) != plan["model_identities_sha256"]:
        raise ValueError("frozen model identities differ")
    identities = json.loads(identities_file.read_text(encoding="utf-8"))
    original_plan_path = Path(previous["plan"]["path"])
    if sha256_file(original_plan_path) != previous["plan"]["sha256"]:
        raise ValueError("stage1 discovery plan changed")
    original = json.loads(original_plan_path.read_text(encoding="utf-8"))
    cases = [
        case for case in original["discovery_cases"] if case["name"] in plan["cases"]
    ]
    if len(cases) != len(plan["cases"]):
        raise ValueError("follow-up case is absent from frozen discovery corpus")
    result: dict[str, Any] = {
        "status": "running",
        "scope": "history_mediation_not_speech_acceptance",
        "plan": runner.artifact(args.plan),
        "scripts": [runner.artifact(Path(__file__))],
        "stage1_result": runner.artifact(previous_dir / "results.json"),
        "model_identities": runner.artifact(identities_file),
        "reference_text": previous["reference_text"],
        "listening": "not_assessed",
        "free": [],
        "matched": [],
        "patches": [],
    }
    pilot = None
    try:
        # Revalidate current Base shards and auxiliaries against the already
        # source-bound manifest. No monolith is reopened or mmap'ed.
        base_manifest = output / "base-identity.json"
        runner.write_json(base_manifest, identities["base"])
        identity = validate_model_dir_identity(
            Path(identities["base"]["model_dir"]), identity_manifest=base_manifest
        )
        provenance = dict(previous["adapter_provenance"])
        adapter_path = root / original["adapter_dir"] / "adapter.safetensors"
        if sha256_file(adapter_path) != provenance["adapter_sha256"]:
            raise ValueError("adapter identity changed")
        provenance["pairs"] = _load_merger()._pair_lora_tensors(
            adapter_path, provenance["lora_pair_count"]
        )
        if torch.cuda.get_device_name(0) != "NVIDIA CMP 50HX":
            raise ValueError("CMP 50HX is required")
        from qwen_tts import Qwen3TTSModel

        tts = Qwen3TTSModel.from_pretrained(
            identities["base"]["model_dir"],
            device_map="cuda:0",
            dtype=torch.bfloat16,
            local_files_only=True,
            low_cpu_mem_usage=True,
            offload_state_dict=True,
        )
        pilot = InMemoryLoRABetaPilot(tts.model, adapter_path, provenance)
        result["resident_base"] = validate_resident_base_identity(pilot, identity)
        reference = root / original["reference"]
        if sha256_file(reference) != original["reference_sha256"]:
            raise ValueError("reference identity changed")
        audio, rate = sf.read(reference, dtype="float32")
        prompt = tts.create_voice_clone_prompt(
            ref_audio=(audio, rate),
            ref_text=previous["reference_text"],
            x_vector_only_mode=False,
        )
        generate = original["generation"]
        baseline = runner.trajectory(
            tts, prompt, cases[0], generate, output / "base-before", observed=True
        )
        old = previous_dir / "qualification-on"
        if not np.array_equal(baseline["codes"], np.load(old / "complete-codes.npy")):
            raise ValueError("restart baseline codes differ from stage1")
        if not np.array_equal(baseline["pcm"], np.load(old / "pcm.npy")):
            raise ValueError("restart baseline PCM differs from stage1")
        old_trace = json.loads((old / "trace.json").read_text(encoding="utf-8"))
        with np.load(old / "scores.npz", allow_pickle=False) as old_scores:
            if not np.array_equal(
                torch.stack(baseline["logits"]).numpy(), old_scores["raw_logits"]
            ):
                raise ValueError("restart raw logits differ from stage1")
        if baseline["inputs"] != old_trace["inputs"]:
            raise ValueError("restart conditioning/positions/cache lengths differ")
        result["restart_baseline_exact"] = True
        histories = {}
        for case in cases:
            path = previous_dir / (
                "qualification-on"
                if case["name"] == "ru-no"
                else case["name"] + "-base-free"
            )
            histories["base", case["name"]] = MatchedHistory(
                np.load(path / "complete-codes.npy", allow_pickle=False)[:2]
            )
        for state in ("ru-stress", "cf"):
            runner.apply_state(state, pilot, identities)
            for case in cases:
                run = runner.trajectory(
                    tts,
                    prompt,
                    case,
                    generate,
                    output / f"free-{state}-{case['name']}",
                    observed=True,
                )
                result["free"].append(
                    {
                        "state": state,
                        "case": case["name"],
                        "stop": run["receipt"]["stop"],
                        "metrics": run["receipt"]["metrics"],
                    }
                )
                if len(run["codes"]) < 2:
                    raise ValueError("history needs two complete frames")
                histories[state, case["name"]] = MatchedHistory(run["codes"][:2])
        targets = [
            ActivationTarget(plan["layer"], component)
            for component in ("residual_input", "attention", "mlp")
        ]
        donors, inputs = {}, {}
        for state in ("base", "beta035", "ru-stress", "cf"):
            runner.apply_state(state, pilot, identities)
            for source in ("base", "ru-stress", "cf"):
                for case in cases:
                    name = case["name"]
                    run = runner.trajectory(
                        tts,
                        prompt,
                        case,
                        generate,
                        output / f"matched-{state}-history-{source}-{name}",
                        history=histories[source, name],
                        targets=targets,
                    )
                    key = source, name
                    if key in inputs and inputs[key] != run["inputs"]:
                        raise ValueError(
                            "conditioning differs across matched weight states"
                        )
                    inputs[key] = run["inputs"]
                    donors[state, source, name] = run["patches"]
                    if state in ("base", "ru-stress") and source == "ru-stress":
                        arrays = {
                            f"l{target.layer}_{target.component}_call{call}": (
                                value.contiguous().view(torch.uint8).numpy()
                            )
                            for target, calls in run["patches"].items()
                            for call, value in calls.items()
                        }
                        donor_path = output / f"full-donors-{state}-{name}.npz"
                        np.savez_compressed(donor_path, **arrays)
                        result.setdefault("full_donor_artifacts", []).append(
                            {
                                **runner.artifact(donor_path),
                                "encoding": (
                                    "raw BF16 uint8 view, entire sequence; "
                                    "keys bind layer/site/call"
                                ),
                            }
                        )
                    result["matched"].append(
                        {
                            "state": state,
                            "history_source": source,
                            "case": name,
                            "history": histories[key].summary(),
                            "metrics": run["receipt"]["metrics"],
                        }
                    )
                    runner.write_json(output / "results.json", result)
        # Branch effects on the model's own history, with bidirectional donors.
        for source, recipient in (("base", "ru-stress"), ("ru-stress", "base")):
            runner.apply_state(recipient, pilot, identities)
            for case in cases:
                name = case["name"]
                for target in targets:
                    patch = {target: donors[source, "ru-stress", name][target]}
                    run = runner.trajectory(
                        tts,
                        prompt,
                        case,
                        generate,
                        output
                        / f"patch-{source}-to-{recipient}-{name}-{target.component}",
                        history=histories["ru-stress", name],
                        intervention=ActivationPatch(tts.model.talker, patch),
                    )
                    result["patches"].append(
                        {
                            "source": source,
                            "recipient": recipient,
                            "case": name,
                            "layer": target.layer,
                            "component": target.component,
                            "history_source": "ru-stress",
                            "metrics": run["receipt"]["metrics"],
                        }
                    )
                    runner.write_json(output / "results.json", result)
        pilot.restore_and_verify()
        after = runner.trajectory(
            tts, prompt, cases[0], generate, output / "base-after", observed=True
        )
        require_trajectory_equal(baseline, after)
        result["baseline_after_restore_exact"] = True
        result["status"] = "completed_scoped_history_followup"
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
            runner.write_json(output / "results.json", result)


if __name__ == "__main__":
    main()
