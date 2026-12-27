"""Audit the archived run-003 listening split and six free Да. traces on CPU."""

from __future__ import annotations

import argparse
import hashlib
import json
import math
import wave
from pathlib import Path

import numpy as np

REPORTS = Path(__file__).resolve().parents[1] / "docs/reports"
SCREEN = "astra-adaptive-beta-cmp50hx-20261206-run-002"
SHORTLIST = "astra-adaptive-beta-quality-cmp50hx-20261222-run-003"
EOS = 2150
CODEC = 2048
BETAS = ("0.40", "0.49")
SHORT = {"ru-yes", "ru-no", "ru-ladno", "en-all-right"}


def bound(root: Path, record: dict) -> Path:
    path = (root / record["path"]).resolve(strict=True)
    if (
        not path.is_relative_to(root)
        or path.stat().st_size != record["bytes"]
        or hashlib.sha256(path.read_bytes()).hexdigest() != record["sha256"]
    ):
        raise ValueError(f"unbound archival payload: {path}")
    return path


def split(tracks: list[dict]) -> dict:
    """Transcription of the three categories in the exact run-003 receipt."""
    defects = {3, 4, 5, 7, 18, 24, 25, 30, 40}
    reservations = {20, 36, 37, 38}
    classes = ("short_reply", "sentence")
    counts = {c: {b: [0, 0, 0] for b in BETAS} for c in classes}
    pairs = {c: [0, 0, 0] for c in classes}
    fixed = {b: [0, 0, 0] for b in BETAS}
    adaptive = [0, 0, 0]
    seen = set()
    hashes = set()
    if len(tracks) != 40:
        raise ValueError("expected 40 listening tracks")
    for start in range(0, 40, 2):
        a, b = tracks[start : start + 2]
        case = a["case"]
        if (
            a["group"] != b["group"]
            or case != b["case"]
            or a["case_id"] != b["case_id"]
            or a["case_id"] != f"{case['name']}-{case['seed']}"
            or a["case_id"] in seen
            or {a["beta"], b["beta"]} != set(BETAS)
        ):
            raise ValueError("not a unique matched pair")
        seen.add(a["case_id"])
        group = classes[0] if case["name"] in SHORT else classes[1]
        scores = {}
        for n, track in enumerate((a, b), start + 1):
            digest = track["file"]["sha256"]
            if track["track"] != f"{n:02}.wav" or digest in hashes:
                raise ValueError("wrong order or duplicate listening WAV")
            hashes.add(digest)
            category = 2 if n in defects else int(n in reservations)
            beta = track["beta"]
            scores[beta] = category
            counts[group][beta][category] += 1
            fixed[beta][category] += 1
            if beta == ("0.40" if group == "short_reply" else "0.49"):
                adaptive[category] += 1
        left, right = (scores[x] for x in BETAS)
        pairs[group][2 if left == right else int(left > right)] += 1
    return {
        "categories": ["clean", "reservation", "defect"],
        "by_class": counts,
        "fixed": fixed,
        "post_hoc": adaptive,
        "pair_columns": ["0.40 better", "0.49 better", "same category"],
        "pairs": pairs,
        "defects": sorted(defects),
        "reservations": sorted(reservations),
        "silent_track": 30,
    }


def difference(left: np.ndarray, right: np.ndarray) -> dict:
    """Compare only complete common frames; EOS is not a seventeenth code."""
    n = min(len(left), len(right))
    if n == 0 or left.shape[1:] != (16,) or right.shape[1:] != (16,):
        raise ValueError("need nonempty 16-book histories")
    diff = left[:n] != right[:n]
    cells = np.argwhere(diff)
    book0 = np.flatnonzero(diff[:, 0])
    first = None
    if cells.size:
        f, k = map(int, cells[0])
        first = [f, k, int(left[f, k]), int(right[f, k])]
    return {
        "first_frame_book_left_right": first,
        "first_cb0_frame": int(book0[0]) if book0.size else None,
        "different_books_by_common_frame": diff.sum(1).tolist(),
        "frames": [len(left), len(right)],
    }


