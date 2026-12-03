"""Preregistered multi-objective selection around beta=.35 (research only).

Positive gain means lower mean teacher-forced loss or greater correct-mark
preference. No scalarized loss can buy a worse short speech or stress axis.
Gradients screen candidates; finite materialized edits and listening are
independent gates. One spectral fallback, no checkpoint export or held-out use.
"""

from __future__ import annotations

import json
import math
import time
from contextlib import contextmanager
from pathlib import Path
from statistics import fmean
from types import SimpleNamespace
from typing import Any

SHORT = ("ru-no", "ru-ladno")
MARKS = ("ru-muka-acute", "ru-muka-final")
FREE_DEV = ("ru-stress-contrast", "ru-plachu-final", "ru-natural-ending")
ANCHOR = 0.35
STEP = 0.15
EPS = 1e-8
CONTROL_SEED = 260312
EXPECTED_COUNTS = {"free": 0, "development": 0}


def select(probe: dict) -> dict:
    """Return all signed alternatives, the Pareto survivor or one fallback lead."""
    names = probe["signed_gate_order"]
    if (
        probe["status"] != "pass"
        or not probe["hooks_and_flags_restored"]
        or not names
        or len(set(names)) != len(names)
    ):
        raise ValueError("qualified diagnostics and unique gate identities required")
    axes: dict[str, list[float]] = {}

    def vector(items: Any, *, sign: int = -1) -> list:
        rows = list(items)
        if not rows or any(len(row) != len(names) for row in rows):
            raise ValueError("incomplete signed gradient rows")
        return [sign * fmean(values) for values in zip(*rows, strict=True)]

    def row(case: str, decision: int, key: str) -> list:
        return probe["scores"]["beta035/" + case]["derivatives"][str(decision)][key][
            "signed"
        ]

    for case in SHORT:
        for key in ("talker_audio_nll", "residual_nll"):
            axes[case + "/" + key] = vector(row(case, i, key) for i in range(3))
    axes["continue_nll"] = vector(
        row(case, i, "continue_nll") for case in SHORT for i in range(3)
    )
    axes["end_eos_nll"] = vector(
        row(case, {"ru-no": 11, "ru-ladno": 12}[case], "end_eos_nll") for case in SHORT
    )
    for case in MARKS:
        margins = probe["stress_margin_wrong_minus_correct"][case]
        a = margins["talker_audio_nll_signed_margin"]
        b = margins["residual_nll_signed_margin"]
        axes["stress/" + case] = vector(
            [[x + 0.3 * y for x, y in zip(a, b, strict=True)]], sign=1
        )
    if not all(math.isfinite(x) for vs in axes.values() for x in vs):
        raise ValueError("nonfinite selection gradient")
    scales = {k: max(max(map(abs, vs)), EPS) for k, vs in axes.items()}
    screen = []
    for idx, name in enumerate(names):
        for sign in (-1, 1):
            gains = {k: sign * vs[idx] for k, vs in axes.items()}
            normalized = {k: v / scales[k] for k, v in gains.items()}
            eligible = (
                min(gains.values()) >= -EPS
                and any(v > EPS for k, v in gains.items() if k.startswith("ru-"))
                and any(v > EPS for k, v in gains.items() if k.startswith("stress/"))
            )
            # Spectral fallback tests a real trade-off, not an EOS-sensitive
            # but otherwise inert matrix. Balance speech/stress influence.
            speech = [v for k, v in normalized.items() if k.startswith("ru-")]
            stress = [v for k, v in normalized.items() if k.startswith("stress/")]
            opposite = max(
                (min(abs(a), abs(b)) for a in speech for b in stress if a * b < 0),
                default=0.0,
            )
            screen.append(
                {
                    "name": name,
                    "sign": sign,
                    "admitted": eligible,
                    "gains": gains,
                    "min_normalized_gain": min(normalized.values()),
                    "mean_normalized_gain": fmean(normalized.values()),
                    "speech_stress_conflict": opposite,
                }
            )
    ranked = sorted(
        (r for r in screen if r["admitted"]),
        key=lambda r: (
            -r["min_normalized_gain"],
            -r["mean_normalized_gain"],
            r["name"],
            r["sign"],
        ),
    )
    lead = min(screen, key=lambda r: (-r["speech_stress_conflict"], r["name"]))
    return {
        "axes": list(axes),
        "scales": scales,
        "screen": screen,
        "selected": ranked[0] if ranked else None,
        "fallback_projection": (
            lead["name"]
            if not ranked and lead["speech_stress_conflict"] > EPS
            else None
        ),
        "step": STEP,
        "anchor": ANCHOR,
        "quality": "not_assessed",
    }


