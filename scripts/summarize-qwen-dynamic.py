"""Reconstruct the three-way comparison on exact 16-book histories (CPU only)."""

from __future__ import annotations

import argparse
import hashlib
import json
import runpy
import subprocess
from pathlib import Path


def summarize(first: Path, second: Path, third: Path) -> dict:
    scripts = Path(__file__).parent
    fitted = runpy.run_path(str(scripts / "summarize-qwen-codebook-fit.py"))
    material = runpy.run_path(str(scripts / "summarize-qwen-materialized.py"))
    loader = runpy.run_path(str(scripts / "analyze-qwen-trajectory-divergence.py"))
    same = runpy.run_path(str(scripts / "run-qwen-causal-early.py"))[
        "require_saved_equal"
    ]
    fit = fitted["summarize"](first, second)
    w1, w2, w3 = (json.loads(p.read_bytes()) for p in (first, second, third))
    rounded = material["qualified"](w2)
    close = material["close"]
    data = w3["codebook_dynamic"]
    base = {
        "selected_targets_exact": 0,
        "base_targets_exact": 196,
        "non_targets_exact": 284,
    }
    states = ("no-op", "selected", "reverse")
    if not (
        w3["status"] == "completed_hybrid_lora_campaign_not_speech_acceptance"
        and w3["base_restored"]
        and w3["baseline_after_restore_exact"]
        and data["restored"]
        and data["status"] == "pass"
        and not w3["checkpoint_writes"]
        and set(data["states"]) == set(states)
        and data["movements"] == rounded["movements"]
        and w3["final_state"] == data["base_identity"] == base
        and data["window2"]["sha256"] == hashlib.sha256(second.read_bytes()).hexdigest()
    ):
        raise ValueError("unqualified source, restore, state inventory or movement")
    same(
        third.parent / "base-after",
        Path(w3["history_inputs"]["base/ru-no"]["path"]).parent,
    )
    short, marks, terms = material["SHORT"], material["MARKS"], material["TERMS"]
    labels = [*short, *(a + "-text-" + b for a in marks for b in marks)]
    scopes = ("sampled", "full")
    all_axes: dict = {}
    rows_count = 0
    histories: dict = {}
    for state in states:
        record = data["states"][state]
        cells = record["cells"]
        if set(cells) != set(labels):
            raise ValueError("incomplete or unexpected forced cells")
        for label in labels:
            cell = cells[label]
            prior = rounded["states"][state]["validation"][label]
            anchor = w1["codebooks"]["scores"]["beta035/" + label]
            bound = (anchor["trace"], prior["trace"], cell["trace"])
            p1, p2, p3 = (Path(a["path"]).parent for a in bound)
            runs = [loader["load_trajectory"](p) for p in (p1, p2, p3)]
            if (
                [r["identity"] for r in runs] != list(bound)
                or not (cell["history"] == prior["forced_history"] == anchor["history"])
                or cell["sampled_decisions"] != prior["sampled_decisions"]
                or any(
                    r["trace"]["inputs"] != runs[0]["trace"]["inputs"]
                    or r["trace"]["case"] != prior["case"]
                    or r["trace"]["inputs"][0]["cache_length_before"] != 0
                    or r["trace"]["replay"]["history"] != cell["history"]
                    or not r["trace"]["replay"]["all_codebooks_exact"]
                    or hashlib.sha256(r["codes"].tobytes()).hexdigest()
                    != cell["history"]["sha256"]
                    for r in runs
                )
            ):
                raise ValueError("complete history or decoder input mismatch")
            n = cell["history"]["frames"]
            rows_count += n + 1
            material["verify_raw"](
                runs[-1],
                {**cell, "case": prior["case"], "forced_history": cell["history"]},
            )
            if state == "no-op":
                same(p3, p1)
                if any(cell[scope] != prior[scope] for scope in scopes):
                    raise ValueError("nonzero anchor score discrepancy")
                histories[label] = {
                    "frames": n,
                    "sha256": cell["history"]["sha256"],
                    "sampled_decisions": cell["sampled_decisions"],
                }
        all_axes[state] = {}
        for scope in scopes:
            axes = {
                case + "/" + term: -cells[case][scope][term]
                for case in short
                for term in terms
            }
            for idx, name in enumerate(marks):
                yes, no = (
                    cells[name + "-text-" + m][scope] for m in (name, marks[1 - idx])
                )
                axes["stress/" + name] = (
                    no["talker_audio_nll"] - yes["talker_audio_nll"]
                ) + 0.3 * (no["residual_nll"] - yes["residual_nll"])
            for k, v in axes.items():
                close(v, record["axes"][scope][k])
                close(
                    v - rounded["states"][state]["axes"][scope][k],
                    record["dynamic_minus_materialized"][scope][k],
                )
            all_axes[state][scope] = axes
    central = {}
    gains = {}
    for k, v in fit["independently_recomputed_Jx"].items():
        finite = (
            all_axes["selected"]["sampled"][k] - all_axes["reverse"]["sampled"][k]
        ) / 2
        mat = (
            rounded["states"]["selected"]["axes"]["sampled"][k]
            - rounded["states"]["reverse"]["axes"]["sampled"][k]
        ) / 2
        for field, measured in (
            ("dynamic", finite),
            ("materialized", mat),
            ("linear", v),
        ):
            close(measured, data["central_comparison"][k][field])
        central[k] = [v, finite, mat]
        gains[k] = [
            all_axes["selected"][s][k] - all_axes["no-op"][s][k] for s in scopes
        ]
    flips = sorted(
        k
        for k, (v, _, mat) in central.items()
        if k.startswith("stress/") and v * mat < 0 and min(abs(v), abs(mat)) >= 0.001
    )
    if not flips or flips != data["qualified_disagreements"]:
        raise ValueError("third window trigger does not reconstruct")
    resources = []
    for path in (first, second, third):
        supervisor = json.loads((path.parents[1] / "window.json").read_bytes())
        jobs = supervisor["jobs"]
        if (
            len(jobs) != 2
            or any(
                j["returncode"] != 0 or j["stopped_by"] or j["monitor_error"]
                for j in jobs
            )
            or not 0 < supervisor["elapsed_seconds"] <= 1800
        ):
            raise ValueError("one of the three supervised windows did not qualify")
        resources.append(
            {
                "elapsed_seconds": supervisor["elapsed_seconds"],
                "peak_gpu_bytes": max(j["peak_gpu_bytes"] for j in jobs),
                "peak_rss_bytes": max(j["peak_rss_bytes"] for j in jobs),
                "min_windows_commit_headroom_bytes": supervisor[
                    "minimum_commit_headroom_bytes"
                ],
            }
        )
    commit = "5dcee7f3790b4623ab1cfa637b31cf1857320cf4"
    code = {}
    for item in [*w3["scripts"], w3["plan"], w3["development_manifest"]]:
        p = Path(item["path"])
        key = p.relative_to(scripts.resolve().parent).as_posix()
        git = subprocess.check_output(
            ["git", "-C", str(scripts.parent), "show", f"{commit}:{key}"]
        )
        actual = p.read_bytes()
        if hashlib.sha256(actual).hexdigest() != item["sha256"] or actual.replace(
            b"\r\n", b"\n"
        ) != git.replace(b"\r\n", b"\n"):
            raise ValueError(
                f"W3 source does not match executed hash and source commit: {key}"
            )
        code[key] = item["sha256"]
    return {
        "execution_commit": commit,
        "execution_source_and_protocol_sha256": code,
        "supervised_resources_per_window": resources,
        "cumulative_seconds_across_three_windows": sum(
            r["elapsed_seconds"] for r in resources
        ),
        "window_result_sha256": [
            hashlib.sha256(p.read_bytes()).hexdigest() for p in (first, second, third)
        ],
        "movements": data["movements"],
        "w2_admission_sign_conflicts": flips,
        "complete_states": list(states),
        "verified_forced_cells": len(states) * len(labels),
        "verified_decisions_including_forced_terminal": rows_count,
        "same_full_codes_and_decoder_inputs_w1_w2_w3": True,
        "six_zero_gate_trajectories_and_all_score_means_exact_to_anchor": True,
        "free_base_after_restore_exact_to_historical": True,
        "final_base_identity": base,
        "method": "Each row uses identical 16-book codes, inputs and cache geometry. "
        "c0/EOS are independently recomputed from raw logits. Residual NLL comes from "
        "the bound runner scores, not an independent Predictor re-execution. "
        "The dynamic path adds FP32 projection deltas to a rounded anchor and casts "
        "activations back to resident dtype; it is not an end-to-end FP32 oracle.",
        "gain_units": "nats; positive = lower short NLL or larger mark margin",
        "central_columns": [
            "W1 linear Jx",
            "W3 dynamic half(+x minus -x)",
            "W2 BF16 half(+x minus -x)",
        ],
        "matched_sample_central": central,
        "dynamic_selected_minus_noop_columns": list(scopes),
        "dynamic_selected_minus_noop": gains,
        "histories": histories,
        "full_absolute_mark_margins_by_state": {
            s: {k: v for k, v in all_axes[s]["full"].items() if k.startswith("stress/")}
            for s in states
        },
        "human_listening": "not_assessed",
    }


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("windows", type=Path, nargs=3, metavar="RESULTS_JSON")
    print(json.dumps(summarize(*cli.parse_args().windows), indent=2, allow_nan=False))