def eos(scores: np.ndarray) -> tuple[float, int | None, float | None]:
    value = float(scores[EOS])
    if value == -math.inf:
        return 0.0, None, None
    shifted = scores.astype(np.float64) - float(scores.max())
    probability = float(np.exp(shifted[EOS]) / np.exp(shifted).sum())
    margin = value - float(scores[:CODEC].max())
    return probability, 1 + int((scores > value).sum()), margin


def processors(raw: np.ndarray, past: np.ndarray) -> tuple[np.ndarray, list[float]]:
    """Reconstruct the pinned Talker filters, not the multinomial draw."""
    scores = raw.copy()
    ids = np.unique(past)
    scores[ids] *= np.where(scores[ids] < 0, np.float32(1.05), np.float32(1 / 1.05))
    stages = [eos(scores)[0]]
    if len(past) < 2:
        scores[EOS] = -np.inf
    scores[CODEC:EOS] = -np.inf
    scores[EOS + 1 :] = -np.inf
    stages.append(eos(scores)[0])
    # Match the saved CUDA float32 reciprocal multiply and retain ties at k.
    scores *= np.float32(1 / 0.9)
    stages.append(eos(scores)[0])
    scores[scores < np.partition(scores, -50)[-50]] = -np.inf
    return scores, stages


def decisions(
    trace: dict,
    codes: np.ndarray,
    raw: np.ndarray,
    effective: np.ndarray,
) -> list:
    stop = trace["stop"]
    n = len(codes)
    selected = stop["selected_token_ids"]
    if (
        codes.shape != (n, 16)
        or codes.dtype.kind not in "iu"
        or n < 4
        or codes.min() < 0
        or codes.max() >= CODEC
        or trace["replay"] is not None
        or not stop["observation_enabled"]
        or stop["stop_reason"] != "EOS"
        or stop["eos_token_id"] != EOS
        or stop["token_frame_alignment"] != "verified"
        or stop["code_groups"] != 16
        or stop["complete_audio_frames"] != n
        or stop["codec_frame_token_ids"] != codes[:, 0].tolist()
        or selected != [*stop["codec_frame_token_ids"], EOS]
        or len(trace["metrics"]) != n + 1
        or raw.shape != (n + 1, 3072)
        or raw.shape != effective.shape
        or raw.dtype != np.float32
        or effective.dtype != np.float32
        or not np.isfinite(raw).all()
    ):
        raise ValueError("invalid observed EOS/frame/score alignment")
    rows = []
    for i, token in enumerate(selected):
        reconstructed, stages = processors(raw[i], codes[:i, 0])
        if not np.array_equal(reconstructed, effective[i]) or not np.isfinite(
            effective[i, token]
        ):
            raise ValueError(f"processor/selection mismatch at decision {i}")
        p, rank, margin = eos(raw[i])
        q, post_rank, post_margin = eos(effective[i])
        saved = trace["metrics"][i]
        if (
            saved["raw_eos_rank"] != rank
            or saved["raw_eos_margin"] != margin
            or not math.isclose(p, saved["raw_eos_probability"], rel_tol=3e-6)
            or not math.isclose(q, saved["effective_eos_probability"], rel_tol=3e-6)
        ):
            raise ValueError(f"archived EOS metrics disagree at decision {i}")
        rows.append(
            [
                i,
                token,
                p,
                rank,
                margin,
                q,
                post_rank,
                post_margin,
                int(np.isfinite(effective[i]).sum()),
                *stages,
            ]
        )
    return [
        [float(f"{v:.9g}") if isinstance(v, float) else v for v in row] for row in rows
    ]


