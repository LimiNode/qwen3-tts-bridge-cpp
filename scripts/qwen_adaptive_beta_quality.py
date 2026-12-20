"""Compare frozen development cases or a fresh, paired shortlist."""

from __future__ import annotations

import hashlib
import json
import re
import time
import wave
from pathlib import Path
from typing import Any

import qwen_adaptive_beta as adaptive

EXPECTED_COUNTS = adaptive.EXPECTED_COUNTS
configurations = adaptive.configurations
trajectory_schedule = adaptive.trajectory_schedule
validate_transcript = adaptive.validate_transcript

CONTROL_BETAS = ("0.35", "0.49")
STAGES = {
    "interior": ("0.40", "0.45"),
    "near_anchor": ("0.36", "0.37", "0.38"),
    "shortlist": ("0.40", "0.49"),
}
_OUTER_COMPLETE = "completed_hybrid_lora_campaign_not_speech_acceptance"
_MATCHED_SOURCES = (
    "run-qwen-causal-stage1.py",
    "research_qwen_causal.py",
    "research_qwen_replay.py",
    "research_qwen_eos.py",
    "lora_beta_pilot.py",
    "source_lab_identity.py",
)


def _sha256(path: Path) -> str:
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def validate_plan(plan: dict, original: dict, legacy: Any) -> list:
    """Keep the original generation contract but freeze independent quality stages."""
    settings = plan["quality_followup"]
    fields = {"stage", "betas", "baseline_results", "baseline_results_sha256"}
    if settings["stage"] == "shortlist":
        fields.add("shortlist")
    if (
        set(settings) != fields
        or tuple(settings["betas"]) != STAGES.get(settings["stage"])
    ):
        raise ValueError("unexpected quality continuation stage or beta order")
    if (
        not re.fullmatch(r"[a-f0-9]{64}", settings["baseline_results_sha256"])
        or Path(settings["baseline_results"]).is_absolute()
        or Path(settings["baseline_results"]).parts[:2] != (".tmp", "base-acceptance")
    ):
        raise ValueError("quality continuation requires a bound local baseline")
    if settings["stage"] == "shortlist":
        if plan["adaptive"]["min_quality_seconds"] < 550:
            raise ValueError("shortlist requires time for two fresh suites")
        _shortlist_cases(settings["shortlist"], adaptive.load_cases(plan))
    return adaptive.validate_plan(plan, original, legacy)


def _shortlist_cases(spec: dict, frozen: dict) -> list[dict]:
    """Cross eight original texts and two fresh contexts with unused seeds."""
    known = {adaptive.case_id(c): c for rows in frozen.values() for c in rows}
    repeat, fresh = spec.get("repeat_cases"), spec.get("fresh_phrases")
    seeds = spec.get("seeds")
    if (
        set(spec) != {"repeat_cases", "fresh_phrases", "seeds"}
        or not isinstance(seeds, list) or len(seeds) != 2
        or any(type(s) is not int or not 0 <= s < 2**32 for s in seeds)
        or len(set(seeds)) != 2
        or set(seeds) & {c["seed"] for c in known.values()}
        or not isinstance(repeat, list) or len(repeat) != 8
        or any(not isinstance(key, str) or key not in known for key in repeat)
        or len({known[key]["name"] for key in repeat}) != 8
        or not isinstance(fresh, dict) or len(fresh) != 2
        or fresh.keys() & {c["name"] for c in known.values()}
        or any(
            not re.fullmatch(r"ru-[a-z0-9-]+", name)
            or not isinstance(text, str) or not text or text.strip() != text
            for name, text in fresh.items()
        )
        or len(set(fresh.values())) != 2
        or set(fresh.values()) & {c["text"] for c in known.values()}
    ):
        raise ValueError("invalid or reused shortlist cases/seeds")
    phrases = [known[key] for key in repeat] + [
        {"name": name, "text": text, "language": "Russian", "max_new_tokens": 128}
        for name, text in fresh.items()
    ]
    return [{**c, "seed": seed} for seed in seeds for c in phrases]


def _bound(tree: Path, entry: dict) -> Path:
    path = Path(entry["path"]).resolve(strict=True)
    if (
        not Path(entry["path"]).is_absolute()
        or not path.is_relative_to(tree)
        or not path.is_file()
        or path.stat().st_size != entry["bytes"]
        or _sha256(path) != entry["sha256"]
    ):
        raise ValueError(f"baseline artifact identity failed: {path}")
    return path