def spectral_basis(b: Any, a: Any, scale: float) -> tuple:
    """Economy QR and only rank-by-rank SVD of scale * B @ A; both factors on CPU."""
    import torch  # type: ignore[import-not-found]

    if (
        not math.isfinite(scale)
        or not scale > 0
        or a.ndim != 2
        or b.ndim != 2
        or b.shape[1] != a.shape[0]
        or not 1 <= a.shape[0] <= min(b.shape[0], a.shape[1])
        or not torch.isfinite(b).all()
        or not torch.isfinite(a).all()
    ):
        raise ValueError("invalid real LoRA factors")
    qb, rb = torch.linalg.qr(
        b.detach().to(device="cpu", dtype=torch.float64), mode="reduced"
    )
    qa, ra = torch.linalg.qr(
        a.detach().T.to(device="cpu", dtype=torch.float64), mode="reduced"
    )
    core = (rb @ ra.T) * scale
    u, s, vh = torch.linalg.svd(core, full_matrices=False)
    if not s[-1] > 1e-10 * s[0] or (
        len(s) > 1 and torch.any(s[:-1] - s[1:] <= 1e-8 * s[0])
    ):
        raise ValueError("singular directions are degenerate: no identifiable edit")
    torch.testing.assert_close((u * s) @ vh, core, rtol=1e-10, atol=1e-10)
    return (qb @ u).float().contiguous(), s.float(), (vh @ qa.T).float().contiguous()


@contextmanager
def directional_gates(model: Any, name: str, basis: tuple):
    """Freeze parameters; rank-many linear gates on one matrix, always restored."""
    import torch  # type: ignore[import-not-found]

    module = model.get_submodule(name.removesuffix(".weight"))
    u, s, vh = (x.to(module.weight.device) for x in basis)
    if not isinstance(module, torch.nn.Linear) or module.weight.shape != (
        u.shape[0],
        vh.shape[1],
    ):
        raise ValueError("wrong matrix for spectral directions")
    gates = torch.zeros_like(s, requires_grad=True)

    def observe(_module: Any, args: Any, value: Any) -> Any:
        projection = torch.nn.functional.linear(args[0].float(), vh)
        change = torch.nn.functional.linear(projection * (gates * s), u)
        return (value.float() + change).to(value.dtype)

    names = [f"{name}#s{i:02d}" for i in range(len(s))]
    flags = [(p, p.requires_grad) for p in model.parameters()]
    handle = None
    try:
        for p, _ in flags:
            p.requires_grad_(False)
        handle = module.register_forward_hook(observe)
        yield SimpleNamespace(gates=gates, names=names)
    finally:
        if handle is not None:
            handle.remove()
        for p, enabled in flags:
            p.requires_grad_(enabled)


def materialize(
    base: Any,
    b: Any,
    a: Any,
    scale: float,
    movement: float,
    basis: tuple | None,
    direction: int | None,
) -> Any:
    """Compute from immutable Base in FP32, round once to the resident dtype."""
    if not math.isfinite(movement):
        raise ValueError("finite movement required")
    delta = (b.float() @ a.float()) * scale
    if direction is None:
        return (base.float() + delta * (ANCHOR + movement)).to(base.dtype)
    if basis is None or not 0 <= direction < len(basis[1]):
        raise ValueError("unavailable singular direction")
    u, s, vh = basis
    anchor = base.float() + ANCHOR * delta
    return (
        anchor
        + (movement * s[direction])
        * (u[:, direction : direction + 1] @ vh[direction : direction + 1])
    ).to(base.dtype)


def configurations(keys: Any, groups: dict) -> dict:
    from qwen_codebook_campaign import configurations as w1_configs

    return w1_configs(keys, groups)


def trajectory_schedule(cases: list, development: list) -> list:
    del cases, development
    return []


