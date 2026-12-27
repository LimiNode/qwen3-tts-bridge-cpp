"""Observed global-beta screening on one qualified resident Base model."""

from __future__ import annotations

import hashlib
import json
import math
import os
import re
import time
from pathlib import Path
from typing import Any

from qwen_beta_search import COARSE, decide

EXPECTED_COUNTS = {"free": 0, "development": 0}
ANCHOR = COARSE[0]
TARGET_COUNT = 196


def configurations(keys: Any, groups: Any) -> dict:
    if len(keys) != TARGET_COUNT:
        raise ValueError("global beta requires exactly 196 adapter targets")
    return {}


def trajectory_schedule(cases: list, development: list) -> list:
    return []  # Only the campaign below changes weights.


def validate_plan(plan: dict, original: dict, legacy: Any) -> list:
    if any(plan[field] for field in ("states", "active_targets", "development_cases")):
        raise ValueError("adaptive plan cannot schedule legacy interventions")
    settings = plan["adaptive"]
    if not (
        4 <= settings["max_points"] <= 7
        and 2 <= settings["max_quality_betas"] <= 4
        and settings["min_screen_seconds"] >= 145
        and settings["min_quality_seconds"] >= 255
        and plan["limits"]["soft_stop_seconds"] <= 1500
        and 0 < plan["limits"]["max_rss_bytes"] <= 24 * 1024**3
    ):
        raise ValueError("adaptive plan exceeds the bounded window")
    load_cases(plan)
    if original["reference_sha256"] != settings["reference_sha256"]:
        raise ValueError("adaptive reference WAV differs from frozen Base control")
    compatibility = {
        **plan, "states": list(legacy.STATES), "active_targets": legacy.ACTIVE_TARGETS,
    }
    return legacy.validate_plan(compatibility, original)


def validate_transcript(plan: dict, transcript: str) -> None:
    digest = hashlib.sha256(transcript.encode("utf-8")).hexdigest()
    if digest != plan["adaptive"]["reference_text_sha256"]:
        raise ValueError("adaptive reference transcript differs")


def case_id(case: dict) -> str:
    return f"{case['name']}-{case['seed']}"


def load_cases(plan: dict) -> dict[str, list[dict]]:
    repo = Path(__file__).resolve().parents[1]
    path = (repo / plan["development_manifest"]).resolve(strict=True)
    if repo / "docs" / "cmp50hx-research" not in path.parents:
        raise ValueError("adaptive cases must be checked into docs/cmp50hx-research")
    raw = path.read_bytes()
    if hashlib.sha256(raw).hexdigest() != plan["development_manifest_sha256"]:
        raise ValueError("frozen adaptive corpus digest differs")
    cases = json.loads(raw)
    if set(cases) != {"screen", "quality"}:
        raise ValueError("adaptive corpus has unexpected phases")
    seen: dict[str, dict] = {}
    for phase, rows in cases.items():
        if len(rows) != 8 or len({case_id(row) for row in rows}) != 8:
            raise ValueError(f"{phase} requires eight unique frozen cases")
        for row in rows:
            if (
                set(row) != {"name", "text", "seed", "language", "max_new_tokens"}
                or not re.fullmatch(r"[a-z0-9-]+", row["name"])
                or not isinstance(row["text"], str)
                or not row["text"].strip()
                or type(row["seed"]) is not int
                or not 0 <= row["seed"] < 2**32
                or row["language"] not in {"Russian", "English"}
                or row["max_new_tokens"] not in (
                    (128,) if phase == "screen" else (128, 192, 256)
                )
                or row != seen.setdefault(case_id(row), row)
            ):
                raise ValueError(f"invalid or ambiguous adaptive case: {row}")
    return cases


