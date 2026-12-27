"""Qualify real Qwen replay, then run the frozen bounded coarse causal screen.

Launch only inside run-source-lab-window.py after fresh campaign authorization.
Uses one resident Base model, unchanged Qwen generation, and reversible weights.
No checkpoint or production configuration is written. New WAVs are unassessed.
"""

from __future__ import annotations

import argparse
import json
import random
import site
import sys
import time
from contextlib import ExitStack, nullcontext
from pathlib import Path
from typing import Any

import numpy as np
import soundfile as sf
import torch as torch_module
from lora_beta_pilot import (
    InMemoryLoRABetaPilot,
    _load_merger,
    sha256_file,
    validate_materialized_merge_equivalence,
    validate_provenance,
    validate_resident_base_identity,
)
from research_qwen_causal import (
    ForwardAudit,
    eos_metrics,
    norm_matched_control,
    require_trajectory_equal,
    tensor_signature,
)
from research_qwen_eos import TalkerObservation
from research_qwen_interventions import (
    ActivationCollector,
    ActivationPatch,
    ActivationTarget,
    ReversibleWeightEdit,
    logit_lens,
)
from research_qwen_replay import ForcedCodecHistory, MatchedHistory
from source_lab_identity import resident_tensor_identity, validate_model_dir_identity

torch: Any = torch_module


def write_json(path: Path, value: Any) -> None:
    path.write_text(
        json.dumps(value, ensure_ascii=False, indent=2, allow_nan=False) + "\n",
        encoding="utf-8",
    )


def artifact(path: Path) -> dict[str, Any]:
    return {
        "path": str(path.resolve()),
        "bytes": path.stat().st_size,
        "sha256": sha256_file(path),
    }


