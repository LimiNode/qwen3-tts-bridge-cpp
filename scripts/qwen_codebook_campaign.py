"""Healthy-history diagnostics on all 16 codebooks; never export weights.

Dispatch through run-qwen-lora-hybrids.py for the existing verified loader,
aligned original ICL, isolated sampler, model identity and restoration checks.
Only trajectories explicitly marked free can supply a listening candidate.
"""

from __future__ import annotations

import json
import time
from pathlib import Path
from typing import Any

EXPECTED_COUNTS = {"free": 0, "development": 0}  # this module owns its schedule
STRESS = ("ru-muka-acute", "ru-muka-final")
ANCHORS = ["base", "beta035"]
LAYERS = [0, 1, 7, 14, 21, 27]
PROJECTIONS = ["self_attn.o_proj", "mlp.gate_proj"]


def configurations(keys: Any, groups: dict) -> dict:
    from qwen_lora_refinement import configurations as refinement

    return {"beta035": refinement(keys, groups)["beta035"]}


def trajectory_schedule(cases: list, development: list) -> list:
    del cases, development
    return []


def validate_plan(plan: dict, original: dict, legacy: Any) -> list:
    from lora_beta_pilot import sha256_file

    short = legacy.validate_plan(
        {
            **plan,
            "states": list(legacy.STATES),
            "active_targets": legacy.ACTIVE_TARGETS,
        },
        original,
    )
    spec = plan["codebooks"]
    corpus = Path(__file__).parents[1] / plan["development_manifest"]
    if (
        plan["states"]
        or plan["active_targets"]
        or plan["development_cases"]
        or sha256_file(corpus) != plan["development_manifest_sha256"]
        or spec["anchors"] != ANCHORS
        or spec["continued_decisions"] != [0, 1, 2]
        or spec["gradient_layers"] != LAYERS
        or spec["gradient_projections"] != PROJECTIONS
        or spec["parity_max_abs_logit"] != 0.5
        or spec["parity_max_abs_target_logprob"] != 0.25
        or spec["stress_gradient_from_end"] != 5
        or set(spec["stress_donors"]) != set(STRESS)
    ):
        raise ValueError("all-codebook protocol differs from frozen diagnostic scope")
    return short


def _hidden(directory: Path, talker: Any, frame_count: int) -> Any:
    import numpy as np
    import torch

    with np.load(directory / "scores.npz", allow_pickle=False) as scores:
        raw = torch.from_numpy(scores["normalized_hidden"])
    width = talker.config.hidden_size
    if raw.dtype != torch.uint8 or tuple(raw.shape) != (
        frame_count + 1,
        1,
        1,
        2 * width,
    ):
        raise ValueError("missing BF16 pre-decision hidden or terminal row")
    return raw.view(torch.bfloat16).reshape(frame_count + 1, 1, width)


def _nll_terms(row: Any, eos: int, vocab: int, target: int | None) -> dict:
    import torch
    from research_qwen_gradients import eos_log_odds

    odds = eos_log_odds(row, eos, range(vocab))
    if target is None:
        return {"end_eos_nll": torch.nn.functional.softplus(-odds)}
    if not 0 <= target < vocab:
        raise ValueError("codebook zero target is not an audio code")
    return {
        "continue_nll": torch.nn.functional.softplus(odds),
        "talker_audio_nll": -row[:vocab].float().log_softmax(-1)[target],
    }


def _replay_hidden(talker: Any, tape: Any, index: int) -> tuple:
    # Capture the exact differentiable head input (after final RMSNorm).
    from research_qwen_gradients import forward_tape

    current: list = []

    def observe(_module: Any, args: Any) -> None:
        current[:] = [args[0][:, -1:, :]]

    hook = talker.codec_head.register_forward_pre_hook(observe)
    try:
        row = forward_tape(talker, tape, index)
    finally:
        hook.remove()
    if len(current) != 1:
        raise ValueError("no differentiable pre-c0 hidden captured")
    return row, current[0]