def assess(
    stop: dict, *, frames: int, samples: int, peak: float, short: bool
) -> dict:
    """Flag mechanical anomalies. Neither label is a human quality result."""
    if (
        stop["token_frame_alignment"] != "verified"
        or stop["code_groups"] != 16
        or not stop["observation_enabled"]
        or frames != stop["complete_audio_frames"]
        or frames < 0
        or samples < 0
        or not math.isfinite(peak)
        or peak < 0.0
    ):
        raise ValueError("invalid PCM/Talker evidence")
    reason = stop["stop_reason"]
    flags = []
    if reason != "EOS":
        flags.append("max_tokens" if reason == "MAX_TOKENS" else "unexpected_stop")
    if frames == 0:
        flags.append("no_complete_codec_frames")
    if reason == "EOS" and frames <= (4 if short else 2):
        flags.append("short_eos_history")
    if samples == 0:
        flags.append("empty_pcm")
    elif peak < 1 / 32768:
        flags.append("peak_below_one_pcm16_lsb")
    elif peak >= 1:
        flags.append("pcm_at_or_over_full_scale")
    return {
        "status": "suspect" if flags else "clear",
        "flags": flags,
        "frames": frames,
        "samples": samples,
        "peak_abs": peak,
        "stop_reason": reason,
        "speech_quality": "not_assessed",
    }


def weight_neighbors(weights: dict[str, dict[str, str]]) -> list[dict]:
    """Compare actual resident bytes, not nominal alpha differences."""
    labels = sorted(weights, key=float)
    result = []
    for left, right in zip(labels, labels[1:], strict=False):
        a, b = weights[left], weights[right]
        if set(a) != set(b) or len(a) != TARGET_COUNT:
            raise ValueError("inconsistent BF16 target coverage")
        changed = sum(a[key] != b[key] for key in a)
        result.append({
            "left": left, "right": right, "changed_targets": changed,
            "identical_target_bytes": changed == 0,
        })
    return result


def quality_choices(observations: dict[str, str], limit: int) -> list[str]:
    if not all(observations.get(beta) in {"clear", "suspect"} for beta in COARSE):
        return []
    others = sorted(
        (b for b, status in observations.items() if b != ANCHOR and status == "clear"),
        key=float, reverse=True,
    )
    return [ANCHOR, *others[:limit - 1]] if others else []


def _publish(path: Path, payload: dict) -> None:
    temporary = path.with_suffix(".json.tmp")
    temporary.write_text(
        json.dumps(payload, ensure_ascii=False, indent=2, allow_nan=False) + "\n",
        encoding="utf-8",
    )
    os.replace(temporary, path)


