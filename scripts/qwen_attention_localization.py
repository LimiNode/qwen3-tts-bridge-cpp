"""Frozen D development comparison and real-model gradient qualification plan.

Reuse the qualified loader/generator and the previous exact ten-case corpus.
The saved beta=.35 controls are rehashed, not regenerated or re-rated.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

EXPECTED_COUNTS = {"development": 10}


def configurations(keys: Any, groups: dict) -> dict:
    """Reuse the established definition of D rather than another weight map."""
    from qwen_lora_refinement import configurations as refinement_configs

    return {"hybrid-d": refinement_configs(keys, groups)["hybrid-d"]}


def validate_plan(plan: dict, original: dict, legacy: Any) -> list[dict]:
    """Freeze only D's same-corpus comparison and bounded gradient contexts."""
    helper = legacy.load_script("qwen_lora_refinement.py")
    if plan["states"] != ["hybrid-d"] or plan["active_targets"] != {"hybrid-d": 175}:
        raise ValueError("only the selected D development comparison is allowed")
    inherited = {
        **plan,
        "states": list(helper.STATES),
        "active_targets": helper.ACTIVE_TARGETS,
    }
    cases = helper.validate_plan(inherited, original, legacy)
    gradient = plan["gradient_qualification"]
    if (
        gradient["anchors"] != ["base", "ru-stress"]
        or gradient["contexts"]
        != [
            {"case": "ru-ladno", "history": "ru-stress", "frames": 2},
            {"case": "ru-no", "history": "ru-stress", "frames": 3},
            {"case": "ru-ladno", "history": "base", "frames": 12},
        ]
        or gradient["layers"] != [0, 1, 2]
        or gradient["finite_difference_steps"] != [0.125, 0.25]
        or gradient["materialized_step"] != 0.25
        or gradient["max_tape_calls"] != 13
        or gradient["max_tape_bytes"] != 8 * 1024**2
        or gradient["fd_tolerance"] != {"absolute": 0.25, "relative": 0.3}
    ):
        raise ValueError("frozen gradient qualification workload differs")
    return cases


def trajectory_schedule(cases: list[dict], development: list[dict]) -> list[tuple]:
    """No new short/beta sweep: D alone on the existing development phrases."""
    del cases
    return [("development", "hybrid-d", c, None) for c in development]


def verify_controls(plan: dict, root: Path, sha256_file: Any) -> dict[str, dict]:
    """Bind every reused control's WAV, codes, scores and input trace."""
    previous = root / plan["control_campaign"]
    results = previous / "results.json"
    if sha256_file(results) != plan["control_results_sha256"]:
        raise ValueError("saved control campaign changed")
    result = json.loads(results.read_text(encoding="utf-8"))
    if (
        len(result["development"]) != 20
        or not result["base_restored"]
        or not result["baseline_after_restore_exact"]
    ):
        raise ValueError("unqualified previous control campaign")
    selected = [e for e in result["development"] if e["state"] == "beta035"]
    if [e["case"] for e in selected] != [c["name"] for c in plan["development_cases"]]:
        raise ValueError("incomplete or reordered beta controls")
    controls = {}
    for entry, case in zip(selected, plan["development_cases"], strict=True):
        path = Path(entry["trace"]["path"])
        if (
            path.stat().st_size != entry["trace"]["bytes"]
            or sha256_file(path) != entry["trace"]["sha256"]
        ):
            raise ValueError("saved beta trace changed")
        trace = json.loads(path.read_text(encoding="utf-8"))
        if trace["case"] != case or not trace["inputs"]:
            raise ValueError("beta control case/conditioning differs")
        for item in trace["artifacts"]:
            payload = Path(item["path"])
            if (
                payload.stat().st_size != item["bytes"]
                or sha256_file(payload) != item["sha256"]
            ):
                raise ValueError("saved beta payload changed")
        controls[case["name"]] = {
            "trace": entry["trace"],
            "prefill_inputs": trace["inputs"][0],
            "artifacts": trace["artifacts"],
        }
    return controls
