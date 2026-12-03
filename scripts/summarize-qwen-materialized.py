"""CPU postflight: compare a frozen Jacobian proposal to its finite BF16 controls."""

from __future__ import annotations

import argparse
import hashlib
import json
import math
import runpy
import wave
from pathlib import Path

STATES = ("no-op", "selected", "reverse", "matched-random")
SHORT = ("ru-no", "ru-ladno")
MARKS = ("ru-muka-acute", "ru-muka-final")
TERMS = ("talker_audio_nll", "residual_nll", "continue_nll", "end_eos_nll")
SCOPES = ("sampled", "full")


def close(x: float, y: float, tol: float = 1e-9) -> None:
    if (
        not math.isfinite(x)
        or not math.isfinite(y)
        or not math.isclose(x, y, rel_tol=tol, abs_tol=tol)
    ):
        raise ValueError(f"unmatched quantities: {x} vs {y}")


def qualified(result: dict) -> dict:
    block = result.get("codebook_followup", {})
    if not (
        result.get("status") == "completed_hybrid_lora_campaign_not_speech_acceptance"
        and result.get("baseline_after_restore_exact") is True
        and result.get("base_restored") is True
        and block.get("mode") == "materialize"
        and block.get("status") == "pass"
        and block.get("hooks_and_flags_restored") is True
        and set(block.get("states", {})) == set(STATES)
        and all(block["states"][s].get("beta_restored") is True for s in STATES)
    ):
        raise ValueError("complete restored four-state materialized campaign required")
    return block


def verify_raw(run: dict, cell: dict) -> None:
    """Recompute c0 and both EOS terms from saved raw logits in FP64."""
    import numpy as np

    raw = run["raw"].astype(np.float64)
    ids = run["codes"]
    trace = run["trace"]
    eos = trace["stop"]["eos_token_id"]
    vocab = trace["metrics"][0]["continuation_token_count"]
    history = {
        "sha256": hashlib.sha256(ids.tobytes()).hexdigest(),
        "dtype": f"torch.{ids.dtype}",
        "frames": len(ids),
        "codebooks": ids.shape[1],
    }
    if (
        len(raw) != len(ids) + 1
        or not 0 < vocab <= eos < raw.shape[1]
        or trace["replay"]["history"] != history
        or history != cell["forced_history"]
        or not trace["replay"]["all_codebooks_exact"]
        or trace["case"] != cell["case"]
        or ids.shape[1] != 16
        or any(row["continuation_token_count"] != vocab for row in trace["metrics"])
    ):
        raise ValueError("misaligned forced teacher or raw distribution")
    audio = np.logaddexp.reduce(raw[:, :vocab], axis=1)
    odds = raw[:, eos] - audio
    c0 = audio[:-1] - raw[np.arange(len(ids)), ids[:, 0]]
    for name, pos in (
        ("sampled", cell["sampled_decisions"]),
        ("full", list(range(len(ids)))),
    ):
        for key, value in (
            ("talker_audio_nll", c0[pos].mean()),
            ("continue_nll", np.logaddexp(0, odds[pos]).mean()),
            ("end_eos_nll", np.logaddexp(0, -odds[-1])),
        ):
            close(float(value), cell[name][key], tol=5e-6)


def axes(cells: dict, scope: str) -> tuple[dict, dict]:
    scores = {f"{case}/{k}": -cells[case][scope][k] for case in SHORT for k in TERMS}
    margins = {}
    for i, name in enumerate((*MARKS, "ru-plachu-final")):
        right, wrong = (
            (name + "-text-" + name, name + "-text-" + MARKS[1 - i])
            if i < 2
            else ("validation-correct", "validation-wrong")
        )
        good, bad = cells[right], cells[wrong]
        if (
            good["forced_history"] != bad["forced_history"]
            or good["sampled_decisions"] != bad["sampled_decisions"]
        ):
            raise ValueError("mark contrast on different target history or positions")
        d = {k: bad[scope][k] - good[scope][k] for k in TERMS}
        d["combined"] = d["talker_audio_nll"] + 0.3 * d["residual_nll"]
        margins[name] = d
        if i < 2:
            scores["stress/" + name] = d["combined"]
    return scores, margins


