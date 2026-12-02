"""Bounded real-Qwen qualification using the existing forced-history generator.

No training or checkpoint writes. Rankings are dynamic-gate diagnostics, not
causal claims. Materialized BF16 edits are measured separately. Each replay
starts with a fresh KV cache and full original reference conditioning.
"""

from __future__ import annotations

import gc
import time
import traceback
from pathlib import Path
from typing import Any

from research_qwen_gradients import (
    DecoderInputTape,
    LoRAGates,
    audio_kl,
    eos_log_odds,
    forward_tape,
)


def hook_inventory(model: Any) -> dict:
    """Record handles, not just counts, so cleanup cannot substitute hooks."""
    return {
        name: [list(m._forward_pre_hooks), list(m._forward_hooks)]
        for name, m in model.named_modules()
    }


def gradient_rows(names: Any, gradients: Any) -> list[dict]:
    """Preserve every signed score; prioritize Attention without hiding MLP."""
    rows = [
        {
            "tensor": name,
            "group": "attention" if ".self_attn." in name else "mlp",
            "signed_derivative": float(value),
            "absolute_derivative": abs(float(value)),
        }
        for name, value in zip(names, gradients, strict=True)
    ]
    return sorted(rows, key=lambda row: (-row["absolute_derivative"], row["tensor"]))


def _metrics(row: Any, donor: Any, eos: int, ids: Any) -> dict:
    return {
        "eos": eos_log_odds(row, eos, ids),
        "audio_kl": audio_kl(donor, row, eos, ids),
    }


def _backward(
    talker: Any,
    tape: Any,
    decision: int,
    scope: Any,
    donor: Any,
    expected: Any,
    eos: int,
    ids: Any,
) -> dict:
    import torch

    torch.cuda.synchronize()
    torch.cuda.reset_peak_memory_stats()
    row = forward_tape(talker, tape, decision)
    if not torch.equal(row.detach().cpu(), expected):
        raise ValueError("grad-enabled zero-gate forward differs from original logits")
    losses = _metrics(row, donor, eos, ids)
    first = tape.steps[0]["inputs_embeds"]
    result = {
        "decision": decision,
        "zero_gate_exact": True,
        "metrics": {},
        "forward_peak_allocated_bytes": torch.cuda.max_memory_allocated(),
    }
    for index, (name, loss) in enumerate(losses.items()):
        torch.cuda.synchronize()
        torch.cuda.reset_peak_memory_stats()
        started = time.monotonic()
        derivative, prefix = torch.autograd.grad(
            loss, (scope.gates, first), retain_graph=index == 0
        )
        torch.cuda.synchronize()
        if not torch.isfinite(derivative).all() or not torch.isfinite(prefix).all():
            raise ValueError("nonfinite real-model gate/cache derivative")
        prefix_norm = float(prefix.float().norm())
        if name == "eos" and decision > 0 and not prefix_norm > 0:
            raise ValueError("no gradient reaches original prefill through KV cache")
        result["metrics"][name] = {
            "value": float(loss.detach()),
            "ranking": gradient_rows(scope.names, derivative.detach().cpu()),
            "prefill_gradient_norm": prefix_norm,
            "backward_seconds": time.monotonic() - started,
            "backward_peak_allocated_bytes": torch.cuda.max_memory_allocated(),
            "backward_peak_reserved_bytes": torch.cuda.max_memory_reserved(),
        }
    return result