def trajectory(
    tts: Any,
    prompt: Any,
    case: dict[str, Any],
    generation: dict[str, Any],
    destination: Path,
    *,
    history: Any = None,
    observed: bool = False,
    targets: Any = (),
    intervention: Any = None,
    compact: bool = False,
) -> dict[str, Any]:
    """Run one original generate_voice_clone call with scoped research hooks."""
    destination.mkdir(parents=True, exist_ok=False)
    random.seed(case["seed"])
    np.random.seed(case["seed"])
    torch.manual_seed(case["seed"])
    talker = tts.model.talker
    if compact and (history is not None or targets or not observed):
        raise ValueError("compact capture is only for observed free trajectories")
    audit = ForwardAudit(talker)
    observation = TalkerObservation(talker, enabled=observed and history is None)
    collector = (
        ActivationCollector(talker, targets, max_records=512, max_bytes=128 * 1024**2)
        if targets
        else None
    )
    replay = ForcedCodecHistory(talker, history) if history is not None else None
    started = time.monotonic()
    with ExitStack() as stack:
        stack.enter_context(intervention if intervention is not None else nullcontext())
        # Collection follows intervention: snapshots describe the actual recipient.
        if collector is not None:
            stack.enter_context(collector)
        stack.enter_context(audit)
        stack.enter_context(observation)
        if replay is not None:
            stack.enter_context(replay)
        wavs, rate = tts.generate_voice_clone(
            voice_clone_prompt=prompt,
            text=case["text"],
            language=case["language"],
            max_new_tokens=history.frames + 1 if history else case["max_new_tokens"],
            **generation,
        )
    codes = observation.codes.numpy()
    pcm = np.asarray(wavs[0])
    if (not compact and (not codes.size or not pcm.size)) or not audit.logits:
        raise RuntimeError("empty real-model trajectory evidence")
    if not np.isfinite(pcm).all():
        raise RuntimeError("nonfinite PCM is not valid trajectory evidence")
    if history is not None and not np.array_equal(codes, history.values.numpy()):
        raise RuntimeError("returned codec history differs from the forced history")
    raw = replay.raw if replay else observation.raw
    effective = replay.effective if replay else observation.effective
    if raw and (
        len(raw) != len(audit.logits)
        or any(not torch.equal(a, b) for a, b in zip(raw, audit.logits, strict=True))
    ):
        raise RuntimeError("sampler raw scores differ from actual codec_head logits")
    np.save(destination / "complete-codes.npy", codes, allow_pickle=False)
    if not compact:
        np.save(destination / "pcm.npy", pcm, allow_pickle=False)
    sf.write(destination / "audio.wav", pcm, rate)
    scores = {
        "raw_logits": torch.stack(audit.logits).numpy(),
        "effective_scores": (
            torch.stack(effective).numpy() if effective else np.empty((0, 0))
        ),
    }
    if not compact:
        scores["normalized_hidden"] = (
            torch.stack(audit.normalized).view(torch.uint8).numpy()
        )
    np.savez_compressed(destination / "scores.npz", **scores)
    continuation = range(int(talker.config.code_predictor_config.vocab_size))
    metrics = [
        eos_metrics(row, talker.config.codec_eos_token_id, continuation)
        for row in audit.logits
    ]
    for i, scores in enumerate(effective):
        metrics[i]["effective_eos_probability"] = float(
            scores.float().softmax(-1)[talker.config.codec_eos_token_id]
        )
    layer_metrics = []
    patches = collector.patches() if collector else {}
    arrays = {}
    for target, calls in patches.items():
        for call, value in calls.items():
            # Preserve full residual donors; other components need only the
            # decision-position snapshot in this initial coarse experiment.
            snapshot = value if target.component == "residual" else value[..., -1:, :]
            key = f"layer{target.layer}_{target.component}_call{call}"
            arrays[key] = snapshot.contiguous().view(torch.uint8).numpy()
            detail = {
                "layer": target.layer,
                "component": target.component,
                "call": call,
                "snapshot_shape": list(snapshot.shape),
                "dtype": str(snapshot.dtype),
                "last_token_norm": float(value[..., -1, :].float().norm()),
            }
            if target.component == "residual":
                with torch.inference_mode():
                    lens = (
                        logit_lens(talker, value.to(talker.device))[0, -1].float().cpu()
                    )
                detail["lens"] = eos_metrics(
                    lens, talker.config.codec_eos_token_id, continuation
                )
                if target.layer == len(talker.model.layers) - 1:
                    if not torch.equal(lens, audit.logits[call]):
                        raise RuntimeError(
                            "actual final RMSNorm/head reconstruction differs"
                        )
                    detail["final_logits_reconstructed_exactly"] = True
            layer_metrics.append(detail)
    if arrays:
        np.savez_compressed(destination / "activations.npz", **arrays)
    receipt = {
        "case": case,
        "sample_rate": rate,
        "samples": int(pcm.size),
        "elapsed_seconds": time.monotonic() - started,
        "inputs": audit.inputs,
        "metrics": metrics,
        "layers": layer_metrics,
        "stop": observation.summary,
        "replay": replay.summary() if replay else None,
        "listening": "not_assessed",
        "artifacts": [artifact(path) for path in sorted(destination.iterdir())],
    }
    write_json(destination / "trace.json", receipt)
    print(
        json.dumps(
            {
                "trajectory": destination.name,
                "seconds": receipt["elapsed_seconds"],
                "frames": int(codes.shape[0]),
                "last": metrics[-1],
            }
        ),
        flush=True,
    )
    return {
        "codes": codes,
        "pcm": pcm,
        "logits": audit.logits,
        "inputs": audit.inputs,
        "effective": effective,
        "patches": patches,
        "receipt": receipt,
    }


def state_identity(plan: dict[str, Any], workspace: Path) -> dict[str, Any]:
    """Bind shards and auxiliaries to exact original checkpoints before loading."""
    result = {}
    for name, directory in plan["model_dirs"].items():
        print(json.dumps({"identity_validation": name}), flush=True)
        source = plan["source_weights"][name]
        result[name] = validate_model_dir_identity(
            workspace / directory,
            checkpoint_weights=workspace / source["path"],
            checkpoint_sha256=source["sha256"],
            checkpoint_model_dir=workspace / plan["auxiliary_model_dir"],
        )
    return result


def architecture_inventory(identities: Any, target_keys: set[str]) -> dict[str, Any]:
    base = identities["base"]["tensors"]
    result = {}
    for name, identity in identities.items():
        tensors = identity["tensors"]
        if set(tensors) != set(base):
            raise ValueError(f"state tensor names differ: {name}")
        changed = [key for key in base if base[key] != tensors[key]]
        if set(changed) - target_keys:
            raise ValueError(f"state changes non-LoRA targets: {name}")
        result[name] = {
            "tensors": len(tensors),
            "changed_targets": changed,
            "unchanged_non_targets": len(base) - len(target_keys),
            "codec_head": tensors["talker.codec_head.weight"],
            "predictor_and_speaker_encoder_unchanged": True,
            "checkpoint": identity["checkpoint_reference"],
        }
    return result