def validate_plan(plan: dict, original: dict, legacy: Any) -> list:
    from qwen_codebook_campaign import validate_plan as validate_w1

    short = validate_w1(plan, original, legacy)
    spec = plan["codebook_followup"]
    if (
        spec["mode"] not in {"spectral", "materialize"}
        or spec["mode"] == "spectral"
        and spec["window2"] is not None
        or spec["settings"] != settings()
    ):
        raise ValueError("unapproved follow-up selection, cases or control")
    return short


def settings() -> dict:
    """Data-independent contract copied into each follow-up plan before execution."""
    return {
        "anchor": ANCHOR,
        "step": STEP,
        "abs_gradient_floor": EPS,
        "short_decisions": [0, 1, 2],
        "stress_from_end": 5,
        "stress_sub_weight": 0.3,
        "materialized_states": ["no-op", "selected", "reverse", "matched-random"],
        "control_seed": CONTROL_SEED,
        "realized_norm_rtol": 0.03,
        "max_spectral_matrices": 1,
        "spectral_rank": 16,
        "free_cases": [*SHORT, *FREE_DEV],
        "development_free_seed": 72,
        "validation_case": "ru-plachu-final",
        "validation_seed": 65,
        "validation_trace_sha256": (
            "2ec0df36c17f3259127e98f19e7cac464f77d3f57dfdd02b908641dd6523526f"
        ),
        "validation_codes_sha256": (
            "d683f23cfac6460f53ee7034f941269d8bf96378eaa9a255f07a88667422fec1"
        ),
        "constraints": [
            "two case-wise audio NLL gains",
            "two case-wise residual NLL gains",
            "pooled continuation NLL gain",
            "pooled natural EOS NLL gain",
            "two wrong-minus-correct marked-audio margin gains",
        ],
        "rank": "max worst normalized gain, mean normalized gain, name then sign",
        "fallback": "largest min opposing normalized speech/stress slope, then name",
        "speech_quality": "not_assessed",
    }


def _bound(root: Path, entry: dict) -> tuple[Path, dict]:
    from lora_beta_pilot import sha256_file

    path = (root / entry["path"]).resolve(strict=True)
    if (
        root / ".tmp" / "base-acceptance" not in path.parents
        or sha256_file(path) != entry["sha256"]
    ):
        raise ValueError("follow-up source not bound to exact accepted evidence")
    value = json.loads(path.read_text(encoding="utf-8"))
    if (
        value.get("status") != "completed_hybrid_lora_campaign_not_speech_acceptance"
        or not value.get("base_restored")
        or not value.get("baseline_after_restore_exact")
    ):
        raise ValueError("previous campaign did not finish and restore Base")
    return path, value


def _resolve(root: Path, plan: dict) -> tuple:
    from lora_beta_pilot import sha256_file
    from qwen_codebook_campaign import LAYERS, PROJECTIONS

    settings_ = plan["codebook_followup"]
    _, w1 = _bound(root, settings_["window1"])
    w1_score = w1["codebooks"]
    old_plan = Path(w1["plan"]["path"])
    if (sha256_file(old_plan) != w1["plan"]["sha256"]
            or json.loads(old_plan.read_text("utf-8")) != json.loads(
                (Path(__file__).parents[1] / "docs/cmp50hx-research"
                 / "astra-codebook-window1-plan-20261203.json").read_text("utf-8"))
            or w1_score["signed_gate_order"] != sorted(
                f"talker.model.layers.{layer}.{proj}.weight"
                for layer in LAYERS for proj in PROJECTIONS)):
        raise ValueError("unrecognized first window protocol or signed matrix order")
    result = select(w1_score)
    pick = result["selected"]
    target = pick["name"] if pick is not None else result["fallback_projection"]
    direction = None
    expected_basis = None
    if settings_["window2"] is not None:
        _, w2 = _bound(root, settings_["window2"])
        spectral = w2["codebook_followup"]
        if (
            pick is not None
            or spectral["mode"] != "spectral"
            or spectral["window1"] != settings_["window1"]
            or spectral["tensor"] != target
            or spectral["status"] != "pass"
        ):
            raise ValueError("spectral evidence not derived from this fallback/anchor")
        probe = spectral["diagnostics"]
        expected_basis = spectral["spectral_basis"]
        if probe["signed_gate_order"] != [f"{target}#s{i:02d}" for i in range(16)]:
            raise ValueError("unexpected spectral gate identities")
        result = select(probe)
        pick = result["selected"]
        if pick is not None:
            direction = probe["signed_gate_order"].index(pick["name"])
    if target is None or (settings_["mode"] == "materialize") != (pick is not None):
        raise ValueError("no preregistered admission for requested GPU operation")
    return target, direction, pick, result, expected_basis, w1_score