def _control_prefill(tree: Path, row: dict, case: dict) -> dict:
    trace_path = _bound(tree, row["trace"])
    wav_path = _bound(tree, row["wav"])
    trace = json.loads(trace_path.read_bytes())
    stop = trace["stop"]
    inputs = trace["inputs"]
    if (
        trace_path.name != "trace.json"
        or wav_path != trace_path.with_name("audio.wav")
        or trace["case"] != case
        or trace["replay"] is not None
        or stop["token_frame_alignment"] != "verified"
        or stop["code_groups"] != 16
        or stop["observation_enabled"] is not True
        or not inputs
        or inputs[0]["cache_length_before"] != 0
        or row["wav"] not in trace["artifacts"]
    ):
        raise ValueError(f"baseline lacks an aligned free utterance: {trace_path}")
    with wave.open(str(wav_path), "rb") as audio:
        if (
            audio.getnchannels() != 1
            or audio.getframerate() != trace["sample_rate"]
            or audio.getnframes() != trace["samples"]
        ):
            raise ValueError(f"baseline trace/WAV mismatch: {wav_path}")
    return inputs[0]


def load_baseline(
    root: Path, plan: dict, frozen: dict, identities: dict,
) -> tuple[dict, list[dict], dict[str, dict], dict[str, dict]]:
    """Rehash and authenticate the same exact archived control recordings."""
    settings = plan["quality_followup"]
    tree = (root / ".tmp" / "base-acceptance").resolve(strict=True)
    path = (root / settings["baseline_results"]).resolve(strict=True)
    if not path.is_relative_to(tree) or path.name != "results.json":
        raise ValueError("baseline results must be inside local acceptance")
    raw = path.read_bytes()
    if hashlib.sha256(raw).hexdigest() != settings["baseline_results_sha256"]:
        raise ValueError("baseline results digest differs")
    baseline = json.loads(raw)
    if (
        baseline["status"] != _OUTER_COMPLETE
        or not all(baseline[key] is True for key in (
            "base_restored", "baseline_before_adaptive_exact",
            "baseline_after_restore_exact",
        ))
        or baseline["initial_state"] != baseline["final_state"]
        or baseline["checkpoint_writes"] is not False
        or baseline["development_manifest"]["sha256"]
        != plan["development_manifest_sha256"]
        or baseline["reference"]["sha256"] != plan["adaptive"]["reference_sha256"]
        or [item["sha256"] for item in baseline["previous_results"]]
        != [plan["stage1_results_sha256"], plan["history_results_sha256"]]
    ):
        raise ValueError("baseline campaign did not qualify the same controls")
    validate_transcript(plan, baseline["reference_text"])
    _bound(tree, baseline["reference"])
    archived_base = json.loads(path.with_name("base-identity.json").read_bytes())
    if archived_base != identities["base"]:
        raise ValueError("baseline Base identity differs")
    source_bindings = {
        Path(binding["path"]).name: binding["sha256"] for binding in baseline["scripts"]
    }
    if any(
        _sha256(Path(__file__).with_name(name)) != source_bindings.get(name)
        for name in _MATCHED_SOURCES
    ):
        raise ValueError("baseline generation source differs")

    adaptive_result = baseline["adaptive_beta"]
    wanted = {adaptive.case_id(row): row for row in frozen["quality"]}
    if not (
        set(CONTROL_BETAS).issubset(adaptive_result["quality_betas_completed"])
        and adaptive_result["quality_case_ids"] == list(wanted)
    ):
        raise ValueError("baseline lacks a complete frozen control suite")
    rows_by_cell: dict[tuple[str, str], dict] = {}
    prefill_by_case: dict[str, dict] = {}
    for row in adaptive_result["rows"]:
        if row["phase"] != "quality" or row["beta"] not in CONTROL_BETAS:
            continue
        key = adaptive.case_id(row["case"])
        cell = (row["beta"], key)
        if (
            key not in wanted or cell in rows_by_cell
            or row["case"] != wanted[key]
            or row["status"] != "completed"
        ):
            raise ValueError(f"unexpected baseline row: {cell}")
        prefill = _control_prefill(path.parent, row, wanted[key])
        if prefill != prefill_by_case.setdefault(key, prefill):
            raise ValueError(f"baseline controls have different prefill: {key}")
        rows_by_cell[cell] = {
            **row, "archive_source": row["source"], "source": "archived_control",
        }
    expected_cells = [(beta, key) for beta in CONTROL_BETAS for key in wanted]
    if set(expected_cells) != rows_by_cell.keys():
        raise ValueError("baseline does not contain every frozen control row")
    rows = [rows_by_cell[cell] for cell in expected_cells]
    result_artifact = {
        "path": str(path), "sha256": settings["baseline_results_sha256"],
        "bytes": len(raw),
    }
    return result_artifact, rows, prefill_by_case, adaptive_result["weights"]