def _derivatives(
    talker: Any,
    tape: Any,
    index: int,
    hidden: Any,
    raw: Any,
    codes: Any,
    gates: Any,
    expected_sub: Any,
    donor_sub: Any,
    donor_row: Any,
    *,
    check_fd: bool = False,
) -> dict:
    import torch
    from qwen_predictor_probe import predictor_logits, residual_kl, residual_nll
    from research_qwen_gradients import audio_kl

    row, h = _replay_hidden(talker, tape, index)
    if not torch.equal(row.detach().cpu(), raw) or not torch.equal(
        h.detach().cpu(), hidden.reshape_as(h).cpu()
    ):
        raise ValueError("zero additional gate: real Talker hidden/raw scores differ")
    eos = talker.config.codec_eos_token_id
    vocab = talker.config.code_predictor_config.vocab_size
    frame = codes[index : index + 1].to(h.device)
    losses = _nll_terms(row, eos, vocab, int(frame[0, 0]) if len(frame) else None)
    if len(frame):
        sub = predictor_logits(talker, h, frame)
        if not torch.equal(sub.detach().cpu(), expected_sub):
            raise ValueError("zero additional gate changes fixed-frame residual logits")
        losses["residual_nll"] = residual_nll(sub, frame).mean()
        if donor_sub is not None:
            losses["residual_kl"] = residual_kl(donor_sub, sub).mean()
        if donor_row is not None:
            losses["audio_kl"] = audio_kl(donor_row, row, eos, range(vocab))
    result: dict[str, Any] = {}
    for j, (name, loss) in enumerate(losses.items()):
        (grad,) = torch.autograd.grad(
            loss, gates.gates, retain_graph=j < len(losses) - 1
        )
        if not torch.isfinite(grad).all() or not torch.isfinite(loss):
            raise ValueError("nonfinite all-codebook loss/derivative")
        result[name] = {"value": float(loss.detach()), "signed": grad.detach().tolist()}
    if check_fd:
        # A non-EOS objective with a real gradient through the frozen Predictor.
        pos = gates.names.index("talker.model.layers.1.mlp.gate_proj.weight")
        step = 0.25
        try:
            with torch.no_grad():
                values = []
                for sign in (-1, 1):
                    gates.gates[pos] = sign * step
                    _, h = _replay_hidden(talker, tape, index)
                    values.append(
                        float(
                            residual_nll(
                                predictor_logits(talker, h, frame), frame
                            ).mean()
                        )
                    )
        finally:
            with torch.no_grad():
                gates.gates.zero_()
        fd = (values[1] - values[0]) / (2 * step)
        ad = result["residual_nll"]["signed"][pos]
        result["finite_difference"] = {
            "metric": "residual_nll",
            "tensor": gates.names[pos],
            "step": step,
            "negative_positive": values,
            "central": fd,
            "autograd": ad,
            "within_exploratory_tolerance": abs(fd - ad)
            <= 0.25 + 0.30 * max(abs(fd), abs(ad)),
        }
    return result