def apply_state(name: str, pilot: Any, identities: Any) -> None:
    if name != "cf":
        pilot.apply({"base": 0.0, "beta035": 0.35, "ru-stress": 1.0}[name])
        return
    from safetensors import safe_open

    identity = identities["cf"]
    pilot.restore_and_verify()
    # Only already-proven changed targets, one shard mapping/tensor at a time.
    try:
        with torch.inference_mode():
            for key in pilot._originals:
                shard = Path(identity["model_dir"]) / identity["weight_map"][key]
                with safe_open(str(shard), framework="pt") as source:
                    value = source.get_tensor(key)
                    pilot._state[key].copy_(value.to(pilot._state[key].device))
                if (
                    resident_tensor_identity(pilot._state[key])
                    != identity["tensors"][key]
                ):
                    raise ValueError(f"CF resident identity differs: {key}")
    except BaseException:
        pilot.restore_and_verify()
        raise


def qualify(
    tts: Any, prompt: Any, pilot: Any, case: Any, plan: Any, output: Path
) -> tuple[Any, dict[str, Any]]:
    generation = plan["generation"]
    torch.manual_seed(case["seed"])
    random.seed(case["seed"])
    np.random.seed(case["seed"])
    # The pristine path has no forward, generation or sampler hooks at all.
    wavs, rate = tts.generate_voice_clone(
        voice_clone_prompt=prompt,
        text=case["text"],
        language=case["language"],
        max_new_tokens=case["max_new_tokens"],
        **generation,
    )
    pristine = np.asarray(wavs[0])
    np.save(output / "pristine-pcm.npy", pristine, allow_pickle=False)
    sf.write(output / "pristine.wav", pristine, rate)
    off = trajectory(tts, prompt, case, generation, output / "qualification-off")
    on = trajectory(
        tts, prompt, case, generation, output / "qualification-on", observed=True
    )
    if not pristine.size or not np.array_equal(pristine, on["pcm"]):
        raise ValueError("pristine PCM differs from observed PCM")
    require_trajectory_equal(off, on)
    if on["receipt"]["stop"]["stop_reason"] != "EOS":
        raise ValueError("qualification requires an EOS-terminated full baseline")
    own_history = MatchedHistory(on["codes"])
    replay = trajectory(
        tts,
        prompt,
        case,
        generation,
        output / "qualification-own-replay",
        history=own_history,
    )
    require_trajectory_equal(on, replay)
    if not on["effective"] or len(on["effective"]) != len(replay["effective"]):
        raise ValueError("normal effective sampler evidence is missing")
    if any(
        not torch.equal(a, b)
        for a, b in zip(on["effective"], replay["effective"], strict=True)
    ):
        raise ValueError("own replay changed normal effective sampler scores")
    key = next(iter(pilot._originals))
    edit = ReversibleWeightEdit(
        tts.model, {key: torch.zeros_like(pilot._originals[key])}, strengths={key: 0.0}
    )
    noop = trajectory(
        tts,
        prompt,
        case,
        generation,
        output / "qualification-noop",
        observed=True,
        intervention=edit,
    )
    require_trajectory_equal(on, noop)
    if not edit.restored:
        raise ValueError("no-op edit did not restore")
    pilot.restore_and_verify()
    after = trajectory(
        tts, prompt, case, generation, output / "qualification-after", observed=True
    )
    require_trajectory_equal(on, after)
    return on, {
        "status": "pass",
        "pristine_pcm_exact": True,
        "off_on_codes_logits_inputs_pcm_exact": True,
        "own_replay_codes_logits_inputs_pcm_exact": True,
        "noop_and_restored_baseline_exact": True,
        "history": own_history.summary(),
    }


