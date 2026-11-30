"""Posthoc CPU audit of controlled early-layer artifacts; never loads a model."""

from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path

import numpy as np


def exact_scores(left: Path, right: Path, *, prefix: int | None = None) -> None:
    """Require nonempty equal score/normalized-state arrays, optionally a prefix."""
    with (
        np.load(left / "scores.npz", allow_pickle=False) as a,
        np.load(right / "scores.npz", allow_pickle=False) as b,
    ):
        for key in ("raw_logits", "effective_scores", "normalized_hidden"):
            x, y = a[key], b[key]
            if prefix is not None:
                if prefix < 1 or len(x) < prefix or len(y) < prefix:
                    raise ValueError("nonempty available score prefix required")
                x, y = x[:prefix], y[:prefix]
            if not x.size or x.dtype != y.dtype or not np.array_equal(x, y):
                raise ValueError(f"score evidence differs: {key}")


def audit(campaign: Path) -> dict:
    result_path = campaign / "results.json"
    result = json.loads(result_path.read_text(encoding="utf-8"))
    if result["status"] != "completed_controlled_early_layer_campaign":
        raise ValueError("completed campaign required; partial is not acceptance")
    patches = result["patches"]
    by_key = {}
    for row in patches:
        key = tuple(
            row[k]
            for k in (
                "label",
                "source",
                "recipient",
                "case",
                "layer",
                "component",
                "phase",
                "kind",
            )
        )
        if key in by_key:
            raise ValueError("duplicate intervention")
        by_key[key] = row
        path = Path(row["trace"]["path"])
        with path.open("rb") as stream:
            if (
                hashlib.file_digest(stream, "sha256").hexdigest()
                != row["trace"]["sha256"]
            ):
                raise ValueError("trace digest differs")
    if len(by_key) != 162:
        raise ValueError("expected 162 distinct frozen interventions")
    controls = boundaries = terminal = 0
    for row in patches:
        current = Path(row["trace"]["path"]).parent
        baseline = campaign / (
            f"late-{row['recipient']}"
            if row["label"] == "late"
            else f"screen-{row['recipient']}-{row['case']}"
        )
        if row["control_exact"]:
            exact_scores(current, baseline)
            controls += 1
        if row["phase"] == "terminal":
            exact_scores(current, baseline, prefix=row["calls"][0])
            terminal += 1
        if row["label"] == "early" and row["layer"] == 5:
            other = by_key[
                (
                    "early",
                    row["source"],
                    row["recipient"],
                    row["case"],
                    6,
                    "residual_input",
                    "all",
                    row["kind"],
                )
            ]
            # Random seeds differ by layer intentionally: only self and donor
            # should be equivalent at the adjacent output/input boundary.
            if row["kind"] != "random":
                exact_scores(current, Path(other["trace"]["path"]).parent)
                boundaries += 1
    exact_scores(campaign / "base-before", campaign / "base-after")
    return {
        "status": "pass",
        "distinct_interventions": len(by_key),
        "exact_self_or_negative_controls": controls,
        "unchanged_preterminal_prefixes": terminal,
        "equivalent_layer5_output_layer6_input_pairs": boundaries,
        "restored_base_scores_exact": True,
        "scope": "saved_score_integrity_not_speech_acceptance",
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--campaign", required=True, type=Path)
    parser.add_argument("--output", required=True, type=Path)
    args = parser.parse_args()
    if args.output.exists():
        raise FileExistsError(args.output)
    result = audit(args.campaign)
    args.output.write_text(json.dumps(result, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(result))


if __name__ == "__main__":
    main()