def _score(
    talker: Any,
    codes: Any,
    run: dict,
    hidden: Any,
    spec: dict,
    donor: Any,
    gradient_indices: set[int],
    gates: Any,
    tape: Any,
    deadline: float,
    *,
    check_fd: bool,
) -> tuple:
    import torch
    from qwen_predictor_probe import (
        predictor_logits,
        predictor_parity,
        residual_kl,
        residual_nll,
    )
    from research_qwen_gradients import audio_kl

    device = next(talker.parameters()).device
    vocab = talker.config.code_predictor_config.vocab_size
    eos = talker.config.codec_eos_token_id
    result: dict[str, Any] = {"frames": [], "derivatives": {}, "parity": None}
    baseline = {"sub": [], "row": run["logits"], "hidden": hidden}
    for i, raw in enumerate(run["logits"]):
        if time.monotonic() >= deadline:
            raise TimeoutError("codebook diagnostics soft deadline")
        frame = codes[i : i + 1].to(device)
        terms = _nll_terms(raw, eos, vocab, int(frame[0, 0]) if len(frame) else None)
        record: dict[str, Any] = {
            "decision": i,
            **{k: float(v) for k, v in terms.items()},
        }
        sub_cpu = None
        with torch.no_grad():
            if len(frame):
                sub = predictor_logits(talker, hidden[i : i + 1].to(device), frame)
                sub_cpu = sub.cpu()
                baseline["sub"].append(sub_cpu)
                nll = residual_nll(sub, frame)
                record["residual_nll_by_book"] = nll[0].tolist()
                if i == 0:
                    seq = predictor_logits(
                        talker, hidden[:1].to(device), frame, sequential=True
                    )
                    parity = predictor_parity(sub, seq)
                    parity["max_abs_target_logprob"] = float(
                        (residual_nll(seq, frame) - nll).abs().max()
                    )
                    result["parity"] = parity
                    if (
                        parity["max_abs_logits"] > spec["parity_max_abs_logit"]
                        or parity["max_abs_target_logprob"]
                        > spec["parity_max_abs_target_logprob"]
                    ):
                        raise ValueError(
                            f"sequential Predictor oracle disagreement: {parity}"
                        )
                if donor is not None:
                    record["residual_kl_by_book"] = residual_kl(donor["sub"][i], sub)[
                        0
                    ].tolist()
                    record["audio_kl"] = float(
                        audio_kl(donor["row"][i], raw, eos, range(vocab))
                    )
                    if i == 0:
                        swap = predictor_logits(
                            talker, donor["hidden"][:1].to(device), frame
                        )
                        if not torch.equal(swap.cpu(), donor["sub"][i]):
                            raise ValueError(
                                "Base hidden swap fails to recover Base residual logits"
                            )
                        record[
                            "fixed_c0_hidden_swap_recovers_base_residual_logits_exact"
                        ] = True
        result["frames"].append(record)
        if i in gradient_indices:
            key = str(i)
            result["derivatives"][key] = _derivatives(
                talker,
                tape,
                i,
                hidden[i],
                raw,
                codes,
                gates,
                sub_cpu,
                donor["sub"][i] if donor is not None and len(frame) else None,
                donor["row"][i] if donor is not None and len(frame) else None,
                check_fd=check_fd and i == 0,
            )
    return result, baseline


def _teachers(root: Path, plan: dict) -> dict:
    import numpy as np
    from lora_beta_pilot import sha256_file
    from research_qwen_replay import MatchedHistory

    corpus = json.loads(
        (Path(__file__).parents[1] / plan["development_manifest"]).read_text("utf-8")
    )
    cases = {case["name"]: case for case in corpus}
    teachers = {}
    for name in STRESS:
        source = plan["codebooks"]["stress_donors"][name]
        directory = (root / source["directory"]).resolve(strict=True)
        if root / ".tmp" / "base-acceptance" not in directory.parents:
            raise ValueError("stress donor is outside the frozen artifact tree")
        trace = directory / "trace.json"
        codes = directory / "complete-codes.npy"
        if (
            sha256_file(trace) != source["trace_sha256"]
            or sha256_file(codes) != source["codes_sha256"]
        ):
            raise ValueError("reviewed stress teacher identity differs")
        case = json.loads(trace.read_text("utf-8"))["case"]
        if case != cases[name] or case["seed"] != 65:
            raise ValueError("stress teacher and corpus case differ")
        teachers[name] = (
            case,
            directory,
            MatchedHistory(np.load(codes, allow_pickle=False)),
        )
    return teachers