def _finite_differences(
    talker: Any,
    tape: Any,
    decision: int,
    scope: Any,
    donor: Any,
    observed: dict,
    eos: int,
    ids: Any,
    steps: list[float],
    tolerances: dict,
    deadline: float,
) -> list[dict]:
    import torch

    chosen = set()
    for metric in ("eos", "audio_kl"):
        ranking = observed["metrics"][metric]["ranking"]
        chosen.add(
            next(row["tensor"] for row in ranking if row["group"] == "attention")
        )
    chosen.add(
        next(
            row["tensor"]
            for row in observed["metrics"]["eos"]["ranking"]
            if row["group"] == "mlp"
        )
    )
    result = []
    try:
        with torch.no_grad():
            for name in sorted(chosen):
                index = scope.names.index(name)
                for step in steps:
                    values = []
                    for sign in (-1, 1):
                        if time.monotonic() >= deadline:
                            raise TimeoutError("finite-difference soft deadline")
                        scope.gates.zero_()
                        scope.gates[index] = sign * step
                        row = forward_tape(talker, tape, decision)
                        values.append(
                            {
                                key: float(loss)
                                for key, loss in _metrics(row, donor, eos, ids).items()
                            }
                        )
                    for metric in ("eos", "audio_kl"):
                        derivative = next(
                            row["signed_derivative"]
                            for row in observed["metrics"][metric]["ranking"]
                            if row["tensor"] == name
                        )
                        fd = (values[1][metric] - values[0][metric]) / (2 * step)
                        error = abs(fd - derivative)
                        bound = tolerances["absolute"] + tolerances["relative"] * max(
                            abs(fd), abs(derivative)
                        )
                        result.append(
                            {
                                "tensor": name,
                                "metric": metric,
                                "signed_gate_step": step,
                                "autograd": derivative,
                                "central_difference": fd,
                                "absolute_error": error,
                                "negative_value": values[0][metric],
                                "positive_value": values[1][metric],
                                "within_predeclared_tolerance": error <= bound,
                            }
                        )
    finally:
        with torch.no_grad():
            scope.gates.zero_()
    return result


def _save_tape(tape: Any, output: Path, runner: Any) -> dict:
    import numpy as np
    import torch

    arrays = {}
    records = []
    for step, kwargs in enumerate(tape.steps):
        record = {"cache_length": tape.cache_lengths[step], "kwargs": {}}
        for key, value in kwargs.items():
            if torch.is_tensor(value):
                name = f"step{step}_{key}"
                arrays[name] = value.detach().contiguous().view(torch.uint8).numpy()
                record["kwargs"][key] = {
                    "array": name,
                    "dtype": str(value.dtype),
                    "shape": list(value.shape),
                }
            else:
                record["kwargs"][key] = {"value": value}
        records.append(record)
    path = output / "input-tape.npz"
    np.savez_compressed(path, **arrays)
    return {
        "calls": len(records),
        "bytes": tape.bytes,
        "steps": records,
        "arrays": runner.artifact(path),
        "semantics": "Exact CPU decoder inputs; no cache or model weights serialized",
    }


