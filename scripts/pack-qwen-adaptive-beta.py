"""Verify and blind existing adaptive-beta free WAVs; never synthesize audio."""

from __future__ import annotations

import argparse
import hashlib
import json
import random
import shutil
import wave
from decimal import Decimal, InvalidOperation
from pathlib import Path
from typing import Any

_ANCHOR = Decimal("0.35")
_QUALITY_CONTROLS = {_ANCHOR, Decimal("0.49")}
_OUTER_COMPLETE = "completed_hybrid_lora_campaign_not_speech_acceptance"
_PHASES = ("quality", "screen")
_ROW_FIELDS = {"trace", "wav", "case", "assessment"}


def _fingerprint(path: Path) -> dict:
    with path.open("rb") as stream:
        return {
            "bytes": path.stat().st_size,
            "sha256": hashlib.file_digest(stream, "sha256").hexdigest(),
        }


def _bound(tree: Path, record: dict) -> Path:
    path = Path(record["path"])
    if not path.is_absolute():
        raise ValueError(f"expected an absolute runner binding: {path}")
    path = path.resolve(strict=True)
    if not path.is_relative_to(tree) or not path.is_file():
        raise ValueError(f"source is outside the local acceptance tree: {path}")
    if any(record.get(k) != v for k, v in _fingerprint(path).items()):
        raise ValueError(f"source bytes/SHA-256 changed: {path}")
    return path


def _identity(workspace: Path, path: Path, fingerprint: dict) -> dict:
    return {
        "path": path.relative_to(workspace).as_posix(),
        **{k: fingerprint[k] for k in ("bytes", "sha256")},
    }


def _read_row(tree: Path, row: dict) -> tuple[Path, Path, Any]:
    trace_path = _bound(tree, row["trace"])
    wav_path = _bound(tree, row["wav"])
    if trace_path.name != "trace.json" or wav_path != trace_path.with_name("audio.wav"):
        raise ValueError("unmatched trace/WAV destinations")
    trace = json.loads(trace_path.read_text(encoding="utf-8"))
    if (
        trace["case"] != row["case"]
        or trace["replay"] is not None
        or trace["stop"]["token_frame_alignment"] != "verified"
        or not trace["inputs"]
        or trace["inputs"][0]["cache_length_before"] != 0
    ):
        raise ValueError(f"not an aligned free utterance: {trace_path}")
    bound = [v for v in trace["artifacts"] if Path(v["path"]).name == "audio.wav"]
    if len(bound) != 1 or bound[0] != row["wav"]:
        raise ValueError(f"trace does not bind the WAV: {trace_path}")
    with wave.open(str(wav_path), "rb") as audio:
        if (
            audio.getnchannels() != 1
            or audio.getframerate() != trace["sample_rate"]
            or audio.getnframes() != trace["samples"]
        ):
            raise ValueError("WAV header differs from the saved trace")
    # A legitimate zero-frame utterance remains silent. Do not repair/pad it.
    return trace_path, wav_path, trace["inputs"][0]


def _beta(label: str) -> Decimal:
    try:
        beta = Decimal(label)
    except InvalidOperation as exc:
        raise ValueError(f"invalid beta in results: {label}") from exc
    if (
        not beta.is_finite()
        or not _ANCHOR <= beta <= Decimal(".50")
        or (beta % Decimal(".0025"))
    ):
        raise ValueError(f"invalid beta in results: {label}")
    return beta


def _case_id(row: dict) -> str:
    if not _ROW_FIELDS <= row.keys() or row["assessment"].get("status") not in {
        "clear",
        "suspect",
    }:
        raise ValueError("completed case missing evidence or mechanical assessment")
    case = row["case"]
    if (
        not {"name", "text", "seed", "language", "max_new_tokens"} <= case.keys()
        or type(case["seed"]) is not int
        or not case["text"]
    ):
        raise ValueError("completed case lacks exact text/seed/language binding")
    return f"{case['name']}-{case['seed']}"


def _pairs(
    rows: list,
    phase: str,
    eligible: set[Decimal] | None = None,
    full_suite: set[str] | None = None,
) -> list:
    points: dict[Decimal, dict[str, dict]] = {}
    for row in rows:
        if row.get("phase") != phase or row.get("status") != "completed":
            continue
        beta = _beta(row["beta"])
        if eligible is not None and beta not in eligible:
            continue
        key = _case_id(row)
        beta_rows = points.setdefault(beta, {})
        if key in beta_rows:
            raise ValueError(f"duplicate utterance at one beta/phase: {key}")
        beta_rows[key] = row
    if _ANCHOR not in points or (
        full_suite is not None and points[_ANCHOR].keys() != full_suite
    ):
        return []
    anchors = points[_ANCHOR]
    pairs = []
    for beta, cases in sorted(points.items()):
        if beta == _ANCHOR:
            continue
        if eligible is not None and cases.keys() != anchors.keys():
            # Auto mode requires a completed suite, not a few early cells.
            continue
        for case_id in sorted(cases.keys() & anchors.keys()):
            row, anchor = cases[case_id], anchors[case_id]
            if row["case"] != anchor["case"]:
                raise ValueError(f"the same case ID has different settings: {case_id}")
            pairs.append((case_id, anchor, row))
    return pairs


