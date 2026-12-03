"""Repackage the frozen W2 anchor/Reverse WAVs; never synthesize or process audio."""

import argparse
import hashlib
import json
import shutil
from pathlib import Path

RUN = Path(".tmp/base-acceptance/astra-codebooks-cmp50hx-20261203/run-002")
RECEIPT = "astra-codebook-materialized-cmp50hx-20261203.json"


def fingerprint(path: Path) -> dict:
    with path.open("rb") as stream:
        return {
            "bytes": path.stat().st_size,
            "sha256": hashlib.file_digest(stream, "sha256").hexdigest(),
        }


def verify(path: Path, bound: dict) -> dict:
    value = fingerprint(path)
    if any(value[key] != bound[key] for key in value):
        raise ValueError(f"W2 artifact changed: {path}")
    return value


def pack(workspace: Path) -> Path:
    run = workspace / RUN
    campaign = run / "campaign" / "results.json"
    receipts = Path(__file__).resolve().parents[1] / "docs" / "reports"
    receipt = json.loads((receipts / RECEIPT).read_text(encoding="utf-8"))
    known = {row["path"]: row for row in receipt["artifacts"]}
    campaign_id = verify(campaign, known[campaign.relative_to(workspace).as_posix()])
    result = json.loads(campaign.read_text(encoding="utf-8"))
    followup = result["codebook_followup"]
    states = followup["states"]
    if (
        result["status"] != "completed_hybrid_lora_campaign_not_speech_acceptance"
        or not result["base_restored"]
        or not result["baseline_after_restore_exact"]
        or followup["mode"] != "materialize"
        or followup["movements"]
        != {
            f"talker.model.layers.{layer}.self_attn.o_proj.weight": amount
            for layer, amount in enumerate((0.05, 0.10, 0.10))
        }
        or not all(states[s]["beta_restored"] for s in ("no-op", "reverse"))
    ):
        raise ValueError("not the completed three-projection W2 experiment")

    reference = run / "listening-beta035-versus-candidate" / "00-reference.wav"
    ref_id = verify(reference, result["reference"])
    planned = [("00-reference.wav", reference, ref_id, None, "reference", None)]
    anchor, reverse = (states[state]["free"] for state in ("no-op", "reverse"))
    if len(anchor) != 7 or len(reverse) != 7:
        raise ValueError("expected seven complete free pairs")
    for pair, (a, b) in enumerate(zip(anchor, reverse, strict=True)):
        case = a["case"]
        if b["case"] != case:
            raise ValueError("incomparable texts or seeds")
        previous = None
        for side, (state, label, row) in enumerate(
            (("no-op", "beta035", a), ("reverse", "reverse", b))
        ):
            name = case["name"]
            trace_path = (
                campaign.parent
                / "codebook_followup"
                / (f"free-{state}-{name}")
                / "trace.json"
            )
            trace_id = verify(trace_path, row["trace"])
            trace = json.loads(trace_path.read_text(encoding="utf-8"))
            if (
                trace["case"] != case
                or trace["replay"] is not None
                or trace["stop"]["stop_reason"] != "EOS"
                or not trace["inputs"]
                or (side and trace["inputs"][0] != previous)
            ):
                raise ValueError(f"unmatched free synthesis: {trace_path}")
            previous = trace["inputs"][0]
            audio = trace_path.with_name("audio.wav")
            (wav_id,) = (
                v for v in trace["artifacts"] if Path(v["path"]).name == audio.name
            )
            audio_id = verify(audio, wav_id)
            planned.append(
                (
                    f"{2 * pair + side + 1:02d}-{label}-{name}.wav",
                    audio,
                    audio_id,
                    case,
                    label,
                    {"path": trace_path.relative_to(workspace).as_posix(), **trace_id},
                )
            )

    output = run / "listening-beta035-versus-reverse"
    if output.resolve().parent != run.resolve():
        raise ValueError("listening output escaped W2")
    output.mkdir(exist_ok=False)
    files = []
    for name, audio, audio_id, case, label, trace in planned:
        copied = output / name
        shutil.copyfile(audio, copied)
        verify(copied, audio_id)
        files.append(
            {
                "path": copied.relative_to(workspace).as_posix(),
                "source": audio.relative_to(workspace).as_posix(),
                **audio_id,
                "case": case,
                "state": label,
                "trace": trace,
            }
        )
    manifest = output / "manifest.json"
    with manifest.open("x", encoding="utf-8", newline="\n") as stream:
        json.dump(
            {
                "scope": "exploratory post-hoc listening, not independent validation",
                "source_campaign": {
                    "path": campaign.relative_to(workspace).as_posix(),
                    **campaign_id,
                },
                "reverse_strengths": {
                    "O0": 0.30,
                    "O1": 0.25,
                    "O2": 0.25,
                    "others": 0.35,
                },
                "audio_processing": "none; byte-for-byte copies",
                "listening_at_packaging": "not_assessed",
                "files": files,
            },
            stream,
            ensure_ascii=False,
            indent=2,
        )
        stream.write("\n")
    return output


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--workspace", type=Path, required=True)
    print(pack(parser.parse_args().workspace.resolve(strict=True)))
