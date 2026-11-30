"""CPU-only, artifact-bound comparison of saved free codec trajectories.

After histories diverge, score differences mix weights and history. Neither a
Predictor-code difference nor an EOS rebound identifies an editable neuron.
"""

from __future__ import annotations

import argparse
import hashlib
import itertools
import json
from pathlib import Path
from typing import Any

import numpy as np

STATES = ("base", "ru-stress", "hybrid-a", "hybrid-b")


def artifact(path: Path) -> dict:
    return {"path": str(path.resolve()), "bytes": path.stat().st_size,
            "sha256": hashlib.sha256(path.read_bytes()).hexdigest()}


def load_trajectory(directory: Path) -> dict:
    trace = json.loads((directory / "trace.json").read_text(encoding="utf-8"))
    for entry in trace["artifacts"]:
        path = directory / Path(entry["path"]).name
        actual = artifact(path)
        if any(actual[k] != entry[k] for k in ("bytes", "sha256")):
            raise ValueError(f"saved trajectory artifact changed: {path}")
    codes = np.load(directory / "complete-codes.npy", allow_pickle=False)
    with np.load(directory / "scores.npz", allow_pickle=False) as scores:
        raw = scores["raw_logits"].copy()
    selected = trace["stop"]["selected_token_ids"]
    if (
        codes.ndim != 2 or codes.shape[1] != 16 or not codes.size
        or raw.ndim != 2 or raw.shape[0] != len(selected)
        or not np.isfinite(raw).all()
        or selected[:len(codes)] != codes[:, 0].tolist()
        or len(trace["inputs"]) != len(selected)
    ):
        raise ValueError("missing/inconsistent full codes, scores or alignment")
    return {"trace": trace, "codes": codes, "raw": raw,
            "identity": artifact(directory / "trace.json")}


def first_difference(left: Any, right: Any) -> dict | None:
    for index, (a, b) in enumerate(zip(left, right, strict=False)):
        if a != b:
            return {"index": index, "left": int(a), "right": int(b)}
    if len(left) != len(right):
        return {"index": min(len(left), len(right)), "length_only": True,
                "left_length": len(left), "right_length": len(right)}
    return None


def softmax(values: Any) -> Any:
    values = np.asarray(values, dtype=np.float64)
    shifted = np.exp(values - values.max())
    return shifted / shifted.sum()


def compare(left: dict, right: dict) -> dict:
    a, b = left["trace"], right["trace"]
    vocab = a["metrics"][0]["continuation_token_count"]
    if vocab != b["metrics"][0]["continuation_token_count"]:
        raise ValueError("continuation vocabularies differ")
    predictor = None
    frames = min(len(left["codes"]), len(right["codes"]))
    for frame in range(frames):
        different = np.flatnonzero(
            left["codes"][frame, 1:] != right["codes"][frame, 1:]
        )
        if len(different):
            book = int(different[0]) + 1
            predictor = {"frame": frame, "codebook": book,
                         "left": int(left["codes"][frame, book]),
                         "right": int(right["codes"][frame, book])}
            break
    rows = []
    for step, (x, y) in enumerate(zip(left["raw"], right["raw"], strict=False)):
        p, q = softmax(x[:vocab]), softmax(y[:vocab])
        midpoint = (p + q) / 2
        # Stable at underflow: zero mass contributes zero to relative entropy.
        def kl(values: Any, midpoint: Any = midpoint) -> float:
            nonzero = values > 0
            return float(np.sum(values[nonzero] * np.log(
                values[nonzero] / midpoint[nonzero]
            )))
        rows.append({
            "decision": step,
            "conditioning_equal": a["inputs"][step] == b["inputs"][step],
            "continuation_total_variation": float(np.abs(p - q).sum() / 2),
            "continuation_js_nats": (kl(p) + kl(q)) / 2,
            "best_continuation_left": int(p.argmax()),
            "best_continuation_right": int(q.argmax()),
            "left_eos": a["metrics"][step], "right_eos": b["metrics"][step],
        })
    return {
        "first_talker_difference": first_difference(
            a["stop"]["selected_token_ids"], b["stop"]["selected_token_ids"]
        ),
        "first_predictor_difference": predictor,
        "common_decisions": rows,
        "left_own_history_final": a["metrics"][-1],
        "right_own_history_final": b["metrics"][-1],
        "left_frames": len(left["codes"]), "right_frames": len(right["codes"]),
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--campaign", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    pairs = []
    identities = []
    for case in ("ru-no", "ru-ladno"):
        runs = {state: load_trajectory(args.campaign / f"free-{state}-{case}")
                for state in STATES}
        identities.extend(run["identity"] for run in runs.values())
        for left, right in itertools.combinations(STATES, 2):
            pairs.append({"case": case, "left": left, "right": right,
                          **compare(runs[left], runs[right])})
    result = {
        "scope": "CPU_saved_free_trajectory_divergence_not_causal_localization",
        "source_traces": identities, "pairs": pairs,
        "caveat": "Only equal conditioning supports weight-only score comparison. "
                  "After divergence weight/history contributions are confounded. "
                  "Predictor weights are unchanged; differing Talker conditions "
                  "can change every Predictor codebook.",
        "listening": "use_existing_human_receipt_not_inferred_here",
    }
    args.output.parent.mkdir(parents=True, exist_ok=True)
    if args.output.exists():
        raise FileExistsError(args.output)
    args.output.write_text(json.dumps(result, indent=2, allow_nan=False) + "\n",
                           encoding="utf-8")
    print(json.dumps({"pairs": len(pairs), "output": artifact(args.output)}))


if __name__ == "__main__":
    main()
