"""Rebuild first-window gain Jacobians from per-decision rows; CPU, no weights."""

from __future__ import annotations

import argparse
import hashlib
import json
import math
from pathlib import Path
from statistics import correlation, fmean

SHORT = ("ru-no", "ru-ladno")
MARKS = ("ru-muka-acute", "ru-muka-final")
TERMS = ("talker_audio_nll", "residual_nll", "continue_nll")


def require_close(value: float, expected: float, *, tol: float = 1e-9) -> None:
    if not math.isclose(value, expected, abs_tol=tol, rel_tol=tol):
        raise ValueError(f"saved value {expected} differs from reconstruction {value}")


def vector_mean(rows: list) -> list:
    return list(map(fmean, zip(*rows, strict=True)))


def frame_value(frame: dict, key: str) -> float:
    if key == "residual_nll":
        books = frame["residual_nll_by_book"]
        if len(books) != 15:
            raise ValueError("incomplete residual teacher")
        return fmean(books)
    return frame[key]


def term_means(cell: dict, positions: list) -> dict:
    return {
        key: fmean(frame_value(cell["frames"][i], key) for i in positions)
        for key in TERMS
    }


def spearman(a: list, b: list) -> float | None:
    def ranks(v: list) -> list:
        ordered = sorted(v)
        return [ordered.index(x) + (ordered.count(x) - 1) / 2 for x in v]

    return (
        None if len(set(a)) < 2 or len(set(b)) < 2 else correlation(ranks(a), ranks(b))
    )