def _quality_groups(adaptive: dict) -> list:
    """Keep only complete suites, with no archived rows in fresh pairs."""
    completed = [_beta(value) for value in adaptive["quality_betas_completed"]]
    betas = set(completed)
    shortlist = adaptive.get("stage") == "shortlist"
    controls = set() if shortlist else _QUALITY_CONTROLS
    if shortlist:
        if (
            adaptive["status"] != "quality_complete"
            or completed != [Decimal("0.40"), Decimal("0.49")]
            or adaptive["quality_betas_planned"] != ["0.40", "0.49"]
            or len(adaptive["quality_case_ids"]) != 20
            or len(adaptive["rows"]) != 40
        ):
            raise ValueError("shortlist requires both complete fresh suites")
    elif not (controls < betas and len(betas) == len(completed)):
        raise ValueError("quality comparison requires both controls and a new suite")
    if max(betas) != Decimal("0.49"):
        raise ValueError("quality comparison is bounded by the .35 and .49 controls")
    planned = {_beta(value) for value in adaptive["quality_betas_planned"]}
    new_betas = betas - controls
    if not new_betas <= planned or (
        adaptive["status"] == "quality_complete" and new_betas != planned
    ):
        raise ValueError("selected beta suites do not match the quality plan")
    case_ids = adaptive["quality_case_ids"]
    expected_cases = set(case_ids)
    if not expected_cases or len(case_ids) != len(expected_cases):
        raise ValueError("quality corpus case IDs must be nonempty and unique")

    points: dict[Decimal, dict[str, dict]] = {b: {} for b in betas}
    for row in adaptive["rows"]:
        if row.get("phase") != "quality" or row.get("status") != "completed":
            continue
        beta = _beta(row["beta"])
        if beta not in points:
            continue  # Preserve incomplete points in results, not in the comparison.
        source = "archived_control" if beta in controls else "generated"
        if row.get("source") != source:
            raise ValueError(f"unexpected quality row source for beta={beta}")
        case_id = _case_id(row)
        if case_id in points[beta]:
            raise ValueError(f"duplicate utterance at one beta: {case_id}")
        points[beta][case_id] = row
    if any(cases.keys() != expected_cases for cases in points.values()):
        raise ValueError("every selected beta must cover the exact quality corpus")

    groups = []
    for case_id in sorted(expected_cases):
        members = [points[beta][case_id] for beta in sorted(betas)]
        if any(row["case"] != members[0]["case"] for row in members[1:]):
            raise ValueError(f"the same case ID has different settings: {case_id}")
        groups.append((case_id, *members))
    return groups


def _classified_groups(
    workspace: Path, results: Path, result: dict, seed: int,
) -> list:
    """Rebuild the exact schedule, including partially reused .45, from the plan."""
    import qwen_adaptive_beta_quality as quality

    suite = result["adaptive_beta_quality"]
    stage = suite["stage"]
    plan_path = quality.frozen_plan(stage)
    if _bound(plan_path.parent, result["plan"]) != plan_path:
        raise ValueError("unexpected frozen comparison plan")
    plan = json.loads(plan_path.read_bytes())
    settings = plan["quality_followup"]
    cases, classes = quality.classified_cases(settings)
    betas = settings["betas"]
    completed = [*quality.PAIRED_BETAS, *betas] if stage == "contrast" else betas
    if (
        result["status"] != _OUTER_COMPLETE or result["checkpoint_writes"] is not False
        or result["initial_state"] != result["final_state"]
        or result["reference"]["sha256"] != plan["adaptive"]["reference_sha256"]
        or seed != settings["shuffle_seed"] or suite["status"] != "quality_complete"
        or suite["quality_betas_completed"] != completed
        or suite["quality_betas_planned"] != betas
        or suite["quality_case_ids"] != list(classes)
        or len(suite["rows"]) != len(cases) * len(completed)
    ):
        raise ValueError("incomplete or changed classified comparison")
    quality.validate_transcript(plan, result["reference_text"])
    base = json.loads(results.with_name("base-identity.json").read_bytes())
    ledgers, archived, _, weights = quality.classified_inputs(
        workspace, plan, {"base": base}
    )
    if ledgers != suite["baseline_results"]:
        raise ValueError("changed comparison ledger")
    for beta in betas:
        state = suite["weights"][beta]
        if (
            len(state["target_sha256"]) != 196
            or state["counts"] != weights["0.40"]["counts"]
            or (
                beta in weights
                and state != {**weights[beta], "matches_archived_state": True}
            )
        ):
            raise ValueError("changed comparison weights")
    reused = {(r["beta"], _case_id(r)): r for r in archived}
    expected = dict(zip(classes, cases, strict=True))
    cells = {}
    for row in suite["rows"]:
        key, beta = _case_id(row), row["beta"]
        cell = (beta, key)
        if (
            cell in cells or beta not in completed or row["case"] != expected.get(key)
            or row["phase"] != "quality" or row["status"] != "completed"
            or row["utterance_class"] != classes[key]
            or row["audible_speech"] != "not_assessed"
            or row["pronunciation"] != "not_assessed"
            or row["assessment"]["speech_quality"] != "not_assessed"
        ):
            raise ValueError(f"unmatched classified row: {cell}")
        if cell in reused:
            if row != reused[cell]:
                raise ValueError(f"changed archived control: {cell}")
        elif (
            row["source"] != "generated"
            or Path(row["trace"]["path"]).resolve().parent
            != results.parent / "adaptive_beta_quality" / f"quality-beta-{beta}" / key
        ):
            raise ValueError(f"unexpected fresh source: {cell}")
        cells[cell] = row
    return [
        (key, *(cells[b, key] for b in sorted(completed))) for key in sorted(classes)
    ]


