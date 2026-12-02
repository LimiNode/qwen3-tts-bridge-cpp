"""CPU postflight for materialized projection edits; not speech acceptance."""

from __future__ import annotations

import argparse
import json
import runpy
from pathlib import Path
from typing import Any

import numpy as np


def distribution_metrics(raw: Any, donor: Any, eos: int, count: int) -> dict:
    """Independently recompute raw EOS/audio log odds and audio-only KL."""
    x, y = np.asarray(raw, dtype=np.float64), np.asarray(donor, dtype=np.float64)
    if (
        x.ndim != 1
        or x.shape != y.shape
        or not 0 < count <= len(x)
        or not count <= eos < len(x)
        or not np.isfinite(x).all()
        or not np.isfinite(y).all()
    ):
        raise ValueError("finite matched logits with disjoint EOS/audio required")

    def logsumexp(values: Any) -> float:
        maximum = float(values.max())
        return maximum + float(np.log(np.exp(values - maximum).sum()))

    log_p = y[:count] - logsumexp(y[:count])
    log_q = x[:count] - logsumexp(x[:count])
    return {
        "eos_log_odds": float(x[eos] - logsumexp(x[:count])),
        "reference_eos_log_odds": float(y[eos] - logsumexp(y[:count])),
        "audio_kl_reference_to_edited": float(np.sum(np.exp(log_p) * (log_p - log_q))),
    }


def verify_raw_row(raw: Any, metric: dict, eos: int) -> float:
    """Verify recorded FP32 arithmetic exactly; report FP64 probability drift."""
    import torch

    row = torch.from_numpy(raw.copy()).float()
    count = metric["continuation_token_count"]
    probability = float(row.softmax(-1)[eos])
    if (
        probability != metric["raw_eos_probability"]
        or float(row[eos] - row[:count].max()) != metric["raw_eos_margin"]
        or int((row > row[eos]).sum()) + 1 != metric["raw_eos_rank"]
        or int(row[:count].argmax()) != metric["best_continuation_id"]
    ):
        raise ValueError("recorded FP32 raw metric differs")
    values = np.asarray(raw, dtype=np.float64)
    p64 = np.exp(values - values.max())
    return abs(float((p64 / p64.sum())[eos]) - probability)


