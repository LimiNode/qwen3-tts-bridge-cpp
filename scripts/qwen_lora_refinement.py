"""Frozen C--F follow-up using the existing qualified hybrid runner.

No automated speech-quality selection. The ten short replies come first;
development speech is limited to already selected A and the matched beta .35
control. New candidates enter that comparison only after human listening.
"""

from __future__ import annotations

import hashlib
import json
from collections.abc import Iterable
from pathlib import Path
from typing import Any

STATES = ("hybrid-c", "hybrid-d", "hybrid-e", "hybrid-f", "beta035")
ACTIVE_TARGETS = {
    "hybrid-c": 196, "hybrid-d": 175, "hybrid-e": 184,
    "hybrid-f": 187, "beta035": 196,
}
EXPECTED_COUNTS = {"free": 10, "development": 20}


def configurations(keys: Iterable[str], groups: dict) -> dict[str, dict[str, Any]]:
    """Use the validated 21/175 partition, without introducing new targets."""
    names = set(keys)
    if names != set(groups["early"] + groups["late"]):
        raise ValueError("refinement targets differ from the qualified inventory")
    attention = [key for key in groups["early"] if ".self_attn." in key]
    mlp = [key for key in groups["early"] if ".mlp." in key]
    if len(attention) != 12 or len(mlp) != 9:
        raise ValueError("expected 12 early Attention and 9 early MLP targets")
    result = {}
    for state in STATES:
        early, late = {
            "hybrid-c": (0.35, 1.0), "hybrid-d": (0.0, 0.35),
            "hybrid-e": (1.0, 1.0), "hybrid-f": (1.0, 1.0),
            "beta035": (0.35, 0.35),
        }[state]
        disabled = (
            attention if state == "hybrid-e" else mlp if state == "hybrid-f" else []
        )
        result[state] = {
            "default": 0.0,
            "layer_strengths": {i: early if i < 3 else late for i in range(28)},
            "target_strengths": dict.fromkeys(disabled, 0.0),
            "active_target_count": ACTIVE_TARGETS[state],
            "inactive_target_count": 196 - ACTIVE_TARGETS[state],
            "groups": groups,
        }
    return result


def validate_plan(plan: dict, original: dict, legacy: Any) -> list[dict]:
    """Inherit sampler, evidence and resource guards; freeze the new workload."""
    if plan["states"] != list(STATES) or plan["active_targets"] != ACTIVE_TARGETS:
        raise ValueError("refinement state order/count differs")
    # Apply the existing exact conditioning/resource contract, not another copy.
    inherited = {**plan, "states": list(legacy.STATES),
                 "active_targets": legacy.ACTIVE_TARGETS}
    cases = legacy.validate_plan(inherited, original)
    source = Path(__file__).parents[1] / plan["development_manifest"]
    if hashlib.sha256(source.read_bytes()).hexdigest() != plan[
        "development_manifest_sha256"
    ]:
        raise ValueError("frozen development corpus hash differs")
    frozen = json.loads(source.read_text(encoding="utf-8"))
    if plan["development_cases"] != frozen or len(frozen) != 10:
        raise ValueError("development cases differ from the published corpus")
    if any(c["seed"] != 65 for c in frozen):
        raise ValueError("development seed differs")
    return cases


def trajectory_schedule(cases: list[dict], development: list[dict]) -> list[tuple]:
    """Generate C--F and matched .35 before A/.35 development speech."""
    return [
        ("free", state, case, None) for state in STATES for case in cases
    ] + [
        ("development", state, case, None)
        for state in ("hybrid-a", "beta035") for case in development
    ]