def _write(path: Path, obj: dict) -> None:
    with path.open("x", encoding="utf-8", newline="\n") as out:
        json.dump(obj, out, ensure_ascii=False, allow_nan=False, indent=2)
        out.write("\n")


def pack(
    workspace: Path,
    results_path: Path,
    output: Path,
    *,
    phase: str = "auto",
    seed: int = 20261206,
) -> Path:
    """Create the listener packet and return the separate answer-key path."""
    workspace = workspace.resolve(strict=True)
    tree = (workspace / ".tmp" / "base-acceptance").resolve(strict=True)
    results_path = results_path.resolve(strict=True)
    output = output.resolve()
    key_path = output.with_name(output.name + ".key.json")
    if (
        not tree.is_relative_to(workspace)
        or not results_path.is_relative_to(tree)
        or results_path.name != "results.json"
        or not output.is_relative_to(tree)
        or output == tree
        or not output.parent.is_dir()
        or output.exists()
        or key_path.exists()
        or key_path.is_symlink()
    ):
        raise ValueError(
            "use an existing local results.json and a new packet directory"
        )
    if phase not in ("auto", *_PHASES) or type(seed) is not int:
        raise ValueError("choose a valid phase and integer shuffle seed")
    result_id = _identity(workspace, results_path, _fingerprint(results_path))
    result = json.loads(results_path.read_text(encoding="utf-8"))
    followup = "adaptive_beta_quality" in result
    if followup and phase == "screen":
        raise ValueError("quality follow-up results have no screen phase")
    adaptive = result["adaptive_beta_quality" if followup else "adaptive_beta"]
    shortlist = followup and adaptive.get("stage") == "shortlist"
    classified = followup and adaptive.get("stage") in ("contrast", "policy")
    permitted = (
        {"quality_complete", "quality_partial"}
        if followup else {"screen_complete", "qualified_partial"}
    )
    if (
        result["status"]
        not in {
            _OUTER_COMPLETE,
            "partial_soft_deadline",
            "incomplete_adaptive_beta_screen",
        }
        or result.get("base_restored") is not True
        or result.get("baseline_after_restore_exact") is not True
        or (followup and result.get("baseline_before_adaptive_exact") is not True)
        or (shortlist and result["status"] != _OUTER_COMPLETE)
        or adaptive.get("status") not in permitted
    ):
        raise ValueError("campaign did not qualify exact Base restoration")
    if followup:
        groups = (
            _classified_groups(workspace, results_path, result, seed)
            if classified else _quality_groups(adaptive)
        )
        phase = "quality"
    else:
        for name in _PHASES if phase == "auto" else (phase,):
            eligible = (
                {_beta(value) for value in adaptive.get("quality_betas_completed", [])}
                if phase == "auto" and name == "quality"
                else None
            )
            quality_case_ids = adaptive.get("quality_case_ids")
            full_suite = (
                set(quality_case_ids)
                if eligible is not None and quality_case_ids is not None
                else None
            )
            groups = _pairs(adaptive["rows"], name, eligible, full_suite)
            if groups:
                phase = name
                break
        else:
            raise ValueError("no complete same-case/same-seed pair with beta=.35")
    reference = _bound(tree, result["reference"])
    with wave.open(str(reference), "rb") as ref:
        if not ref.getnframes():
            raise ValueError("empty listening reference")

    # Validate selected source files before creating any packet files. Multiple
    # candidates can share exactly the same control utterance.
    cached: dict[int, tuple] = {}
    plan = []
    for case_id, *members in groups:
        outgoing = []
        prefill = None
        used_traces = set()
        for row in members:
            row_id = id(row)
            if row_id not in cached:
                cached[row_id] = _read_row(tree, row)
            trace, source, first = cached[row_id]
            if shortlist:
                expected = (
                    results_path.parent / "adaptive_beta_quality"
                    / f"quality-beta-{row['beta']}" / case_id
                )
                if source.parent != expected:
                    raise ValueError(
                        f"shortlist source outside its fresh case: {case_id}"
                    )
            if prefill is not None and prefill != first:
                raise ValueError(f"unpaired prefill: {case_id}")
            prefill = first
            if trace in used_traces:
                raise ValueError(f"same free trace used for differing beta: {case_id}")
            used_traces.add(trace)
            outgoing.append((row, trace, source))
        plan.append((case_id, outgoing))
    if _identity(workspace, results_path, _fingerprint(results_path)) != result_id:
        raise ValueError("campaign result changed while packaging")
    rng = random.Random(seed)
    by_phrase: dict[str, list] = {}
    for case_id, pair in plan:
        by_phrase.setdefault(pair[0][0]["case"]["text"], []).append((case_id, pair))
    phrases = sorted(by_phrase)
    rng.shuffle(phrases)
    plan = []
    for phrase in phrases:
        group = by_phrase[phrase]
        rng.shuffle(group)
        plan.extend(group)

    output.mkdir(exist_ok=False)

    def copy(src: Path, name: str, expected: dict) -> dict:
        dest = output / name
        with src.open("rb") as stream, dest.open("xb") as target:
            shutil.copyfileobj(stream, target)
        value = _identity(workspace, dest, _fingerprint(dest))
        if any(value[k] != expected[k] for k in ("bytes", "sha256")):
            raise ValueError(f"byte-for-byte copy mismatch: {dest}")
        return value

    ref_name = "00-reference.wav"
    ref_id = copy(reference, ref_name, result["reference"])
    public = []
    answers = []
    unit = "group" if followup else "pair"
    intro = (
        "Compare tracks within each group for "
        if followup
        else "Pairs with the same phrase are grouped. Compare each pair for "
    )
    next_track = 1
    for i, (case_id, members) in enumerate(plan, 1):
        rng.shuffle(members)
        tracks = []
        for row, trace, source in members:
            name = f"{next_track:02d}.wav"
            next_track += 1
            artifact = copy(source, name, row["wav"])
            tracks.append(name)
            answers.append(
                {
                    unit: i,
                    "track": name,
                    "beta": row["beta"],
                    "case_id": case_id,
                    "case": row["case"],
                    "file": artifact,
                    "source": _identity(workspace, source, row["wav"]),
                    "trace": _identity(workspace, trace, row["trace"]),
                    "generation_source": row.get("source"),
                    **(
                        {"utterance_class": row["utterance_class"]}
                        if classified else {}
                    ),
                    "mechanical_assessment": row["assessment"],
                    "human_listening": "not_assessed",
                }
            )
        public.append(
            {unit: i, "tracks": tracks, "expected_text": members[0][0]["case"]["text"]}
        )
    _write(
        output / "index.json",
        {
            "reference": ref_name,
            f"{unit}s": public,
            "instructions": (
                f"{intro}intelligibility, exact words and stress, extra sounds, "
                "pacing, final syllables, natural ending, and voice similarity to "
                "00-reference.wav. "
                "Use only the track numbers. Report no preference if they sound alike."
            ),
        },
    )
    _write(
        key_path,
        {
            "source_results": result_id,
            "phase": phase,
            "shuffle_seed": seed,
            "point_status": adaptive.get("point_status", {}),
            "scope": (
                "exploratory blind listening; not a speech-quality or release verdict"
            ),
            "reference": {
                "file": ref_id,
                "source": _identity(workspace, reference, result["reference"]),
            },
            "tracks": answers,
        },
    )
    return key_path


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--workspace", type=Path, required=True)
    cli.add_argument("--results", type=Path, required=True)
    cli.add_argument("--output", type=Path, required=True)
    cli.add_argument("--phase", choices=("auto", *_PHASES), default="auto")
    cli.add_argument("--seed", type=int, default=20261206)
    args = cli.parse_args()
    print(
        pack(
            args.workspace, args.results, args.output, phase=args.phase, seed=args.seed
        )
    )