def comparisons(observed: dict, jx: dict, block: dict) -> tuple[dict, list[str]]:
    table, flips = {}, []
    for key, predicted in jx.items():
        row = table[key] = {"predicted_sampled_Jx": predicted}
        for scope in SCOPES:
            base = observed["no-op"][scope][key]
            gains = {s: observed[s][scope][key] - base for s in STATES[1:]}
            for state, value in gains.items():
                close(value, block["states"][state]["actual_gains"][scope][key])
            row[scope] = gains
        v = (row["sampled"]["selected"] - row["sampled"]["reverse"]) / 2
        close(v, block["actual_central_half_difference_along_selected_vector"][key])
        row["sampled_bf16_central_half_difference"] = v
        if (
            key.startswith("stress/")
            and predicted * v < 0
            and min(abs(v), abs(predicted)) >= 0.001
        ):
            flips.append(key)
    return table, flips


def summarize(first: Path, second: Path) -> dict:
    files = Path(__file__).parent
    fit = runpy.run_path(str(files / "summarize-qwen-codebook-fit.py"))
    loader = runpy.run_path(str(files / "analyze-qwen-trajectory-divergence.py"))
    outer = json.loads(second.read_bytes())
    block = qualified(outer)
    original = json.loads(first.read_bytes())["codebooks"]["scores"]
    w1 = fit["summarize"](first, second)
    if w1["proposed_edit"]["movements"] != block["movements"]:
        raise ValueError("applied movements differ from reconstructed fit")

    def source(path: Path) -> str:
        return hashlib.sha256(path.read_bytes()).hexdigest()

    plan_path = Path(outer["plan"]["path"])
    if source(plan_path) != outer["plan"]["sha256"]:
        raise ValueError("materialization plan changed")
    plan = json.loads(plan_path.read_bytes())["codebook_followup"]["settings"]
    states = {}
    observed: dict = {}
    margins: dict = {}
    free: dict = {}
    identities: dict = {}
    conditioning: dict = {}
    for state in STATES:
        rec = block["states"][state]
        cells = rec["validation"]
        if len(cells) != 8 or len(rec["free"]) != len(plan["free_cases"]):
            raise ValueError("missing materialized cells")
        for name, cell in cells.items():
            old = original.get("beta035/" + name)
            if bool(cell["reused_w1"]) != (state == "no-op" and old is not None):
                raise ValueError("unexpected first-window score reuse")
            run = loader["load_trajectory"](Path(cell["trace"]["path"]).parent)
            if run["identity"] != cell["trace"]:
                raise ValueError("changed teacher trace")
            if old and (
                old["history"] != cell["forced_history"]
                or cell["reused_w1"]
                and old["trace"] != cell["trace"]
            ):
                raise ValueError("changed first-window teacher")
            pos = cell["sampled_decisions"]
            n = cell["forced_history"]["frames"]
            expected = (
                [0, 1, 2]
                if name in SHORT
                else [n - 8, n - 5, n - 2]
                if old
                else list(range(n))
            )
            if pos != expected:
                raise ValueError("finite measurement is not on the fitted positions")
            if cell["reused_w1"]:
                for scope, positions in (("sampled", pos), ("full", list(range(n)))):
                    means = fit["term_means"](old, positions)
                    for term, value in means.items():
                        close(value, cell[scope][term])
            if state == "no-op":
                identities[name] = (
                    cell["forced_history"],
                    cell["sampled_decisions"],
                    cell["case"],
                )
            elif identities[name] != (
                cell["forced_history"],
                cell["sampled_decisions"],
                cell["case"],
            ):
                raise ValueError("materialized controls use different teacher/context")
            verify_raw(run, cell)
        observed[state], margins[state] = {}, {}
        for scope in SCOPES:
            observed[state][scope], margins[state][scope] = axes(cells, scope)
        for key, val in rec["wrong_minus_correct_margin"].items():
            close(val, margins[state]["full"]["ru-plachu-final"][key])
        weights = rec["weights"]
        states[state] = {
            k: {
                p: v[p]
                for p in (
                    "realized_change_norm",
                    "intended_norm",
                    "cosine_realized_vs_requested",
                    "algebraic_design_rank_bound",
                )
            }
            for k, v in weights.items()
        }
        if set(weights) != {k.partition("#s")[0] for k in block["movements"]}:
            raise ValueError("edited tensor set differs from proposed vector")
        for key, v in weights.items():
            if (
                state == "matched-random"
                and abs(
                    v["realized_change_norm"]
                    / states["selected"][key]["realized_change_norm"]
                    - 1
                )
                > plan["realized_norm_rtol"]
            ):
                raise ValueError("random control not matched in realized BF16 norm")
        free[state] = {}
        for case, row in zip(plan["free_cases"], rec["free"], strict=True):
            path = Path(row["trace"]["path"])
            run = loader["load_trajectory"](path.parent)
            t = run["trace"]
            if (
                run["identity"] != row["trace"]
                or t["replay"] is not None
                or t["case"] != row["case"]
                or t["case"]["name"] != case
                or t["stop"] != row["stop"]
                or len(run["codes"]) != row["frames"]
            ):
                raise ValueError("inconsistent free trajectory")
            if state == "no-op":
                conditioning[case] = (t["case"], t["inputs"][0])
            elif conditioning[case] != (t["case"], t["inputs"][0]):
                raise ValueError("free controls differ in text, seed or prefill")
            with wave.open(str(path.with_name("audio.wav")), "rb") as wav:
                n, sr = wav.getnframes(), wav.getframerate()
                if n != t["samples"] or sr != t["sample_rate"]:
                    raise ValueError("free WAV does not match trace")
            free[state][case] = [
                row["frames"],
                n / sr,
                t["stop"]["stop_reason"],
                t["case"]["seed"],
            ]
    comparison, flips = comparisons(observed, w1["independently_recomputed_Jx"], block)
    slack = plan["optimization"]["short_case_slack_nats"]
    exceeded = {
        scope: [
            k
            for k, t in comparison.items()
            if not k.startswith("stress/")
            and t[scope]["selected"]
            < -slack[
                "continuation_or_ending"
                if k.endswith(("/end_eos_nll", "/continue_nll"))
                else "coarse_or_residual"
            ]
        ]
        for scope in SCOPES
    }
    return {
        "window1_result_sha256": w1["source_sha256"],
        "window2_result_sha256": source(second),
        "auditor_sha256": source(Path(__file__)),
        "movements": block["movements"],
        "status": "complete_mechanical_comparison_not_speech_acceptance",
        "units": (
            "nats; positive gains reduce short NLL or increase mark margin. "
            "Central=(selected-reverse)/2 along x."
        ),
        "evidence": (
            "Free and forced payload hashes checked. c0 and EOS NLL reconstructed "
            "in FP64 from raw logits; residual NLL is the bound runner aggregate, "
            "not a rescore of the Predictor."
        ),
        "reused_noop_w1_teachers": 6,
        "comparison": comparison,
        "short_selected_losses_beyond_fit_slack": exceeded,
        "anchor_short_nll": {
            scope: {
                k: -v
                for k, v in observed["no-op"][scope].items()
                if not k.startswith("stress/")
            }
            for scope in SCOPES
        },
        "qualified_sampled_mark_sign_reversals": flips,
        "wrong_minus_correct_by_teacher": margins,
        "actual_weight_displacement": states,
        "free_trajectory_columns": ["frames", "wav_seconds", "stop_reason", "seed"],
        "free_trajectories": free,
        "listening": "not_assessed",
    }


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("window1", type=Path)
    cli.add_argument("window2", type=Path)
    cli.add_argument("--output", type=Path)
    options = cli.parse_args()
    summary = json.dumps(
        summarize(options.window1, options.window2), indent=2, allow_nan=False
    )
    if options.output:
        with options.output.open("x", encoding="utf-8", newline="\n") as out:
            out.write(summary + "\n")
    else:
        print(summary)