def coarse_screen(
    tts: Any,
    prompt: Any,
    pilot: Any,
    identities: Any,
    plan: Any,
    output: Path,
    qualified: Any,
    result: dict[str, Any],
) -> None:
    cases = plan["discovery_cases"]
    baseline = {cases[0]["name"]: qualified}
    for case in cases[1:]:
        baseline[case["name"]] = trajectory(
            tts,
            prompt,
            case,
            plan["generation"],
            output / (case["name"] + "-base-free"),
            observed=True,
        )
    histories = {
        name: MatchedHistory(run["codes"][: plan["prefix_frames"]])
        for name, run in baseline.items()
    }
    targets = [
        ActivationTarget(layer, component)
        for layer in plan["coarse_layers"]
        for component in (
            "residual_input",
            "residual",
            "attention",
            "mlp",
            "mlp_intermediate",
        )
    ]
    donors = {}
    for state in plan["states"]:
        apply_state(state, pilot, identities)
        for case in cases:
            name = case["name"]
            run = trajectory(
                tts,
                prompt,
                case,
                plan["generation"],
                output / f"screen-{state}-{name}",
                history=histories[name],
                targets=targets,
            )
            if run["inputs"] != baseline[name]["inputs"][: histories[name].frames + 1]:
                raise ValueError(
                    "cross-state conditioning/masks/positions are not matched"
                )
            # The coarse patches need residual donors only; free all other snapshots.
            donors[state, name] = {
                "patches": {
                    key: value
                    for key, value in run["patches"].items()
                    if key.component == "residual"
                },
                "metrics": run["receipt"]["metrics"],
                "raw_logits": [tensor_signature(row) for row in run["logits"]],
            }
    result["descriptive_screen"] = {
        f"{state}/{name}": value["metrics"] for (state, name), value in donors.items()
    }
    result["patches"] = []
    for source, recipient in plan["causal_design"]["bidirectional_pairs"]:
        apply_state(recipient, pilot, identities)
        for case in cases:
            name = case["name"]
            for layer in plan["coarse_layers"]:
                target = ActivationTarget(layer, "residual")
                original = donors[recipient, name]["patches"][target]
                donor = donors[source, name]["patches"][target]
                for kind in ("self", "donor", "norm-matched"):
                    values = original if kind == "self" else donor
                    if kind == "norm-matched":
                        values = {
                            call: norm_matched_control(
                                original[call], value, seed=91001 + layer * 100 + call
                            )
                            for call, value in donor.items()
                        }
                    run = trajectory(
                        tts,
                        prompt,
                        case,
                        plan["generation"],
                        output
                        / f"patch-{source}-to-{recipient}-{name}-l{layer}-{kind}",
                        history=histories[name],
                        intervention=ActivationPatch(
                            tts.model.talker, {target: values}
                        ),
                    )
                    before = donors[recipient, name]["metrics"][-1]
                    after = run["receipt"]["metrics"][-1]
                    if kind == "self" and (
                        before != after
                        or donors[recipient, name]["raw_logits"]
                        != [tensor_signature(row) for row in run["logits"]]
                    ):
                        raise ValueError(
                            "self patch changed the baseline EOS diagnostics"
                        )
                    result["patches"].append(
                        {
                            "source": source,
                            "recipient": recipient,
                            "case": name,
                            "layer": layer,
                            "kind": kind,
                            "before": before,
                            "after": after,
                            "margin_change": after["raw_eos_margin"]
                            - before["raw_eos_margin"],
                            "realized_delta_norms": {
                                str(call): float(
                                    (value.float() - original[call].float()).norm()
                                )
                                for call, value in values.items()
                            },
                        }
                    )
                    write_json(output / "results.json", result)
    # Natural termination control uses the complete Base short answer history,
    # not the early two-frame prefix. It remains a separate causal context.
    result["natural_eos_controls"] = {}
    natural = MatchedHistory(qualified["codes"])
    natural_donors = {}
    residual_targets = [
        ActivationTarget(layer, "residual") for layer in plan["coarse_layers"]
    ]
    for state in ("base", "ru-stress"):
        apply_state(state, pilot, identities)
        run = trajectory(
            tts,
            prompt,
            cases[0],
            plan["generation"],
            output / f"natural-{state}",
            history=natural,
            targets=residual_targets,
        )
        natural_donors[state] = run["patches"]
        result["natural_eos_controls"][state] = run["receipt"]["metrics"][-1]
    result["natural_eos_patches"] = []
    for source, recipient in plan["causal_design"]["bidirectional_pairs"]:
        apply_state(recipient, pilot, identities)
        for target in residual_targets:
            run = trajectory(
                tts,
                prompt,
                cases[0],
                plan["generation"],
                output / f"natural-{source}-to-{recipient}-l{target.layer}",
                history=natural,
                intervention=ActivationPatch(
                    tts.model.talker, {target: natural_donors[source][target]}
                ),
            )
            result["natural_eos_patches"].append(
                {
                    "source": source,
                    "recipient": recipient,
                    "layer": target.layer,
                    "after": run["receipt"]["metrics"][-1],
                }
            )


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--workspace", type=Path, required=True)
    parser.add_argument("--plan", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--qualification-only", action="store_true")
    parser.add_argument(
        "--preflight-only",
        action="store_true",
        help="validate checkpoint identities on CPU; do not load a model",
    )
    args = parser.parse_args()
    if (
        sys.prefix == sys.base_prefix
        or site.ENABLE_USER_SITE
        or not sys.flags.ignore_environment
    ):
        raise RuntimeError("use the dedicated locked research interpreter with -E -s")
    workspace = args.workspace.resolve(strict=True)
    payload_root = workspace / ".tmp" / "base-acceptance"
    args.output = args.output.resolve()
    if payload_root not in args.output.parents:
        raise ValueError("output must be inside workspace .tmp/base-acceptance")
    if args.output.exists():
        raise FileExistsError(args.output)
    args.output.mkdir(parents=True)
    plan = json.loads(args.plan.read_text(encoding="utf-8"))
    reference = workspace / plan["reference"]
    if sha256_file(reference) != plan["reference_sha256"]:
        raise ValueError("reference audio identity mismatch")
    result = {
        "status": "running",
        "plan": artifact(args.plan),
        "scope": plan["scope"],
        "listening": "not_assessed",
        "release_status": "blocked",
    }
    pilot = None
    try:
        identities = state_identity(plan, workspace)
        write_json(args.output / "model-identities.json", identities)
        merger = _load_merger()
        adapter_dir = workspace / plan["adapter_dir"]
        provenance = validate_provenance(
            (workspace / plan["source_weights"]["base"]["path"]).parent,
            adapter_dir,
            expected_base_revision=merger.EXPECTED_BASE_REVISION,
            expected_base_sha256=merger.EXPECTED_BASE_SHA256,
            expected_adapter_sha256=merger.EXPECTED_ADAPTER_SHA256,
            expected_pair_count=merger.EXPECTED_LORA_PAIRS,
        )
        targets = {"talker.model." + stem + ".weight" for stem in provenance["pairs"]}
        result["architecture_inventory"] = architecture_inventory(identities, targets)
        result["adapter_provenance"] = {
            key: value for key, value in provenance.items() if key != "pairs"
        }
        result["scripts"] = [
            artifact(Path(__file__).with_name(name))
            for name in (
                "run-qwen-causal-stage1.py",
                "research_qwen_causal.py",
                "research_qwen_replay.py",
                "research_qwen_interventions.py",
                "research_qwen_eos.py",
                "lora_beta_pilot.py",
                "source_lab_identity.py",
            )
        ]
        if args.preflight_only:
            result["status"] = "cpu_identity_preflight_complete_no_model_loaded"
            return
        if torch.cuda.get_device_name(0) != "NVIDIA CMP 50HX":
            raise ValueError("campaign requires CMP 50HX")
        from qwen_tts import Qwen3TTSModel

        tts = Qwen3TTSModel.from_pretrained(
            str(workspace / plan["model_dirs"]["base"]),
            device_map="cuda:0",
            dtype=torch.bfloat16,
            local_files_only=True,
            low_cpu_mem_usage=True,
            offload_state_dict=True,
        )
        pilot = InMemoryLoRABetaPilot(
            tts.model, adapter_dir / "adapter.safetensors", provenance
        )
        result["resident_base"] = validate_resident_base_identity(
            pilot, identities["base"]
        )
        result["merge_equivalence"] = validate_materialized_merge_equivalence(
            pilot,
            1.0,
            adapter_dir / "adapter.safetensors",
            materialized_identity=identities["ru-stress"],
        )
        reference_audio, rate = sf.read(reference, dtype="float32")
        reference_text = (Path(__file__).parents[1] / plan["reference_text"]).read_text(
            encoding="utf-8-sig"
        )
        result["reference"] = artifact(reference)
        result["reference_text"] = reference_text
        prompt = tts.create_voice_clone_prompt(
            ref_audio=(reference_audio, rate),
            ref_text=reference_text,
            x_vector_only_mode=False,
        )
        baseline, result["qualification"] = qualify(
            tts, prompt, pilot, plan["discovery_cases"][0], plan, args.output
        )
        write_json(args.output / "results.json", result)
        if not args.qualification_only:
            coarse_screen(
                tts, prompt, pilot, identities, plan, args.output, baseline, result
            )
            pilot.restore_and_verify()
            final_baseline = trajectory(
                tts,
                prompt,
                plan["discovery_cases"][0],
                plan["generation"],
                args.output / "baseline-after-all-interventions",
                observed=True,
            )
            require_trajectory_equal(baseline, final_baseline)
            result["baseline_after_all_interventions_exact"] = True
        result["status"] = "completed_scoped_research_not_speech_acceptance"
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
            write_json(args.output / "results.json", result)


if __name__ == "__main__":
    main()