def _spectral(ctx: dict, target: str, basis: tuple, w1: dict, result: dict) -> None:
    import torch  # type: ignore[import-not-found]
    from qwen_codebook_campaign import (
        _derivatives,
        _hidden,
        _replay_hidden,
        _teachers,
        stress_margin,
    )
    from qwen_predictor_probe import predictor_logits, residual_nll
    from research_qwen_gradients import DecoderInputTape

    tts, talker = ctx["tts"], ctx["tts"].model.talker
    teachers = _teachers(ctx["root"], ctx["plan"])
    cells = [
        (case["name"], case, ctx["histories"]["base", case["name"]])
        for case in ctx["cases"]
    ]
    for name in MARKS:
        cells.extend(
            (name + "-text-" + text, teachers[text][0], teachers[name][2])
            for text in MARKS
        )
    scores: dict[str, Any] = {}
    diagnostics = {
        "status": "running",
        "scores": scores,
        "signed_gate_order": [f"{target}#s{i:02d}" for i in range(16)],
    }
    result["diagnostics"] = diagnostics
    for label, case, history in cells:
        ctx["admit"]()
        directory = ctx["output"] / ("fixed-beta035-" + label)
        with DecoderInputTape(talker, max_calls=history.frames + 1) as tape:
            run = ctx["runner"].trajectory(
                tts,
                ctx["prompt"],
                case,
                ctx["generation"],
                directory,
                observed=True,
                history=history,
            )
        prior = w1["scores"]["beta035/" + label]
        ctx["early"].require_saved_equal(directory, Path(prior["trace"]["path"]).parent)
        hidden = _hidden(directory, talker, history.frames)
        codes = history.values.long()
        expected_indices = (
            {0, 1, 2, history.frames} if label in SHORT else {history.frames - 5}
        )
        if expected_indices != {int(k) for k in prior["derivatives"]}:
            raise ValueError("spectral contexts differ from the qualified screen")
        with directional_gates(tts.model, target, basis) as gates:
            records = {}
            for idx in sorted(expected_indices):
                ctx["admit"]()
                frame = codes[idx : idx + 1].to(next(talker.parameters()).device)
                expected = None
                if len(frame):
                    with torch.no_grad():
                        expected = predictor_logits(
                            talker, hidden[idx : idx + 1].to(frame.device), frame
                        ).cpu()
                records[str(idx)] = _derivatives(
                    talker,
                    tape,
                    idx,
                    hidden[idx],
                    run["logits"][idx],
                    codes,
                    gates,
                    expected,
                    None,
                    None,
                )
            if label == SHORT[0]:
                axis = records["0"]["residual_nll"]["signed"]
                k = max(range(16), key=lambda i: abs(axis[i]))
                values = []
                frame = codes[:1].to(next(talker.parameters()).device)
                with torch.no_grad():
                    try:
                        for offset in (-0.25, 0.25):
                            gates.gates[k] = offset
                            _, h = _replay_hidden(talker, tape, 0)
                            values.append(
                                float(
                                    residual_nll(
                                        predictor_logits(talker, h, frame), frame
                                    ).mean()
                                )
                            )
                    finally:
                        gates.gates.zero_()
                fd = (values[1] - values[0]) / 0.5
                diagnostics["finite_difference"] = {
                    "direction": k,
                    "step": 0.25,
                    "side_values": values,
                    "central": fd,
                    "autograd": axis[k],
                }
                if not math.isfinite(fd) or abs(fd - axis[k]) > 0.25 + 0.30 * max(
                    abs(axis[k]), abs(fd)
                ):
                    raise ValueError(
                        "spectral finite difference exceeds exploratory tolerance"
                    )
        scores["beta035/" + label] = {
            "derivatives": records,
            "trace": ctx["runner"].artifact(directory / "trace.json"),
        }
        ctx["save"]()
    diagnostics["stress_margin_wrong_minus_correct"] = {}
    for i, name in enumerate(MARKS):
        positive, negative = (
            "beta035/" + name + "-text-" + other for other in (name, MARKS[1 - i])
        )
        diagnostics["stress_margin_wrong_minus_correct"][name] = stress_margin(
            {**scores[positive], "frames": w1["scores"][positive]["frames"]},
            {**scores[negative], "frames": w1["scores"][negative]["frames"]},
        )
    diagnostics["status"] = "pass"


