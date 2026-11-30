"""Audit saved failing-state own-prefix replays without loading Torch or models."""

from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path

import numpy as np


def artifact(path: Path) -> dict:
    with path.open("rb") as stream:
        digest = hashlib.file_digest(stream, "sha256").hexdigest()
    return {"path": str(path.resolve()), "bytes": path.stat().st_size, "sha256": digest}


def audit_pair(free: Path, replay: Path) -> dict:
    free_trace = json.loads((free / "trace.json").read_text(encoding="utf-8"))
    replay_trace = json.loads((replay / "trace.json").read_text(encoding="utf-8"))
    free_codes = np.load(free / "complete-codes.npy", allow_pickle=False)
    replay_codes = np.load(replay / "complete-codes.npy", allow_pickle=False)
    count = len(replay_codes)
    if (
        count < 1
        or replay_codes.shape != (count, 16)
        or free_codes.ndim != 2
        or free_codes.shape[1] != 16
        or free_codes.dtype != replay_codes.dtype
    ):
        raise ValueError("nonempty complete 16-codebook history required")
    if not np.array_equal(free_codes[:count], replay_codes):
        raise ValueError("own replay codec prefix differs")
    if (
        len(replay_trace["inputs"]) != count + 1
        or free_trace["inputs"][: count + 1] != replay_trace["inputs"]
    ):
        raise ValueError("own replay decoder inputs differ")
    with (
        np.load(free / "scores.npz", allow_pickle=False) as original,
        np.load(replay / "scores.npz", allow_pickle=False) as repeated,
    ):
        for key in ("raw_logits", "effective_scores", "normalized_hidden"):
            a, b = original[key][: count + 1], repeated[key]
            if (
                not a.size
                or len(a) != count + 1
                or a.dtype != b.dtype
                or not np.array_equal(a, b)
            ):
                raise ValueError(f"own replay {key} differs or is empty")
    return {
        "frames": count,
        "decisions": count + 1,
        "all_16_codes_exact": True,
        "decoder_inputs_exact": True,
        "raw_and_normal_effective_scores_exact": True,
        "final_normalized_hidden_exact": True,
        "pcm_prefix_comparison": "not_applicable_full_decode_vs_prefix_decode",
        "inputs": [
            artifact(path / name)
            for path in (free, replay)
            for name in ("trace.json", "complete-codes.npy", "scores.npz")
        ],
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--campaign", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    if args.output.exists():
        raise FileExistsError(args.output)
    results = []
    for state in ("ru-stress", "cf"):
        for case in ("ru-no", "ru-ladno"):
            results.append(
                {
                    "state": state,
                    "case": case,
                    **audit_pair(
                        args.campaign / f"free-{state}-{case}",
                        args.campaign / f"matched-{state}-history-{state}-{case}",
                    ),
                }
            )
    result = {
        "status": "pass",
        "scope": "saved_own_prefix_replay_evidence_only",
        "results": results,
    }
    args.output.write_text(json.dumps(result, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({"status": "pass", "pairs": len(results)}))


if __name__ == "__main__":
    main()