def summarize(path: Path, followup: Path | None = None) -> dict:
    from qwen_codebook_candidate import select

    data = path.read_bytes()
    campaign = json.loads(data)
    probe = campaign["codebooks"]
    if (
        campaign["status"] != "completed_hybrid_lora_campaign_not_speech_acceptance"
        or not campaign["base_restored"]
        or not campaign["baseline_after_restore_exact"]
        or probe["status"] != "pass"
        or not probe["hooks_and_flags_restored"]
    ):
        raise ValueError("qualified, restored first window required")
    saved = select(probe)
    first_hash = hashlib.sha256(data).hexdigest()
    selection_source = "recomputed from qualified first-window rows"
    if followup is not None:
        recorded = json.loads(followup.read_bytes())["codebook_followup"]
        if (
            recorded["window1"]["sha256"] != first_hash
            or recorded["window2"] is not None
            or saved != recorded["selection"]
        ):
            raise ValueError(
                "persisted follow-up selection is not this first-window fit"
            )
        selection_source = "equal to persisted bound follow-up selection"
    names = probe["signed_gate_order"]
    if sorted(names) != sorted(
        f"talker.model.layers.{i}.self_attn.o_proj.weight" for i in range(28)
    ):
        raise ValueError("unexpected projection screen")
    best = saved["selected"]
    x = [(best["movements"].get(n, 0) if best is not None else 0) for n in names]
    score = probe["scores"]
    axes: dict[str, list] = {}
    positives = {row["name"]: row for row in saved["screen"] if row["sign"] == 1}
    fit: dict = {}

    def expected_gain(slope: list) -> float:
        return sum(a * b for a, b in zip(slope, x, strict=True))

    def register(axis: str, values: list) -> None:
        if len(values) != len(names):
            raise ValueError("incomplete Jacobian")
        axes[axis] = values
        for n, value in zip(names, values, strict=True):
            require_close(value, positives[n]["gains"][axis])
        if best is not None:
            jx = expected_gain(values)
            require_close(jx, best["predicted_gains"][axis])
            fit[axis] = jx

    summaries = {}
    for name in SHORT:
        for anchor in ("base", "beta035"):
            cell = score[f"{anchor}/{name}"]
            n = cell["history"]["frames"]
            summaries[anchor + "/" + name] = {
                "frames": n,
                "mean_over_frames": term_means(cell, list(range(n))),
                "first_three_mean": term_means(cell, [0, 1, 2]),
                "end_eos_nll": frame_value(cell["frames"][-1], "end_eos_nll"),
            }
        cell = score["beta035/" + name]
        n = cell["history"]["frames"]
        for k in (*TERMS, "end_eos_nll"):
            rows = [
                cell["derivatives"][str(i)][k]["signed"]
                for i in ([0, 1, 2] if k in TERMS else [n])
            ]
            register(f"{name}/{k}", [-v for v in vector_mean(rows)])

    marks: dict = {}
    for i, name in enumerate(MARKS):
        good = score[f"beta035/{name}-text-{name}"]
        bad = score[f"beta035/{name}-text-{MARKS[1 - i]}"]
        n = good["history"]["frames"]
        pos = [n - 8, n - 5, n - 2]
        if (
            good["history"] != bad["history"]
            or good["history"]["codebooks"] != 16
            or not good["own_trajectory_exact"]
            or not bad["changed_text_conditioning_steps_vs_correct"]
            or any({int(k) for k in c["derivatives"]} != set(pos) for c in (good, bad))
        ):
            raise ValueError("teacher, changed conditioning or tail sample differs")
        ref = probe["stress_margin_wrong_minus_correct"][name]
        mark = {"frames": n, "teacher_sha256": good["history"]["sha256"]}
        for sample, indices in (
            ("all_frames", list(range(n))),
            ("three_positions", pos),
        ):
            delta = {
                k: fmean(
                    frame_value(bad["frames"][j], k) - frame_value(good["frames"][j], k)
                    for j in indices
                )
                for k in TERMS
            }
            if sample == "all_frames":
                for k, v in delta.items():
                    require_close(
                        v, ref["residual_nll_by_book" if k == "residual_nll" else k]
                    )
            delta["coarse_plus_0.3_residual"] = (
                delta["talker_audio_nll"] + 0.3 * delta["residual_nll"]
            )
            mark[sample] = delta
        mark["terminal_wrong_minus_correct"] = (
            bad["frames"][-1]["end_eos_nll"] - good["frames"][-1]["end_eos_nll"]
        )
        require_close(mark["terminal_wrong_minus_correct"], ref["end_eos_nll"])
        per_position = []
        components: dict[str, list] = {k: [] for k in TERMS}
        for j in pos:
            for k in TERMS:
                left, right = (c["derivatives"][str(j)][k] for c in (good, bad))
                for obj, src in ((left, good), (right, bad)):
                    require_close(
                        obj["value"], frame_value(src["frames"][j], k), tol=2e-5
                    )
                components[k].append(
                    [
                        b - a
                        for a, b in zip(left["signed"], right["signed"], strict=True)
                    ]
                )
            per_position.append(
                [
                    a + 0.3 * b
                    for a, b in zip(
                        components["talker_audio_nll"][-1],
                        components["residual_nll"][-1],
                        strict=True,
                    )
                ]
            )
        for j, slopes in enumerate(per_position):
            for v, w in zip(
                slopes, ref["per_position_combined_slopes"][j], strict=True
            ):
                require_close(v, w)
        register("stress/" + name, vector_mean(per_position))
        mark["sample_positions"] = pos
        if best is not None:
            mark["combined_predicted_gain_by_position"] = [
                expected_gain(v) for v in per_position
            ]
            mark["sampled_predicted_gain_by_term"] = {
                k: expected_gain(vector_mean(v)) for k, v in components.items()
            }
            mark["linear_predicted_sample_margin"] = mark["three_positions"][
                "coarse_plus_0.3_residual"
            ] + expected_gain(vector_mean(per_position))
        pairs = []
        for j in range(len(pos)):
            for k in range(j):
                rho = spearman(per_position[k], per_position[j])
                prior = ref["pairwise_position_ranking"][len(pairs)]
                if prior["decisions"] != [pos[k], pos[j]] or (rho is None) != (
                    prior["signed_spearman"] is None
                ):
                    raise ValueError("different rank-stability pairing")
                if rho is not None:
                    require_close(rho, prior["signed_spearman"])
                pairs.append(rho)
        mark["signed_spearman_01_02_12"] = pairs
        marks[name] = mark
    fd = score["beta035/ru-no"]["derivatives"]["0"]["finite_difference"]
    lo, hi = fd["negative_positive"]
    require_close((hi - lo) / (2 * fd["step"]), fd["central"])
    grad = score["beta035/ru-no"]["derivatives"]["0"]["residual_nll"]["signed"]
    require_close(grad[names.index(fd["tensor"])], fd["autograd"])
    if set(axes) != set(saved["axes"]):
        raise ValueError("unexpected protected/mark axes")
    order = saved["axes"]
    return {
        "source_sha256": first_hash,
        "selection_source": selection_source,
        "auditor_sha256": hashlib.sha256(Path(__file__).read_bytes()).hexdigest(),
        "units": "nats; gain per added dynamic gate unit, not a BF16 finite change",
        "scope": "Development; synthetic beta=.35 marked teachers. Listening unrated.",
        "short": summaries,
        "wrong_minus_correct_teacher": marks,
        "finite_difference_first_short": fd,
        "gain_columns": order,
        "gain_rows_by_o_layer": {
            str(i): [
                axes[a][names.index(f"talker.model.layers.{i}.self_attn.o_proj.weight")]
                for a in order
            ]
            for i in range(28)
        },
        "shortlist": saved["optimization"]["shortlist"],
        "evaluated": saved["optimization"]["evaluated"],
        "feasible": saved["optimization"]["feasible"],
        "strict_single_pareto": saved["strict_single_pareto"],
        "proposed_edit": best,
        "independently_recomputed_Jx": fit,
    }


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("results", type=Path)
    cli.add_argument("--output", type=Path)
    cli.add_argument("--followup", type=Path, help="Optional second outer results.json")
    args = cli.parse_args()
    value = json.dumps(
        summarize(args.results, args.followup), allow_nan=False, indent=2
    )
    if args.output:
        with args.output.open("x", encoding="utf-8", newline="\n") as f:
            f.write(value + "\n")
    else:
        print(value)