def run_campaign(
    *, tts: Any, pilot: Any, runner: Any, legacy: Any, prompt: Any, generation: dict,
    identities: dict, plan: dict, output: Path, deadline: float, **_: Any,
) -> dict:
    """Bound admissions; keep completed rows even if the window stops early."""
    output.mkdir()
    frozen = load_cases(plan)
    settings = plan["adaptive"]
    observations: dict[str, str] = {}
    weights: dict[str, dict[str, str]] = {}
    prefill: dict[str, dict] = {}
    screen_cache: dict[tuple[str, str], dict] = {}
    screen_durations: list[float] = []
    quality_durations: list[float] = []
    screen_ids = {case_id(case) for case in frozen["screen"]}
    journal = output / "progress.json"
    result: dict[str, Any] = {
        "status": "running",
        "rows": [],
        "point_status": observations,
        "decisions": [],
        "weights": {},
        "weight_neighbors": [],
        "quality_case_ids": [case_id(case) for case in frozen["quality"]],
        "quality_betas_planned": [],
        "quality_betas_completed": [],
        "listening": "not_assessed",
        "release_status": "blocked",
    }

    def run_point(phase: str, beta: str) -> bool:
        config = {
            "default": float(beta), "layer_strengths": {},
            "active_target_count": TARGET_COUNT,
        }
        with pilot.selective(default=config["default"]):
            digests: dict[str, str] = {}
            counts = legacy.verify_weight_state(
                pilot, config, identities, target_digests=digests
            )
            if (
                len(digests) != TARGET_COUNT
                or weights.setdefault(beta, digests) != digests
            ):
                raise ValueError("failed exact global-beta weight binding")
            result["weights"][beta] = {"target_sha256": digests, "counts": counts}
            result["weight_neighbors"] = weight_neighbors(weights)
            _publish(journal, result)
            rows = []
            for case in frozen[phase]:
                if time.monotonic() >= deadline:
                    return False
                key = case_id(case)
                cached = screen_cache.get((beta, key))
                if cached is not None and cached["case"] == case:
                    row = {**cached, "phase": phase, "source": "same_run_screen"}
                else:
                    directory = output / f"{phase}-beta-{beta}" / key
                    trace = runner.trajectory(
                        tts, prompt, case, generation, directory, observed=True,
                        compact=True,
                    )
                    start_input = trace["inputs"][0]
                    if start_input != prefill.setdefault(key, start_input):
                        raise ValueError(f"matched source prefill differs: {key}")
                    if not trace["effective"] or len(trace["effective"]) != len(
                        trace["logits"]
                    ):
                        raise ValueError(f"incomplete raw/effective pairing: {key}")
                    pcm, codes = trace["pcm"], trace["codes"]
                    if codes.ndim != 2 or codes.shape[1] != 16:
                        raise ValueError("trajectory did not capture all 16 codebooks")
                    row = {
                        "phase": phase, "beta": beta, "case": case,
                        "status": "completed",
                        "source": "generated",
                        "trace": runner.artifact(directory / "trace.json"),
                        "wav": runner.artifact(directory / "audio.wav"),
                        "assessment": assess(
                            trace["receipt"]["stop"], frames=len(codes),
                            samples=int(pcm.size),
                            peak=float(abs(pcm).max()) if pcm.size else 0.0,
                            short=key in screen_ids,
                        ),
                    }
                    if phase == "screen":
                        screen_cache[beta, key] = row
                rows.append(row)
                result["rows"].append(row)
                _publish(journal, result)
        # A cell is complete only after the scoped Base restore also succeeds.
        if phase == "screen":
            observations[beta] = (
                "suspect" if any(r["assessment"]["flags"] for r in rows) else "clear"
            )
        else:
            result["quality_betas_completed"].append(beta)
        _publish(journal, result)
        return True

    while True:
        screen_cost = max([settings["min_screen_seconds"], *screen_durations])
        quality_cost = max([settings["min_quality_seconds"], *quality_durations])
        decision = decide(
            observations, remaining_points=settings["max_points"] - len(observations),
            max_batch=1,
        )
        remaining = deadline - time.monotonic()
        reserve_quality = (
            len(observations) > len(COARSE)
            and bool(quality_choices(observations, 2))
            and remaining >= 2 * quality_cost
        )
        admit = bool(decision["points"]) and remaining >= screen_cost + (
            2 * quality_cost if reserve_quality else 0
        )
        result["decisions"].append({
            **decision, "predicted_point_seconds": screen_cost,
            "remaining_seconds": max(0, remaining), "admitted": admit,
            "reserved_quality_pair": reserve_quality,
        })
        _publish(journal, result)
        if not admit:
            break
        beta = decision["points"][0]
        observations[beta] = "incomplete"
        started = time.monotonic()
        if not run_point("screen", beta):
            break
        screen_durations.append(time.monotonic() - started)

    choices = quality_choices(observations, settings["max_quality_betas"])
    result["quality_betas_planned"] = choices
    result["quality_admissions"] = []
    for index, beta in enumerate(choices):
        quality_cost = max([settings["min_quality_seconds"], *quality_durations])
        needed = (2 if index == 0 else 1) * quality_cost
        admit = deadline - time.monotonic() >= needed
        result["quality_admissions"].append({
            "beta": beta, "min_seconds": needed, "admitted": admit,
        })
        _publish(journal, result)
        if not admit:
            break
        started = time.monotonic()
        if not run_point("quality", beta):
            break
        quality_durations.append(time.monotonic() - started)

    if all(observations.get(b) in {"clear", "suspect"} for b in COARSE):
        result["status"] = "screen_complete"
    else:
        result["status"] = "qualified_partial" if result["rows"] else "not_run"
    _publish(journal, result)
    return result
