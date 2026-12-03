"""Verify codebook-window payloads on CPU and copy only paired free WAVs."""

from __future__ import annotations

import argparse
import json
import runpy
import shutil
from pathlib import Path


def audit(campaign: Path, *, listening: Path | None = None) -> dict:
    scripts = Path(__file__).parent
    trajectory = runpy.run_path(str(scripts / "analyze-qwen-trajectory-divergence.py"))
    verify_row = runpy.run_path(str(scripts / "audit-qwen-targeted-interventions.py"))[
        "verify_raw_row"
    ]
    artifact = trajectory["artifact"]
    result = json.loads((campaign / "results.json").read_text("utf-8"))
    if (
        result["status"] != "completed_hybrid_lora_campaign_not_speech_acceptance"
        or not result["baseline_after_restore_exact"]
        or not result["base_restored"]
    ):
        raise ValueError("incomplete or unrestored window is not a qualified campaign")
    block = (
        result.get("codebooks")
        or result.get("codebook_followup")
        or result.get("codebook_dynamic")
    )
    restored = (
        "restored" if "codebook_dynamic" in result else "hooks_and_flags_restored"
    )
    if not block or block["status"] != "pass" or not block[restored]:
        raise ValueError("missing qualified derivatives or interventions")
    # Bind each trace to the saved result, not just its payloads to the trace.
    # This includes the reused no-op teacher rows from the earlier window.
    bindings = {}

    def check_bindings(node: object) -> None:
        if isinstance(node, dict):
            if {"path", "bytes", "sha256"} <= node.keys():
                source = Path(node["path"])
                if source not in bindings:
                    bindings[source] = artifact(source)
                if any(node[k] != bindings[source][k] for k in ("bytes", "sha256")):
                    raise ValueError(f"source binding changed: {source}")
            else:
                for child in node.values():
                    check_bindings(child)
        elif isinstance(node, list):
            for child in node:
                check_bindings(child)

    check_bindings(result)
    files = []
    row_count = 0
    payload_count = 0
    max_p_drift = 0.0
    free = {}
    for path in sorted(campaign.rglob("trace.json")):
        if path.resolve() not in bindings and path.parent != campaign / "base-after":
            raise ValueError(f"unexpected trajectory outside result inventory: {path}")
        run = trajectory["load_trajectory"](path.parent)
        trace = run["trace"]
        rows = trace["metrics"]
        payloads = {Path(p["path"]).name for p in trace["artifacts"]}
        if not {"audio.wav", "complete-codes.npy", "pcm.npy", "scores.npz"} <= payloads:
            raise ValueError(f"unbound persisted trajectory: {path}")
        eos = trace["stop"]["eos_token_id"]
        for raw, row in zip(run["raw"], rows, strict=True):
            max_p_drift = max(max_p_drift, verify_row(raw, row, eos))
        row_count += len(rows)
        payload_count += len(trace["artifacts"])
        files.append(run["identity"])
        if path.parent.name.startswith("free-"):
            if trace["replay"] is not None:
                raise ValueError("forced history in free generation")
            free[path.parent.name] = (path.parent, trace)
    if not files or not row_count:
        raise ValueError("empty campaign cannot pass integrity checks")
    report = {
        "source": artifact(campaign / "results.json"),
        "auditor": artifact(Path(__file__)),
        "verified_traces": files,
        "result_bindings_checked": len(bindings),
        "payload_bindings_checked": payload_count,
        "raw_score_rows_verified": row_count,
        "max_probability_fp32_fp64_drift": max_p_drift,
        "listening": "not_assessed",
    }
    if listening is None:
        return report
    if block.get("mode") != "materialize":
        raise ValueError("only a completed materialized window supplies candidates")
    reference = Path(result["reference"]["path"])
    if artifact(reference) != result["reference"]:
        raise ValueError("reference changed")
    entries = [("00-reference.wav", reference, None)]
    for i, row in enumerate(block["states"]["selected"]["free"]):
        case = row["case"]
        name = case["name"]
        prior = None
        for j, state in enumerate(("no-op", "selected")):
            folder, trace = free[f"free-{state}-{name}"]
            if (
                trace["case"] != case
                or not trace["inputs"]
                or (j and trace["inputs"][0] != prior)
            ):
                raise ValueError("free pair differs in case, seed or prefill")
            prior = trace["inputs"][0]
            label = "beta035" if not j else state
            entries.append(
                (f"{1 + 2 * i + j:02}-{label}-{name}.wav", folder / "audio.wav", case)
            )
    if len(entries) < 3:
        raise ValueError("no complete listening pair")
    listening.mkdir(exist_ok=False)
    packet = []
    for label, src, case in entries:
        dest = listening / label
        shutil.copyfile(src, dest)
        item = artifact(dest)
        if item["sha256"] != artifact(src)["sha256"]:
            raise ValueError("listening copy changed")
        packet.append({"file": item, "source": str(src), "case": case})
    report["paired_free_packet"] = packet
    return report


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--campaign", required=True, type=Path)
    parser.add_argument("--output", required=True, type=Path)
    parser.add_argument("--listening", type=Path)
    opts = parser.parse_args()
    if opts.output.exists():
        raise FileExistsError(opts.output)
    summary = audit(opts.campaign, listening=opts.listening)
    with opts.output.open("x", encoding="utf-8") as out:
        json.dump(summary, out, ensure_ascii=False, allow_nan=False, indent=2)
        out.write("\n")
    print(
        f"Verified {len(summary['verified_traces'])} trajectories, "
        f"{summary['raw_score_rows_verified']} score rows."
    )