def stress_margin(correct: dict, wrong: dict) -> dict:
    """Positive wrong-minus-correct NLL favours the intended mark on fixed audio."""
    import math

    a, b = correct["frames"], wrong["frames"]
    if correct["history"] != wrong["history"]:
        raise ValueError("stress counterfactuals use different target audio")
    if len(a) < 2 or len(a) != len(b):
        raise ValueError("stress contrast requires identical nonempty history lengths")
    frame_terms = {}
    for key in ("talker_audio_nll", "continue_nll", "residual_nll_by_book"):

        def mean(value: Any) -> float:
            return sum(value) / len(value) if isinstance(value, list) else float(value)

        diff = [
            mean(y[key]) - mean(x[key]) for x, y in zip(a[:-1], b[:-1], strict=True)
        ]
        if not all(map(math.isfinite, diff)):
            raise ValueError("nonfinite stress likelihood margin")
        frame_terms[key] = sum(diff) / len(diff)
    if (
        len(correct["derivatives"]) != 1
        or correct["derivatives"].keys() != wrong["derivatives"].keys()
    ):
        raise ValueError("unmatched stress derivative decision")
    idx = next(iter(correct["derivatives"]))
    frame_terms["gradient_decision"] = int(idx)
    for key in ("talker_audio_nll", "continue_nll", "residual_nll"):
        left = correct["derivatives"][idx][key]["signed"]
        right = wrong["derivatives"][idx][key]["signed"]
        frame_terms[key + "_signed_margin"] = [
            y - x for x, y in zip(left, right, strict=True)
        ]
    return frame_terms


def _compare_geometry(source: list, swapped: list) -> list[int]:
    """Same fixed audio and mark placement differ only in text conditioning."""
    changed = []
    for i, (a, b) in enumerate(zip(source, swapped, strict=True)):
        if (
            any(
                a[key] != b[key]
                for key in (
                    "attention_mask",
                    "position_ids",
                    "cache_position",
                    "cache_length_before",
                )
            )
            or a["inputs_embeds"]["shape"] != b["inputs_embeds"]["shape"]
        ):
            raise ValueError("mark swap changed matched attention/cache geometry")
        if a["inputs_embeds"]["sha256"] != b["inputs_embeds"]["sha256"]:
            changed.append(i)
    return changed