def audit(workspace: Path) -> dict:
    root = workspace.resolve(strict=True)
    tree = (root / ".tmp/base-acceptance").resolve(strict=True)
    receipts = [
        json.loads((REPORTS / f"{name}.json").read_bytes())
        for name in (SCREEN, SHORTLIST)
    ]

    def binding(index: int, suffix: str) -> dict:
        (item,) = (
            r for r in receipts[index]["artifacts"] if r["path"].endswith(suffix)
        )
        return item

    def payload(index: int, suffix: str) -> dict:
        return json.loads(bound(root, binding(index, suffix)).read_bytes())

    key = payload(1, "/listening-quality.key.json")
    if binding(1, "/listening-quality.key.json")["sha256"] != (
        "ff45b28247f44bef3af93cf892e771ca8f98e7925076fd3504af33d3b4d9abf4"
    ) or bound(root, key["source_results"]) != bound(
        root, binding(1, "/campaign/results.json")
    ):
        raise ValueError("the listening categories apply to run-003 only")
    shortlist = payload(1, "/campaign/results.json")["adaptive_beta_quality"]
    screen = payload(0, "/campaign/results.json")["adaptive_beta"]
    sources = {}
    for track in key["tracks"]:
        (source,) = (
            row
            for row in shortlist["rows"]
            if row["case"] == track["case"] and row["beta"] == track["beta"]
        )
        file = track["file"]
        if (
            bound(root, file)
            != bound(root, binding(1, "/listening-quality/" + track["track"]))
            or file["sha256"] != source["wav"]["sha256"]
            or bound(root, track["source"]) != bound(tree, source["wav"])
            or bound(root, track["trace"]) != bound(tree, source["trace"])
            or json.loads(bound(tree, source["trace"]).read_bytes())["case"]
            != source["case"]
        ):
            raise ValueError("blind key, file and ledger disagree")
        if track["case"]["name"] == "ru-yes":
            sources[track["track"][:2]] = source
    for beta in ("0.49", "0.50"):
        (sources[f"{beta}/64"],) = (
            row
            for row in screen["rows"]
            if row["phase"] == "screen"
            and row["beta"] == beta
            and row["case"]["name"] == "ru-yes"
            and row["case"]["seed"] == 64
        )

    records, histories, prefill_scores = {}, {}, {}
    first = None
    for label, row in sources.items():
        path = bound(tree, row["trace"])
        trace = json.loads(path.read_bytes())
        artifacts = {Path(a["path"]).name: a for a in trace["artifacts"]}
        if first is None:
            first = trace["inputs"][0]
        if (
            trace["case"] != row["case"]
            or trace["case"]["text"] != "Да."
            or trace["inputs"][0] != first
            or first["cache_length_before"] != 0
            or artifacts["audio.wav"] != row["wav"]
            or set(artifacts) != {"audio.wav", "complete-codes.npy", "scores.npz"}
            or any(
                bound(path.parent, a) != path.with_name(name)
                for name, a in artifacts.items()
            )
        ):
            raise ValueError("mismatched Да. conditioning or trace")
        with wave.open(str(path.with_name("audio.wav")), "rb") as wav:
            if (
                wav.getsampwidth() != 2
                or wav.getnchannels() != 1
                or wav.getnframes() != trace["samples"]
                or wav.getframerate() != 24000
            ):
                raise ValueError("expected original PCM16")
            pcm = np.frombuffer(wav.readframes(wav.getnframes()), "<i2").astype(float)
        codes = np.load(path.with_name("complete-codes.npy"), allow_pickle=False)
        histories[label] = codes
        with np.load(path.with_name("scores.npz"), allow_pickle=False) as scores:
            timeline = decisions(
                trace, codes, scores["raw_logits"], scores["effective_scores"]
            )
            prefill = np.stack([scores[name][0] for name in scores.files])
            if not np.array_equal(
                prefill_scores.setdefault(row["beta"], prefill), prefill
            ):
                raise ValueError("prefill scores differ between seeds at the same beta")
        records[label] = {
            "beta": row["beta"],
            "seed": row["case"]["seed"],
            "sha256": {
                name: v["sha256"]
                for name, v in {"trace.json": row["trace"], **artifacts}.items()
            },
            "frames": len(codes),
            "samples": len(pcm),
            "peak_pcm16": int(abs(pcm).max()),
            "rms_dbfs": round(10 * math.log10(float((pcm**2).mean()) / 32768**2), 3),
            "decisions": timeline,
        }
    comparisons = [
        ("29", "30"),
        ("31", "32"),
        ("0.49/64", "0.50/64"),
        ("30", "0.50/64"),
    ]
    return {
        "receipts": [SCREEN, SHORTLIST],
        "same_beta_prefill_scores_equal_across_seeds": sorted(
            b
            for b in prefill_scores
            if sum(r["beta"] == b for r in records.values()) > 1
        ),
        "listening": split(key["tracks"]),
        "comparisons": {
            f"{a} vs {b}": difference(histories[a], histories[b])
            for a, b in comparisons
        },
        "columns": [
            "decision",
            "selected",
            "p_raw",
            "rank_raw",
            "margin_raw",
            "p_effective",
            "rank_effective",
            "margin_effective",
            "finite_count",
            "p_after_penalty",
            "p_after_masks",
            "p_after_temperature_before_top_k",
        ],
        "free_traces": records,
    }


