"""CPU postflight for frozen refinement/D campaigns; not speech acceptance."""

from __future__ import annotations

import argparse
import hashlib
import json
import runpy
from pathlib import Path
from typing import Any

import numpy as np


def same_saved_trajectory(left: Path, right: Path) -> None:
    """Require nonempty, dtype-exact codes/PCM/scores and exact conditioning."""
    for name in ("complete-codes.npy", "pcm.npy"):
        a = np.load(left / name, allow_pickle=False)
        b = np.load(right / name, allow_pickle=False)
        if not a.size or a.dtype != b.dtype or not np.array_equal(a, b):
            raise ValueError(f"restored Base differs: {name}")
    with np.load(left / "scores.npz", allow_pickle=False) as a, np.load(
        right / "scores.npz", allow_pickle=False
    ) as b:
        for key in ("raw_logits", "effective_scores", "normalized_hidden"):
            if not a[key].size or a[key].dtype != b[key].dtype or not np.array_equal(
                a[key], b[key]
            ):
                raise ValueError(f"restored Base differs: {key}")
    for_field = [json.loads((p / "trace.json").read_text(encoding="utf-8"))["inputs"]
                 for p in (left, right)]
    if not for_field[0] or for_field[0] != for_field[1]:
        raise ValueError("restored Base conditioning differs")


def campaign_schedule(result: dict, plan: dict) -> dict[str, list[tuple]]:
    """Keep generated-D integrity separate from failed gradient qualification."""
    attention = plan.get("campaign") == "attention-localization-v1"
    counts = {"development": 10} if attention else {"free": 10, "development": 20}
    development_states = ["hybrid-d"] if attention else ["hybrid-a", "beta035"]
    schedule = {
        "free": [] if attention else [
            (s, c) for s in plan["states"] for c in plan["cases"]
        ],
        "development": [(s, c["name"])
                        for s in development_states
                        for c in plan["development_cases"]],
    }
    status = result["status"]
    if attention:
        qualified = result.get("gradient_qualification", {}).get("status") == "pass"
        allowed = ("completed_hybrid_lora_campaign_not_speech_acceptance"
                   if qualified else "incomplete_gradient_qualification")
    else:
        allowed = "completed_hybrid_lora_campaign_not_speech_acceptance"
    if (
        status != allowed or result["expected_counts"] != counts
        or not result["base_restored"] or not result["baseline_after_restore_exact"]
        or len(result["weight_checks"]) != (1 if attention else 7)
        or (attention and plan["states"] != ["hybrid-d"])
    ):
        raise ValueError("incomplete or contradictory generated campaign")
    for phase, pairs in schedule.items():
        if (len(pairs) != counts.get(phase, 0)
                or [(e["state"], e["case"]) for e in result[phase]] != pairs):
            raise ValueError("missing, duplicate or reordered frozen cases")
    return schedule


def audit(directory: Path) -> dict[str, Any]:
    helper = runpy.run_path(str(Path(__file__).with_name(
        "analyze-qwen-trajectory-divergence.py"
    )))
    load = helper["load_trajectory"]
    artifact = helper["artifact"]
    result = json.loads((directory / "results.json").read_text(encoding="utf-8"))
    for entry in [result["plan"], result["development_manifest"], *result["scripts"]]:
        current = artifact(Path(entry["path"]))
        if any(current[key] != entry[key] for key in ("bytes", "sha256")):
            raise ValueError(f"frozen source/input changed: {entry['path']}")
    plan = json.loads(Path(result["plan"]["path"]).read_text(encoding="utf-8"))
    campaign_schedule(result, plan)
    rows = []
    score_rows = 0
    artifact_checks = 0
    for phase in ("free", "development"):
        for entry in result[phase]:
            path = directory / f"{phase}-{entry['state']}-{entry['case']}"
            run = load(path)
            trace = run["trace"]
            if (
                trace["case"]["seed"] != entry["seed"]
                or trace["stop"]["token_frame_alignment"] != "verified"
                or entry["code_shape"] != list(run["codes"].shape)
                or trace["metrics"] != [
                    {k: v for k, v in row.items() if k in trace["metrics"][i]}
                    for i, row in enumerate(entry["metrics"])
                ]
            ):
                raise ValueError("case, alignment or duplicated metrics differ")
            eos = trace["stop"]["eos_token_id"]
            for raw, metric in zip(run["raw"], trace["metrics"], strict=True):
                vocab = metric["continuation_token_count"]
                probability = float(helper["softmax"](raw)[eos])
                if (
                    abs(probability - metric["raw_eos_probability"]) > 1e-6
                    or float(raw[eos] - raw[:vocab].max()) != metric["raw_eos_margin"]
                    or int((raw > raw[eos]).sum()) + 1 != metric["raw_eos_rank"]
                    or int(raw[:vocab].argmax()) != metric["best_continuation_id"]
                ):
                    raise ValueError("raw score recomputation differs")
                score_rows += 1
            artifact_checks += len(trace["artifacts"])
            rows.append({
                "phase": phase, "state": entry["state"], "case": entry["case"],
                "text": trace["case"]["text"], "seed": entry["seed"],
                "frames": len(run["codes"]), "sample_rate": trace["sample_rate"],
                "samples": trace["samples"],
                "stop_reason": trace["stop"]["stop_reason"],
                "last_metrics": trace["metrics"][-1],
                "trace": run["identity"], "listening": "not_assessed",
            })
    for check in result["weight_checks"]:
        config = result["configurations"][check["state"]]
        selected = config["active_target_count"]
        if (check["selected_targets_exact"] != selected
                or check["base_targets_exact"] != 196 - selected
                or check["non_targets_exact"] != 284):
            raise ValueError("resident identity counts differ")
        stats = check["applied"]["target_stats"]
        if len(stats) != 196 or len({s["tensor"] for s in stats}) != 196:
            raise ValueError("missing/duplicate applied targets")
        for stat in stats:
            beta = config.get("target_strengths", {}).get(stat["tensor"],
                config["layer_strengths"][stat["tensor"].split(".")[3]])
            if stat["beta"] != beta:
                raise ValueError("applied strength differs from frozen state")
        if check.get("fractional_targets_exact", 0) != sum(
            s["beta"] not in (0.0, 1.0) for s in stats
        ):
            raise ValueError("fractional identity counts differ")
    after = directory / "base-after"
    after_run = load(after)
    original = Path(result["history_inputs"]["base/ru-no"]["path"]).parent
    original_run = load(original)
    artifact_checks += sum(len(r["trace"]["artifacts"])
                           for r in (after_run, original_run))
    same_saved_trajectory(after, original)
    return {
        "scope": "CPU_postflight_integrity_not_speech_acceptance",
        "campaign_status": result["status"],
        "gradient_qualification_status": result.get(
            "gradient_qualification", {}
        ).get("status", "not_run"),
        "source_results": artifact(directory / "results.json"),
        "auditor": artifact(Path(__file__)), "score_rows_recomputed": score_rows,
        "trajectory_payload_bindings_checked": artifact_checks,
        "resident_checks": len(result["weight_checks"]),
        "final_base_repeat_exact": True, "rows": rows,
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--campaign", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    if args.output.exists():
        raise FileExistsError(args.output)
    result = audit(args.campaign)
    payload = (json.dumps(result, indent=2, ensure_ascii=False, allow_nan=False)
               + "\n").encode("utf-8")
    args.output.write_bytes(payload)
    print(json.dumps({"rows": len(result["rows"]), "sha256": hashlib.sha256(
        payload
    ).hexdigest(), "bytes": len(payload)}))


if __name__ == "__main__":
    main()