def run_campaign(
    *,
    root: Path,
    tts: Any,
    pilot: Any,
    runner: Any,
    early: Any,
    legacy: Any,
    prompt: Any,
    cases: list,
    generation: dict,
    histories: dict,
    controls: dict,
    configs: dict,
    identities: dict,
    plan: dict,
    output: Path,
    deadline: float,
) -> dict:

    from qwen_gradient_qualification import hook_inventory
    from research_qwen_gradients import DecoderInputTape, LoRAGates

    spec = plan["codebooks"]
    teachers = _teachers(root, plan)
    keys = sorted(
        f"talker.model.layers.{layer}.{proj}.weight"
        for layer in LAYERS
        for proj in PROJECTIONS
    )
    factors = {key: pilot._factors[key] for key in keys}
    talker = tts.model.talker
    hooks = hook_inventory(tts.model)
    flags = [p.requires_grad for p in tts.model.parameters()]
    output.mkdir(parents=True, exist_ok=False)
    result: dict[str, Any] = {
        "status": "running",
        "weight_checks": [],
        "free": [],
        "scores": {},
        "signed_gate_order": keys,
        "signed_gate_semantics": "additional LoRA strength around materialized beta035",
        "stress_teacher_sources": spec["stress_donors"],
        "listening": "not_assessed",
    }

    def save() -> None:
        runner.write_json(output / "diagnostics.json", result)

    def admitted() -> None:
        if time.monotonic() >= deadline:
            raise TimeoutError("codebook diagnostics soft deadline")

    donors: dict[str, Any] = {}
    inputs: dict[str, Any] = {}
    try:
        for state in spec["anchors"]:
            admitted()
            config = configs[state]
            with pilot.selective(
                default=config["default"], layer_strengths=config["layer_strengths"]
            ):
                result["weight_checks"].append(
                    {
                        "anchor": state,
                        **legacy.verify_weight_state(pilot, config, identities),
                    }
                )
                for case in cases:
                    admitted()
                    name = case["name"]
                    directory = output / f"free-{state}-{name}"
                    free = runner.trajectory(
                        tts, prompt, case, generation, directory, observed=True
                    )
                    if state == "base":
                        early.require_saved_equal(directory, controls["base", name])
                    result["free"].append(
                        {
                            "state": state,
                            "case": name,
                            "frames": len(free["codes"]),
                            "trace": runner.artifact(directory / "trace.json"),
                        }
                    )
                    save()
                cells = [
                    (
                        case,
                        histories["base", case["name"]],
                        case["name"],
                        controls["base", case["name"]] if state == "base" else None,
                        False,
                    )
                    for case in cases
                ]
                if state == "beta035":
                    for target, (_, source, history) in teachers.items():
                        for mark in STRESS:
                            cells.append(
                                (
                                    teachers[mark][0],
                                    history,
                                    f"{target}-text-{mark}",
                                    source if mark == target else None,
                                    True,
                                )
                            )
                for case, history, label, own, stress in cells:
                    admitted()
                    directory = output / f"fixed-{state}-{label}"
                    with DecoderInputTape(talker, max_calls=history.frames + 1) as tape:
                        run = runner.trajectory(
                            tts,
                            prompt,
                            case,
                            generation,
                            directory,
                            observed=True,
                            history=history,
                        )
                    if (
                        len(tape.steps) != history.frames + 1
                        or len(run["logits"]) != history.frames + 1
                    ):
                        raise ValueError("decision/frame alignment differs")
                    if own is not None:
                        early.require_saved_equal(directory, own)
                    if not stress:
                        if state == "base":
                            inputs[label] = run["inputs"]
                        elif inputs[label] != run["inputs"]:
                            raise ValueError("healthy-history conditioning differs")
                    else:
                        target = label.split("-text-")[0]
                        teacher_trace = teachers[target][1] / "trace.json"
                        geometry = _compare_geometry(
                            json.loads(teacher_trace.read_text("utf-8"))["inputs"],
                            run["inputs"],
                        )
                    normalized = _hidden(directory, talker, history.frames)
                    gate_indices: set[int] = set()
                    if state == "beta035":
                        gate_indices = (
                            {history.frames - spec["stress_gradient_from_end"]}
                            if stress
                            else {*spec["continued_decisions"], history.frames}
                        )
                    with LoRAGates(
                        tts.model, factors, scale=pilot.provenance["scale"]
                    ) as gates:
                        scored, baseline = _score(
                            talker,
                            history.values.long(),
                            run,
                            normalized,
                            spec,
                            donors.get(label),
                            gate_indices,
                            gates,
                            tape,
                            deadline,
                            check_fd=state == "beta035" and label == "ru-no",
                        )
                    if state == "base":
                        donors[label] = baseline
                    result["scores"][state + "/" + label] = {
                        "trace": runner.artifact(directory / "trace.json"),
                        "history": history.summary(),
                        "own_trajectory_exact": own is not None,
                        **scored,
                    }
                    if stress:
                        result["scores"][state + "/" + label][
                            "changed_text_conditioning_steps_vs_correct"
                        ] = geometry
                    save()
                    print(f"codebook diagnostics: {state}/{label} finished", flush=True)
        result["stress_margin_wrong_minus_correct"] = {
            target: stress_margin(
                result["scores"][f"beta035/{target}-text-{target}"],
                result["scores"][f"beta035/{target}-text-{STRESS[1 - i]}"],
            )
            for i, target in enumerate(STRESS)
        }
        fd = result["scores"]["beta035/ru-no"]["derivatives"]["0"]["finite_difference"]
        result["status"] = (
            "pass" if fd["within_exploratory_tolerance"] else "predictor_fd_discrepancy"
        )
    except TimeoutError as exc:
        result.update(status="partial_soft_deadline", error=str(exc))
    except Exception as exc:
        result.update(
            status="failed_qualification", error=f"{type(exc).__name__}: {exc}"
        )
        raise
    finally:
        try:
            pilot.restore_and_verify()
            result["hooks_and_flags_restored"] = hook_inventory(
                tts.model
            ) == hooks and flags == [p.requires_grad for p in tts.model.parameters()]
            if not result["hooks_and_flags_restored"]:
                raise ValueError("codebook-harness hook/flag restoration failed")
        finally:
            save()
    return result