def verify_plans(workspace: Path) -> dict:
    """Dry-validate manifests and archive bindings without importing a model."""
    import runpy
    from types import SimpleNamespace

    import qwen_adaptive_beta_quality as quality
    import qwen_adaptive_beta_replay as replay
    from source_lab_identity import sha256, validate_model_dir_identity

    root = workspace.resolve(strict=True)
    runner = Path(__file__).with_name("run-qwen-lora-hybrids.py")
    legacy = SimpleNamespace(**runpy.run_path(str(runner)))
    counts = {}
    for stage in quality.CLASSIFIED:
        plan = json.loads(quality.frozen_plan(stage).read_bytes())
        _, _, previous, original, identities = legacy.validate_evidence(
            plan, root, sha256
        )
        quality.validate_plan(plan, original, legacy)
        quality.validate_transcript(plan, previous["reference_text"])
        cases, _ = quality.classified_cases(plan["quality_followup"])
        ledgers, archived, _, _ = quality.classified_inputs(root, plan, identities)
        if stage == "contrast":
            manifest = Path(ledgers["screen"]["path"]).with_name("base-identity.json")
            identity = validate_model_dir_identity(
                Path(identities["base"]["model_dir"]), identity_manifest=manifest
            )
            adapter = root / original["adapter_dir"] / "adapter.safetensors"
            if (
                sha256(adapter) != previous["adapter_provenance"]["adapter_sha256"]
                or sha256(root / original["reference"]) != original["reference_sha256"]
            ):
                raise ValueError("adapter or reference changed")
            counts["base_tensors"] = len(identity["tensors"])
            counts["auxiliary"] = len(identity["auxiliary"])
        fresh = sum(
            quality.archive_phase(stage, b, c) is None
            for b in plan["quality_followup"]["betas"]
            for c in cases
        )
        counts[stage] = {"cases": len(cases), "archived": len(archived), "fresh": fresh}
    plan = json.loads(replay.PLAN.read_bytes())
    _, _, _, original, identities = legacy.validate_evidence(plan, root, sha256)
    replay.validate_plan(plan, original, legacy)
    prefixes, _ = replay.load_prefixes(root, plan, identities)
    counts["replay_prefixes"] = len(prefixes)
    return counts


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--workspace", type=Path, required=True)
    cli.add_argument("--check", type=Path, help="compare with the tracked CPU summary")
    cli.add_argument("--verify-plans", action="store_true", help=verify_plans.__doc__)
    args = cli.parse_args()
    summary = audit(args.workspace)
    if args.verify_plans:
        print(json.dumps(verify_plans(args.workspace)))
    if args.check:
        if summary != json.loads(args.check.read_bytes()):
            raise SystemExit("archived analysis differs from tracked summary")
        print("Verified 40 listening WAVs, six histories and all EOS decisions.")
    elif not args.verify_plans:
        print(json.dumps(summary, allow_nan=False))