def _materialized(
    ctx: dict,
    target: str,
    direction: int | None,
    sign: int,
    basis: tuple | None,
    w1: dict,
    result: dict,
) -> None:
    import numpy as np
    import torch  # type: ignore[import-not-found]
    from lora_beta_pilot import sha256_file
    from qwen_codebook_campaign import _hidden, _score
    from qwen_targeted_interventions import (
        norm_matched_replacement,
        verify_scoped_weights,
    )
    from research_qwen_interventions import ReversibleWeightEdit
    from research_qwen_replay import MatchedHistory
    from source_lab_identity import resident_tensor_identity

    pilot = ctx["pilot"]
    b, a = pilot._factors[target]
    base = pilot._originals[target]
    scale = pilot.provenance["scale"]
    model = ctx["tts"].model
    anchor = {k: resident_tensor_identity(v) for k, v in model.state_dict().items()}
    no_op = materialize(base, b, a, scale, 0, basis, direction)
    if resident_tensor_identity(no_op) != anchor[target]:
        raise ValueError(
            "direct materialization does not recover the exact beta=.35 anchor"
        )
    selected = materialize(base, b, a, scale, sign * STEP, basis, direction)
    change = selected.float() - no_op.float()
    if not torch.isfinite(change).all() or not change.norm().item() > 0:
        raise ValueError("proposed edit is nonfinite or vanishes after BF16 rounding")
    check = settings()
    directory = (
        ctx["root"]
        / ".tmp/base-acceptance/astra-lora-refinement-cmp50hx-20261201"
        / "run-001/campaign/development-beta035-ru-plachu-final"
    )
    trace = directory / "trace.json"
    code_path = directory / "complete-codes.npy"
    if (
        sha256_file(trace) != check["validation_trace_sha256"]
        or sha256_file(code_path) != check["validation_codes_sha256"]
    ):
        raise ValueError("independent development teacher changed")
    good = json.loads(trace.read_text("utf-8"))["case"]
    if good["text"] != "Я плачу́ по счёту." or good["seed"] != 65:
        raise ValueError("unexpected independent stress teacher text")
    wrong = {**good, "text": "Я пла́чу по счёту."}
    hist = MatchedHistory(np.load(code_path, allow_pickle=False))
    corpus = json.loads(
        (Path(__file__).parents[1] / ctx["plan"]["development_manifest"]).read_text(
            "utf-8"
        )
    )
    cases = ctx["cases"] + [
        {**next(c for c in corpus if c["name"] == name), "seed": 72}
        for name in FREE_DEV
    ]
    prefill: dict = {}
    oracle = {
        row["case"]: Path(row["trace"]["path"]).parent
        for row in w1["free"]
        if row["state"] == "beta035"
    }
    talker = model.talker
    states = {}
    result["states"] = states
    for state in check["materialized_states"]:
        ctx["admit"]()
        record: dict[str, Any] = {
            "free": [],
            "validation": {},
            "listening": "not_assessed",
        }
        states[state] = record
        if state == "matched-random":
            value, record["norm_control"] = norm_matched_replacement(
                no_op, change, seed=CONTROL_SEED, tolerance=0.03
            )
        elif state == "reverse":
            value = materialize(base, b, a, scale, -sign * STEP, basis, direction)
        else:
            value = no_op if state == "no-op" else selected
        record["tensor"] = target
        record["weight"] = resident_tensor_identity(value)
        record["realized_change_norm"] = float((value.float() - no_op.float()).norm())
        with ReversibleWeightEdit(
            model, {target: value}, mode="replace", max_backup_bytes=64 * 1024**2
        ) as edit:
            record["verified"] = verify_scoped_weights(model, anchor, {target: value})
            for case in cases:
                ctx["admit"]()
                name = case["name"]
                path = ctx["output"] / f"free-{state}-{name}"
                run = ctx["runner"].trajectory(
                    ctx["tts"],
                    ctx["prompt"],
                    case,
                    ctx["generation"],
                    path,
                    observed=True,
                )
                if state == "no-op":
                    prefill[name] = run["inputs"][0]
                    if name in SHORT:
                        ctx["early"].require_saved_equal(path, oracle[name])
                elif prefill[name] != run["inputs"][0]:
                    raise ValueError("changed free input conditioning")
                record["free"].append(
                    {
                        "case": case,
                        "frames": len(run["codes"]),
                        "stop": run["receipt"]["stop"],
                        "trace": ctx["runner"].artifact(path / "trace.json"),
                    }
                )
                ctx["save"]()
            for label, case in (("correct", good), ("wrong", wrong)):
                ctx["admit"]()
                path = ctx["output"] / f"validation-{state}-{label}"
                run = ctx["runner"].trajectory(
                    ctx["tts"],
                    ctx["prompt"],
                    case,
                    ctx["generation"],
                    path,
                    observed=True,
                    history=hist,
                )
                if state == "no-op" and label == "correct":
                    ctx["early"].require_saved_equal(path, directory)
                rows, _ = _score(
                    talker,
                    hist.values.long(),
                    run,
                    _hidden(path, talker, hist.frames),
                    ctx["plan"]["codebooks"],
                    None,
                    set(),
                    None,
                    None,
                    ctx["deadline"],
                    check_fd=False,
                )
                frames = rows["frames"]
                record["validation"][label] = {
                    "case": case,
                    "forced_history": hist.summary(),
                    "trace": ctx["runner"].artifact(path / "trace.json"),
                    "parity": rows["parity"],
                    "talker_audio_nll": fmean(
                        f["talker_audio_nll"] for f in frames[:-1]
                    ),
                    "residual_nll": fmean(
                        fmean(f["residual_nll_by_book"]) for f in frames[:-1]
                    ),
                    "continue_nll": fmean(f["continue_nll"] for f in frames[:-1]),
                    "end_eos_nll": frames[-1]["end_eos_nll"],
                }
            v = record["validation"]
            record["wrong_minus_correct_margin"] = {
                name: v["wrong"][name] - v["correct"][name]
                for name in (
                    "talker_audio_nll",
                    "residual_nll",
                    "continue_nll",
                    "end_eos_nll",
                )
            }
        if not edit.restored:
            raise ValueError(
                "selected weight not restored on leaving materialized scope"
            )
        verify_scoped_weights(model, anchor, {})
        record["beta_restored"] = True
        ctx["save"]()