def run_qualification(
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
    """Qualify progressively: RU two frames first, then other discovery histories.

    Failure is recorded without discarding already generated D WAVs. No ranking
    is interpreted causally or used to select a new free-generation candidate.
    """
    import torch
    from research_qwen_causal import tensor_signature

    output.mkdir(parents=True, exist_ok=False)
    result: dict[str, Any] = {
        "status": "running",
        "scope": "real_model_gradient_path",
        "contexts": [],
        "materialized_probes": [],
        "ranking_scope": "exploratory_signed_dynamic_perturbations",
        "checkpoint_writes": False,
        "listening": "not_assessed",
    }
    talker = tts.model.talker
    flags = [p.requires_grad for p in tts.model.parameters()]
    hooks = hook_inventory(tts.model)
    factors = {
        name: pilot._factors[name] for name in configs["base"]["groups"]["early"]
    }
    if len(factors) != 21:
        raise ValueError("all21 early targets required, including nine MLP controls")
    eos = int(talker.config.codec_eos_token_id)
    ids = range(int(talker.config.code_predictor_config.vocab_size))
    case_map = {case["name"]: case for case in cases}
    try:
        for context_index, context in enumerate(plan["contexts"]):
            if time.monotonic() >= deadline:
                result["status"] = "partial_soft_deadline"
                break
            case = case_map[context["case"]]
            history = histories[context["history"], context["case"]]
            if history.frames != context["frames"]:
                raise ValueError("gradient history frame count differs")
            cell: dict[str, Any] = {
                **context,
                "history_identity": history.summary(),
                "anchors": [],
            }
            result["contexts"].append(cell)
            donor_rows = {}
            for anchor in plan["anchors"]:
                if time.monotonic() >= deadline:
                    result["status"] = "partial_soft_deadline"
                    break
                directory = output / f"context{context_index}-{anchor}"

                def qualify(
                    applied: dict,
                    *,
                    anchor: str = anchor,
                    case: dict = case,
                    directory: Path = directory,
                    history: Any = history,
                    context_index: int = context_index,
                    cell: dict = cell,
                    donor_rows: dict = donor_rows,
                    context: dict = context,
                ) -> dict:
                    check = legacy.verify_weight_state(
                        pilot, configs[anchor], identities
                    )
                    with DecoderInputTape(
                        talker,
                        max_calls=plan["max_tape_calls"],
                        max_bytes=plan["max_tape_bytes"],
                    ) as tape:
                        run = runner.trajectory(
                            tts,
                            prompt,
                            case,
                            generation,
                            directory,
                            observed=True,
                            history=history,
                        )
                    if len(tape.steps) != history.frames + 1:
                        raise ValueError(
                            "capture must include every full-history decision"
                        )
                    for index, step in enumerate(tape.steps):
                        actual: dict[str, Any] = {
                            "cache_length_before": tape.cache_lengths[index]
                        }
                        actual.update(
                            {
                                key: tensor_signature(step[key])
                                for key in (
                                    "inputs_embeds",
                                    "attention_mask",
                                    "position_ids",
                                    "cache_position",
                                )
                            }
                        )
                        if actual != run["inputs"][index]:
                            raise ValueError(
                                "decoder tape differs from original input audit"
                            )
                    if anchor == context["history"]:
                        legacy.load_script(
                            "run-qwen-causal-early.py"
                        ).require_saved_equal(directory, controls[anchor, case["name"]])
                    if (
                        cell["anchors"]
                        and run["inputs"] != cell["anchors"][0]["inputs"]
                    ):
                        raise ValueError(
                            "anchors do not have identical matched-history inputs"
                        )
                    record: dict[str, Any] = {
                        "anchor": anchor,
                        "absolute_anchor_beta": 0 if anchor == "base" else 1,
                        "gate_semantics": (
                            "signed additional delta, not absolute adapter beta"
                        ),
                        "applied": applied,
                        "resident_identity": check,
                        "inputs": run["inputs"],
                        "tape": _save_tape(tape, directory, runner),
                        "decisions": [],
                        "finite_differences": [],
                        "trajectory": runner.artifact(directory / "trace.json"),
                    }
                    result["active_record"] = record
                    runner.write_json(output / "qualification.json", result)
                    tape.steps[0]["inputs_embeds"].requires_grad_(True)
                    with LoRAGates(
                        tts.model, factors, scale=pilot.provenance["scale"]
                    ) as scope:
                        for decision in (0, history.frames):
                            if time.monotonic() >= deadline:
                                raise TimeoutError("gradient soft deadline")
                            with torch.no_grad():
                                value = forward_tape(talker, tape, decision).cpu()
                            if not torch.equal(value, run["logits"][decision]):
                                raise ValueError("zero-gate decoder/head parity failed")
                            if anchor == "base":
                                donor_rows[decision] = run["logits"][decision]
                            observed = _backward(
                                talker,
                                tape,
                                decision,
                                scope,
                                donor_rows[decision],
                                run["logits"][decision],
                                eos,
                                ids,
                            )
                            record["decisions"].append(observed)
                        if context_index == 0:
                            record["finite_differences"] = _finite_differences(
                                talker,
                                tape,
                                history.frames,
                                scope,
                                donor_rows[history.frames],
                                record["decisions"][-1],
                                eos,
                                ids,
                                plan["finite_difference_steps"],
                                plan["fd_tolerance"],
                                deadline,
                            )
                        with torch.no_grad():
                            if not torch.equal(
                                forward_tape(talker, tape, history.frames).cpu(),
                                run["logits"][-1],
                            ):
                                raise ValueError(
                                    "fresh-cache post-FD zero-gate repeat differs"
                                )
                    tape.steps[0]["inputs_embeds"].requires_grad_(False)
                    with torch.no_grad():
                        if not torch.equal(
                            forward_tape(talker, tape, history.frames).cpu(),
                            run["logits"][-1],
                        ):
                            raise ValueError("post-hook restored anchor repeat differs")
                    record["post_scope_repeat_exact"] = True
                    # Preserve the frozen tape for the separate materialized probe.
                    return {"record": record, "tape": tape, "run": run}

                qualified = legacy.in_configuration(pilot, configs[anchor], qualify)
                record = qualified["record"]
                cell["anchors"].append(record)
                result.pop("active_record", None)
                runner.write_json(output / "qualification.json", result)
                # This is a numerical merge comparison, not a causal correction.
                if context_index == 0 and time.monotonic() < deadline:
                    selected = next(
                        row["tensor"]
                        for row in record["decisions"][-1]["metrics"]["eos"]["ranking"]
                        if row["group"] == "attention"
                    )
                    absolute = (
                        plan["materialized_step"]
                        if anchor == "base"
                        else 1 - plan["materialized_step"]
                    )
                    config = {
                        **configs[anchor],
                        "target_strengths": {selected: absolute},
                        "active_target_count": 1 if anchor == "base" else 196,
                    }

                    def probe(
                        applied: dict,
                        *,
                        anchor: str = anchor,
                        selected: str = selected,
                        config: dict = config,
                        qualified: dict = qualified,
                        history: Any = history,
                        record: dict = record,
                        absolute: float = absolute,
                        donor_rows: dict = donor_rows,
                    ) -> dict:
                        check = legacy.verify_weight_state(pilot, config, identities)
                        with torch.no_grad():
                            logits = forward_tape(
                                talker, qualified["tape"], history.frames
                            )
                        values = {
                            key: float(value)
                            for key, value in _metrics(
                                logits, donor_rows[history.frames], eos, ids
                            ).items()
                        }
                        dynamic = {
                            key: next(
                                item[
                                    "positive_value"
                                    if anchor == "base"
                                    else "negative_value"
                                ]
                                for item in record["finite_differences"]
                                if item["tensor"] == selected
                                and item["metric"] == key
                                and item["signed_gate_step"]
                                == plan["materialized_step"]
                            )
                            for key in values
                        }
                        return {
                            "anchor": anchor,
                            "tensor": selected,
                            "absolute_beta": absolute,
                            "signed_change": absolute - record["absolute_anchor_beta"],
                            "resident_identity": check,
                            "applied": applied,
                            "metrics": values,
                            "dynamic_same_signed_step_metrics": dynamic,
                            "materialized_minus_dynamic": {
                                k: values[k] - dynamic[k] for k in values
                            },
                            "interpretation": (
                                "materialized BF16 edit; not assumed "
                                "dynamic-equivalent or causally sufficient"
                            ),
                        }

                    result["materialized_probes"].append(
                        legacy.in_configuration(pilot, config, probe)
                    )
                del qualified
                gc.collect()
                torch.cuda.empty_cache()
            if result["status"] == "partial_soft_deadline":
                break
            if len(cell["anchors"]) != len(plan["anchors"]):
                raise ValueError("incomplete gradient anchor qualification")
        if result["status"] == "running":
            fd = [
                probe
                for cell in result["contexts"]
                for anchor in cell["anchors"]
                for probe in anchor["finite_differences"]
            ]
            result["status"] = (
                "pass"
                if fd and all(p["within_predeclared_tolerance"] for p in fd)
                else "forward_backward_pass_fd_discrepancy"
            )
            result["fd_tolerance"] = plan["fd_tolerance"]
    except torch.cuda.OutOfMemoryError as exc:
        result.update(
            status="resource_blocked_backward_or_forward",
            error=str(exc),
            traceback=traceback.format_exc(),
            failure_peak_allocated_bytes=torch.cuda.max_memory_allocated(),
            failure_peak_reserved_bytes=torch.cuda.max_memory_reserved(),
        )
    except TimeoutError as exc:
        result.update(status="partial_soft_deadline", error=str(exc))
    except Exception as exc:
        result.update(
            status="failed_qualification",
            error=f"{type(exc).__name__}: {exc}",
            traceback=traceback.format_exc(),
        )
    finally:
        pilot.restore_and_verify()
        result["base_restored"] = True
        result["hooks_restored"] = hook_inventory(tts.model) == hooks
        result["parameter_flags_restored"] = flags == [
            p.requires_grad for p in tts.model.parameters()
        ]
        if not result["hooks_restored"] or not result["parameter_flags_restored"]:
            result["status"] = "failed_cleanup"
        runner.write_json(output / "qualification.json", result)
        gc.collect()
        torch.cuda.empty_cache()
    return result
