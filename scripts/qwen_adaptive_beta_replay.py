"""Optional 4x16 prefix crossovers; never a free-generation or listening test."""

from __future__ import annotations

import json
import time
from pathlib import Path
from typing import Any

import qwen_adaptive_beta as adaptive
import qwen_adaptive_beta_quality as quality

EXPECTED_COUNTS = adaptive.EXPECTED_COUNTS
configurations = adaptive.configurations
trajectory_schedule = adaptive.trajectory_schedule
validate_transcript = adaptive.validate_transcript
PLAN = Path(__file__).resolve().parents[1] / (
    "docs/cmp50hx-research/astra-adaptive-beta-replay-plan-20261226.json"
)


def validate_plan(plan: dict, original: dict, legacy: Any) -> list:
    digest = "fb85e388de9cac1b701abb01d76a79ce76ad4b50a2e27644bd342c2660869fe2"
    if quality._sha256(PLAN) != digest or plan != json.loads(PLAN.read_bytes()):
        raise ValueError("changed replay plan")
    return adaptive.validate_plan(plan, original, legacy)


def load_prefixes(root: Path, plan: dict, identities: dict) -> tuple[dict, dict]:
    """CPU validation only. Retain four frames and all five score vectors."""
    import numpy as np

    _, baseline = quality._archive(root, plan, identities, "baseline_results")
    _, paired = quality._archive(root, plan, identities, "shortlist_results")
    screen = baseline["adaptive_beta"]
    shortlist = paired["adaptive_beta_quality"]
    weights = screen["weights"]
    for beta in quality.PAIRED_BETAS:
        if shortlist["weights"][beta] != {
            **weights[beta],
            "matches_archived_state": True,
        }:
            raise ValueError("archive weight mismatch")
    spec = plan["matched"]
    n = spec["prefix_frames"]
    prefixes = {}
    first = None
    for comparison in spec["comparisons"]:
        seed = comparison["seed"]
        case = {k: spec[k] for k in ("name", "text", "language", "max_new_tokens")}
        case["seed"] = seed
        phase = "screen" if seed == 64 else "quality"
        source = screen if phase == "screen" else shortlist
        for beta in comparison["betas"]:
            (row,) = (
                r
                for r in source["rows"]
                if r["beta"] == beta and r["case"] == case and r["phase"] == phase
            )
            tree = root / ".tmp/base-acceptance"
            prefill = quality._control_prefill(tree, row, case)
            if first is None:
                first = prefill
            if first != prefill or row["source"] != "generated":
                raise ValueError("replay conditioning differs")
            path = Path(row["trace"]["path"])
            trace = json.loads(path.read_bytes())
            files = {
                Path(a["path"]).name: quality._bound(path.parent, a)
                for a in trace["artifacts"]
            }
            codes = np.load(files["complete-codes.npy"], allow_pickle=False)
            stop = trace["stop"]
            if (
                len(codes) < n
                or codes.shape != (stop["complete_audio_frames"], 16)
                or codes.dtype.kind not in "iu"
                or codes.min() < 0
                or codes.max() >= 2048
                or codes[:, 0].tolist() != stop["codec_frame_token_ids"]
                or stop["selected_token_ids"] != [*codes[:, 0].tolist(), 2150]
                or stop["stop_reason"] != "EOS"
                or len(trace["inputs"]) != len(codes) + 1
            ):
                raise ValueError("not a complete free 16-book EOS history")
            with np.load(files["scores.npz"], allow_pickle=False) as scores:
                raw, post = scores["raw_logits"], scores["effective_scores"]
            if raw.shape != (len(codes) + 1, 3072) or post.shape != raw.shape:
                raise ValueError("missing source scores")
            prefixes[seed, beta] = {
                "case": case,
                "trace": row["trace"],
                "codes": codes[:n],
                "inputs": trace["inputs"][: n + 1],
                "raw": raw[: n + 1],
                "post": post[: n + 1],
            }
    return prefixes, weights


def check_replay(run: dict, prefix: dict, recipient: dict, *, own: bool) -> None:
    """The fifth scores precede the artificial terminal selection."""
    import numpy as np

    replay = run["receipt"]["replay"]
    if (
        replay["all_codebooks_exact"] is not True
        or replay["terminal_selection"] != "forced_eos_prefix_boundary_not_natural_eos"
        or replay["talker_decisions"] != 5
        or replay["predictor_calls"] != 4
        or run["inputs"] != prefix["inputs"]
        or len(run["inputs"]) != 5
        or run["inputs"][0]["cache_length_before"] != 0
        or not np.array_equal(run["codes"], prefix["codes"])
    ):
        raise ValueError("unmatched 4x16 replay")
    for field, saved in (("logits", "raw"), ("effective", "post")):
        values = np.stack([r.numpy() for r in run[field]])
        if (
            values.shape != (5, 3072)
            or np.isnan(values).any()
            or np.isposinf(values).any()
            or not np.isfinite(values).any(axis=1).all()
            or (field == "logits" and not np.isfinite(values).all())
            or (own and not np.array_equal(values, prefix[saved]))
            or not np.array_equal(values[0], recipient[saved][0])
        ):
            raise ValueError(f"unqualified {field} replay")


def run_campaign(
    *,
    root: Path,
    tts: Any,
    pilot: Any,
    runner: Any,
    legacy: Any,
    prompt: Any,
    generation: dict,
    identities: dict,
    plan: dict,
    output: Path,
    deadline: float,
    **_: Any,
) -> dict:
    from research_qwen_replay import MatchedHistory

    prefixes, weights = load_prefixes(root, plan, identities)
    output.mkdir()
    result = {"status": "incomplete", "rows": [], "listening": "not_applicable"}
    journal = output / "progress.json"
    betas = sorted({beta for _, beta in prefixes})
    for beta in betas:
        if time.monotonic() >= deadline:
            return result
        with pilot.selective(default=float(beta)):
            config = {
                "default": float(beta),
                "layer_strengths": {},
                "active_target_count": 196,
            }
            digests = {}
            counts = legacy.verify_weight_state(
                pilot, config, identities, target_digests=digests
            )
            if weights[beta] != {"target_sha256": digests, "counts": counts}:
                raise ValueError("replay weight identity differs")
            for pair in plan["matched"]["comparisons"]:
                if beta not in pair["betas"]:
                    continue
                seed = pair["seed"]
                for donor in sorted(pair["betas"], key=lambda b: b != beta):
                    if time.monotonic() >= deadline:
                        return result
                    prefix = prefixes[seed, donor]
                    directory = output / f"seed-{seed}-beta-{beta}-history-{donor}"
                    run = runner.trajectory(
                        tts,
                        prompt,
                        prefix["case"],
                        generation,
                        directory,
                        history=MatchedHistory(prefix["codes"]),
                    )
                    check_replay(run, prefix, prefixes[seed, beta], own=beta == donor)
                    result["rows"].append(
                        {
                            "seed": seed,
                            "beta": beta,
                            "history_beta": donor,
                            "own": beta == donor,
                            "source_trace": prefix["trace"],
                            "trace": runner.artifact(directory / "trace.json"),
                            "decision_4_before_forcing": run["receipt"]["metrics"][4],
                        }
                    )
                    adaptive._publish(journal, result)
    if len(result["rows"]) == 12:
        result["status"] = "matched_complete"
    adaptive._publish(journal, result)
    return result