def run_campaign(**ctx: Any) -> dict:
    from qwen_gradient_qualification import hook_inventory
    from source_lab_identity import resident_tensor_identity

    target, direction, pick, selection, previous_basis, w1 = _resolve(
        ctx["root"], ctx["plan"])
    spec = ctx["plan"]["codebook_followup"]
    pilot, model = ctx["pilot"], ctx["tts"].model
    hooks = hook_inventory(model)
    flags = [p.requires_grad for p in model.parameters()]
    result: dict[str, Any] = {
        "status": "running",
        "mode": spec["mode"],
        "tensor": target,
        "direction": direction,
        "selection": selection,
        "window1": spec["window1"],
        "window2": spec["window2"],
        "listening": "not_assessed",
    }

    def admit() -> None:
        if time.monotonic() >= ctx["deadline"]:
            raise TimeoutError("codebook follow-up soft deadline")

    def save() -> None:
        ctx["runner"].write_json(ctx["output"] / "followup.json", result)

    ctx.update(admit=admit, save=save)
    ctx["output"].mkdir(parents=True, exist_ok=False)
    try:
        admit()
        basis = None
        if spec["mode"] == "spectral" or direction is not None:
            b, a = pilot._factors[target]
            basis = spectral_basis(b, a, pilot.provenance["scale"])
            if len(basis[1]) != 16:
                raise ValueError("expected rank 16")
            result["singular_values"] = basis[1].tolist()
            result["spectral_basis"] = [resident_tensor_identity(v) for v in basis]
            if (previous_basis is not None
                    and result["spectral_basis"] != previous_basis):
                raise ValueError("CPU spectral basis differs from the frozen probe")
        with pilot.selective(default=ANCHOR):
            result["beta_identity"] = ctx["legacy"].verify_weight_state(
                pilot, ctx["configs"]["beta035"], ctx["identities"]
            )
            if spec["mode"] == "spectral":
                assert basis is not None
                _spectral(ctx, target, basis, w1, result)
            else:
                _materialized(ctx, target, direction, pick["sign"], basis, w1, result)
        result["status"] = "pass"
    except TimeoutError as exc:
        result.update(status="partial_soft_deadline", error=str(exc))
    except Exception as exc:
        result.update(status="failed", error=f"{type(exc).__name__}: {exc}")
        raise
    finally:
        try:
            pilot.restore_and_verify()
            result["base_identity"] = ctx["legacy"].verify_weight_state(
                pilot, ctx["configs"]["base"], ctx["identities"]
            )
            restored = hook_inventory(model) == hooks and flags == [
                p.requires_grad for p in model.parameters()
            ]
            if not restored:
                raise ValueError("follow-up hook/parameter flag restoration failed")
            result["hooks_and_flags_restored"] = True
            if spec["mode"] == "spectral" and result["status"] == "pass":
                result["diagnostics"]["hooks_and_flags_restored"] = True
                result["spectral_screen"] = select(result["diagnostics"])
        except Exception:
            result["status"] = "failed_restore_or_postflight"
            raise
        finally:
            save()
    return result