def run_campaign(
    *, root: Path, tts: Any, pilot: Any, runner: Any, legacy: Any, prompt: Any,
    generation: dict, identities: dict, plan: dict, output: Path, deadline: float,
    **_: Any,
) -> dict:
    """Keep archived controls for the old corpus, never for a new seed."""
    frozen = adaptive.load_cases(plan)
    baseline, controls, prefill, archived_weights = load_baseline(
        root, plan, frozen, identities
    )
    settings = plan["quality_followup"]
    betas = settings["betas"]
    shortlist = settings["stage"] == "shortlist"
    cases = frozen["quality"]
    if shortlist:
        cases = _shortlist_cases(settings["shortlist"], frozen)
        if any(not archived_weights.get(beta) for beta in betas):
            raise ValueError("shortlist is missing an archived weight identity")
        # Only the historical state is reused. Pair conditioning on fresh seeds.
        controls, prefill = [], {}
    completed = [] if shortlist else list(CONTROL_BETAS)
    expected = [*completed, *betas]
    output.mkdir()
    journal = output / "progress.json"
    result: dict[str, Any] = {
        "status": "running",
        "stage": settings["stage"],
        "baseline_results": baseline,
        "rows": controls.copy(),
        "weights": {},
        "quality_case_ids": [adaptive.case_id(case) for case in cases],
        "quality_betas_planned": betas,
        "quality_betas_completed": completed,
        "quality_admissions": [],
        "listening": "not_assessed",
        "release_status": "blocked",
    }
    short_names = {case["name"] for case in frozen["screen"]}
    minimum_cost = plan["adaptive"]["min_quality_seconds"]

    def run_point(beta: str) -> bool:
        strength = float(beta)
        with pilot.selective(default=strength):
            config = {
                "default": strength, "layer_strengths": {},
                "active_target_count": adaptive.TARGET_COUNT,
            }
            digests: dict[str, str] = {}
            counts = legacy.verify_weight_state(
                pilot, config, identities, target_digests=digests
            )
            weight_record = {"target_sha256": digests, "counts": counts}
            old = archived_weights.get(beta)
            if len(digests) != adaptive.TARGET_COUNT or (
                old is not None and old != weight_record
            ):
                raise ValueError(f"failed exact global-beta weight binding: {beta}")
            result["weights"][beta] = {
                **weight_record, "matches_archived_state": old is not None,
            }
            adaptive._publish(journal, result)
            for case in cases:
                if time.monotonic() >= deadline:
                    return False
                key = adaptive.case_id(case)
                directory = output / f"quality-beta-{beta}" / key
                run = runner.trajectory(
                    tts, prompt, case, generation, directory,
                    observed=True, compact=True,
                )
                first = run["inputs"][0]
                if shortlist and not completed:
                    prefill[key] = first
                if (
                    not first or first["cache_length_before"] != 0
                    or first != prefill[key]
                ):
                    raise ValueError(f"matched source prefill differs: {key}")
                if not run["effective"] or len(run["effective"]) != len(run["logits"]):
                    raise ValueError(f"incomplete raw/effective pairing: {key}")
                pcm, codes = run["pcm"], run["codes"]
                if codes.ndim != 2 or codes.shape[1] != 16:
                    raise ValueError("trajectory did not capture all 16 codebooks")
                result["rows"].append({
                    "phase": "quality", "beta": beta, "case": case,
                    "status": "completed", "source": "generated",
                    "trace": runner.artifact(directory / "trace.json"),
                    "wav": runner.artifact(directory / "audio.wav"),
                    "assessment": adaptive.assess(
                        run["receipt"]["stop"], frames=len(codes),
                        samples=int(pcm.size),
                        peak=float(abs(pcm).max()) if pcm.size else 0.0,
                        short=case["name"] in short_names,
                    ),
                })
                adaptive._publish(journal, result)
        return True

    for index, beta in enumerate(betas):
        start = time.monotonic()
        remaining = max(0, deadline - start)
        needed = minimum_cost * (len(betas) - index if shortlist else 1)
        admit = remaining >= needed
        result["quality_admissions"].append({
            "beta": beta, "min_seconds": needed,
            "remaining_seconds": remaining, "admitted": admit,
        })
        adaptive._publish(journal, result)
        if not admit or not run_point(beta):
            break
        completed.append(beta)
        minimum_cost = max(minimum_cost, time.monotonic() - start)
        adaptive._publish(journal, result)

    if completed == expected:
        result["status"] = "quality_complete"
    elif len(result["rows"]) > len(controls):
        result["status"] = "quality_partial"
    else:
        result["status"] = "not_run"
    adaptive._publish(journal, result)
    return result