def audit(directory: Path) -> dict:
    """Verify sources, full codec histories, controls and saved paired metrics."""
    scripts = Path(__file__).parent
    loader = runpy.run_path(str(scripts / "analyze-qwen-trajectory-divergence.py"))
    checks = runpy.run_path(str(scripts / "audit-qwen-lora-refinement.py"))
    frozen = runpy.run_path(str(scripts / "qwen_targeted_interventions.py"))
    load, artifact = loader["load_trajectory"], loader["artifact"]
    same = checks["same_saved_trajectory"]
    result = json.loads((directory / "results.json").read_text(encoding="utf-8"))
    block = result["targeted_interventions"]
    plan = json.loads(Path(result["plan"]["path"]).read_text(encoding="utf-8"))
    if (
        result["status"] != "completed_hybrid_lora_campaign_not_speech_acceptance"
        or block["status"] != "pass"
        or not result["baseline_after_restore_exact"]
        or not all(
            block[k]
            for k in ("base_restored", "hooks_restored", "parameter_flags_restored")
        )
        or [s["state"] for s in block["states"]] != list(frozen["STATES"])
        or len(block["donors"]) != 3
    ):
        raise ValueError("incomplete campaign/restoration cannot pass postflight")
    for entry in [result["plan"], result["development_manifest"], *result["scripts"]]:
        actual = artifact(Path(entry["path"]))
        if any(actual[k] != entry[k] for k in ("bytes", "sha256")):
            raise ValueError(f"frozen source/input changed: {entry['path']}")
    root = directory / "targeted"
    loaded: dict[Path, dict] = {}
    score_rows = 0
    max_fp64_probability_difference = 0.0

    def checked(path: Path) -> dict:
        nonlocal score_rows, max_fp64_probability_difference
        if path not in loaded:
            run = load(path)
            trace = run["trace"]
            if trace["stop"]["token_frame_alignment"] != "verified":
                raise ValueError("unverified codebook-0/token mapping")
            for raw, metric in zip(run["raw"], trace["metrics"], strict=True):
                eos = trace["stop"]["eos_token_id"]
                drift = verify_raw_row(raw, metric, eos)
                max_fp64_probability_difference = max(
                    max_fp64_probability_difference, drift
                )
                score_rows += 1
            loaded[path] = run
        return loaded[path]

    donors = []
    for i, context in enumerate(plan["targeted"]["contexts"]):
        donor = checked(root / f"donor-base-context{i}")
        history = Path(
            result["history_inputs"][f"{context['history']}/{context['case']}"]["path"]
        )
        codes = np.load(history, allow_pickle=False)
        if codes.shape != (context["frames"], 16) or not np.array_equal(
            codes, donor["codes"]
        ):
            raise ValueError("Base donor does not replay complete frozen history")
        if context["history"] == "base":
            same(root / f"donor-base-context{i}", history.parent)
        donors.append(donor)
    free_rows, forced_rows = [], []
    metric_rows = 0
    for record in block["states"]:
        state = record["state"]
        if (
            not all(
                record[k]
                for k in ("restored", "selected_restored_exact", "free_repeat_exact")
            )
            or len(record["forced"]) != 3
            or [r["case"] for r in record["free"]] != plan["targeted"]["free_cases"]
        ):
            raise ValueError("missing/reordered cases or restore/repeat failure")
        edits = record["edits"]
        selected = len(edits)
        if record["weight_identity"] != {
            "selected_exact": selected,
            "other_tensors_exact": 480 - selected,
        }:
            raise ValueError("full resident scope check differs")
        for edit in edits:
            if state == "ru-unchanged" and edit["before"] != edit["after"]:
                raise ValueError("no-op tensor changed")
            if state == "norm-matched-pair":
                norm = edit["norm_control"]
                if (
                    abs(edit["realized_change_norm"] - norm["realized_change_norm"])
                    > 1e-6
                    or norm["relative_error"]
                    > plan["targeted"]["norm_relative_tolerance"]
                ):
                    raise ValueError("realized norm control differs")
        for entry in record["free"]:
            name = entry["case"]["name"]
            path = root / f"free-{state}-{name}"
            run = checked(path)
            baseline = checked(root / f"free-ru-unchanged-{name}")
            if (
                run["trace"]["case"] != entry["case"]
                or run["trace"]["inputs"][0] != baseline["trace"]["inputs"][0]
            ):
                raise ValueError("free prefill conditioning/case differs")
            eos = run["trace"]["stop"]["eos_token_id"]
            count = run["trace"]["metrics"][0]["continuation_token_count"]
            free_rows.append(
                {
                    "state": state,
                    "case": name,
                    "text": entry["case"]["text"],
                    "seed": entry["case"]["seed"],
                    "frames": len(run["codes"]),
                    "samples": run["trace"]["samples"],
                    "stop_reason": run["trace"]["stop"]["stop_reason"],
                    "trace": run["identity"],
                    "listening": "not_assessed",
                    "prefill_reference": "ru-unchanged (not Base)",
                    "prefill": distribution_metrics(
                        run["raw"][0], baseline["raw"][0], eos, count
                    ),
                }
            )
            if state == "ru-unchanged" and name in ("ru-no", "ru-ladno"):
                same(
                    path,
                    Path(result["history_inputs"][f"ru-stress/{name}"]["path"]).parent,
                )
        repeat = root / f"repeat-{state}-ru-no"
        checked(repeat)
        same(repeat, root / f"free-{state}-ru-no")
        for i, entry in enumerate(record["forced"]):
            run, donor = checked(root / f"forced-{state}-context{i}"), donors[i]
            if run["trace"]["inputs"] != donor["trace"]["inputs"] or not np.array_equal(
                run["codes"], donor["codes"]
            ):
                raise ValueError("forced conditioning/full codec history differs")
            metrics = []
            for decision, (raw, base, saved) in enumerate(
                zip(run["raw"], donor["raw"], entry["metrics"], strict=True)
            ):
                m = distribution_metrics(
                    raw,
                    base,
                    run["trace"]["stop"]["eos_token_id"],
                    run["trace"]["metrics"][decision]["continuation_token_count"],
                )
                for key, actual in (
                    ("eos_log_odds", m["eos_log_odds"]),
                    ("base_eos_log_odds", m["reference_eos_log_odds"]),
                    ("audio_kl_base_to_edited", m["audio_kl_reference_to_edited"]),
                ):
                    if abs(actual - saved[key]) > 1e-5:
                        raise ValueError("paired metric recomputation differs")
                metrics.append({"decision": decision, **m})
                metric_rows += 1
            forced_rows.append(
                {
                    "state": state,
                    "context": i,
                    "metrics": metrics,
                    "reference": "Base on identical complete history",
                }
            )
    checked(directory / "base-after")
    same(
        directory / "base-after",
        Path(result["history_inputs"]["base/ru-no"]["path"]).parent,
    )
    if len(loaded) != 52 or len(free_rows) != 24 or len(forced_rows) != 18:
        raise ValueError("frozen trajectory count differs")
    return {
        "status": "pass",
        "scope": "CPU_integrity_not_speech_acceptance",
        "source_results": artifact(directory / "results.json"),
        "auditor": artifact(Path(__file__)),
        "trajectories": len(loaded),
        "payload_bindings_checked": sum(
            len(r["trace"]["artifacts"]) for r in loaded.values()
        ),
        "score_rows_recomputed": score_rows,
        "recorded_fp32_metrics_exact": True,
        "max_fp64_probability_difference": max_fp64_probability_difference,
        "paired_rows_recomputed": metric_rows,
        "free": free_rows,
        "forced": forced_rows,
        "restored_base_exact": True,
        "listening": "not_assessed",
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--campaign", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    if args.output.exists():
        raise FileExistsError(args.output)
    result = audit(args.campaign)
    args.output.write_text(
        json.dumps(result, indent=2, ensure_ascii=False, allow_nan=False) + "\n",
        encoding="utf-8",
    )
    print(json.dumps({k: v for k, v in result.items() if k not in ("free", "forced")}))


if __name__ == "__main__":
    main()