def build_plan(
    root: Path, window1: Path, window2: Path | None
) -> tuple[dict, dict | None]:
    """Derive the next protocol from hash-bound evidence or return no operation."""
    from lora_beta_pilot import sha256_file

    def binding(path: Path) -> dict:
        resolved = path.resolve(strict=True)
        return {
            "path": resolved.relative_to(root).as_posix(),
            "sha256": sha256_file(resolved),
        }

    base = (
        Path(__file__).parents[1]
        / "docs/cmp50hx-research/astra-codebook-window1-plan-20261203.json"
    )
    plan = json.loads(base.read_text(encoding="utf-8"))
    spec: dict[str, Any] = {
        "window1": binding(window1),
        "window2": None,
        "settings": settings(),
    }
    _, previous = _bound(root, spec["window1"])
    executed_plan = Path(previous["plan"]["path"])
    if (previous["plan"]["sha256"] != sha256_file(executed_plan)
            or json.loads(executed_plan.read_text("utf-8")) != plan):
        raise ValueError("unrecognized first window protocol")
    selection = select(previous["codebooks"])
    if window2 is not None:
        spec["window2"] = binding(window2)
        _, second = _bound(root, spec["window2"])
        if (
            selection["selected"] is not None
            or second["codebook_followup"]["mode"] != "spectral"
            or second["codebook_followup"]["window1"] != spec["window1"]
        ):
            raise ValueError("ineligible spectral branch")
        selection = select(second["codebook_followup"]["diagnostics"])
    if selection["selected"] is not None:
        mode = "materialize"
        question = ("Does one materialized edit improve speech/stress versus beta=.35, "
                    "its reverse and a realized-norm random control?")
    elif window2 is None and selection["fallback_projection"] is not None:
        mode = "spectral"
        question = ("Do 16 singular directions of the one selected trade-off tensor "
                    "separate healthy speech and marked-audio objectives?")
    else:
        return selection, None
    spec["mode"] = mode
    plan.update(
        campaign="all-codebooks-followup-v1",
        codebook_followup=spec,
        question=question,
        scope="Development only. No exports, held-out or automatic speech verdict.",
        stop_conditions=[
            "Stop on identity, qualified-history, score or restore mismatch, "
            "degenerate directions or failed finite difference; enforce resource caps. "
            "No admitted direction ends this selection branch."
        ],
    )
    _resolve(root, plan)
    return selection, plan


if __name__ == "__main__":
    import argparse

    parser = argparse.ArgumentParser(
        description="Emit frozen next window JSON or a no-admission decision; no GPU."
    )
    parser.add_argument("--workspace", type=Path, required=True)
    parser.add_argument(
        "--window1", type=Path, required=True, help="first outer campaign/results.json"
    )
    parser.add_argument(
        "--window2", type=Path, help="optional outer spectral campaign/results.json"
    )
    options = parser.parse_args()
    screen, next_plan = build_plan(
        options.workspace.resolve(strict=True), options.window1, options.window2
    )
    print(
        json.dumps(
            next_plan
            if next_plan is not None
            else {"status": "stop_no_admission", "selection": screen},
            indent=2,
            ensure_ascii=False,
        )
    )
