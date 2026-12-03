"""Compare the SAME scalar coefficients as W2, dynamically versus rounded BF16.

Only six complete, hash-bound fixed histories. No candidate selection from
validation audio, no free sampling, no speech verdict and no checkpoint export.
"""

from __future__ import annotations

import json
import math
import time
from pathlib import Path
from typing import Any

CAMPAIGN = "all-codebooks-dynamic-v1"
FLOOR = 0.001  # nats; excludes tiny sign flips, not a significance threshold
EXPECTED_COUNTS = {"free": 0, "development": 0}


def configurations(keys: Any, groups: dict) -> dict:
    from qwen_codebook_campaign import configurations as first

    return first(keys, groups)


def trajectory_schedule(cases: list, development: list) -> list:
    return []


def validate_plan(plan: dict, original: dict, legacy: Any) -> list:
    from qwen_codebook_candidate import validate_plan as check_followup

    if plan["campaign"] != CAMPAIGN or set(plan["dynamic_comparison"]) != {"window2"}:
        raise ValueError("unapproved dynamic comparison plan")
    return check_followup(plan, original, legacy)


def disagreement(predicted: dict, measured: dict) -> list[str]:
    from qwen_codebook_candidate import MARKS

    if not predicted or predicted.keys() != measured.keys():
        raise ValueError("unmatched Jacobian and materialized axes")
    if not all(map(math.isfinite, (*predicted.values(), *measured.values()))):
        raise ValueError("nonfinite comparison axes")
    return sorted(
        k
        for k in ("stress/" + name for name in MARKS)
        if predicted[k] * measured[k] < 0
        and min(abs(predicted[k]), abs(measured[k])) >= FLOOR
    )


def _sources(root: Path, entry: dict) -> tuple:
    from lora_beta_pilot import sha256_file
    from qwen_codebook_candidate import _bound, _resolve, settings

    _, outer = _bound(root, entry)
    source = Path(outer["plan"]["path"])
    if sha256_file(source) != outer["plan"]["sha256"]:
        raise ValueError("materialized plan identity differs")
    plan = json.loads(source.read_text("utf-8"))
    spec, w2 = plan["codebook_followup"], outer["codebook_followup"]
    if (
        plan["campaign"] != "all-codebooks-followup-v1"
        or spec["settings"] != settings()
        or spec["mode"] != "materialize"
        or spec["window2"] is not None
        or w2["status"] != "pass"
        or w2["mode"] != spec["mode"]
        or w2["window1"] != spec["window1"]
        or not w2["hooks_and_flags_restored"]
        or set(w2["states"]) != set(settings()["materialized_states"])
        or not all(v["beta_restored"] for v in w2["states"].values())
    ):
        raise ValueError("completed restored scalar W2 required")
    _, direction, pick, _, _, w1 = _resolve(root, plan)
    if direction is not None or not pick or pick["movements"] != w2["movements"]:
        raise ValueError("W2 movements are not the qualified scalar correction")
    states = w2["states"]
    a, b = (states[k]["axes"]["sampled"] for k in ("selected", "reverse"))
    central = {k: (x - b[k]) / 2 for k, x in a.items()}
    if central != w2["actual_central_half_difference_along_selected_vector"]:
        raise ValueError("materialized signed difference does not reconstruct")
    if not disagreement(pick["predicted_gains"], central):
        raise ValueError("no qualifying sign disagreement; do not start W3")
    return plan, pick, w1, w2


def build_plan(root: Path, campaign: Path) -> dict:
    from lora_beta_pilot import sha256_file

    campaign = campaign.resolve(strict=True)
    entry = {
        "path": campaign.relative_to(root).as_posix(),
        "sha256": sha256_file(campaign),
    }
    previous, *_ = _sources(root, entry)
    return {
        **previous,
        "campaign": CAMPAIGN,
        "dynamic_comparison": {"window2": entry},
        "question": "Does the same signed finite edit disagree between FP32 "
        "module gates and one-round BF16 weights on identical histories?",
    }


def _trace(root: Path, binding: dict, case: dict, history: dict) -> tuple:
    from lora_beta_pilot import sha256_file

    path = Path(binding["path"]).resolve(strict=True)
    if (
        root / ".tmp/base-acceptance" not in path.parents
        or path.name != "trace.json"
        or path.stat().st_size != binding["bytes"]
        or sha256_file(path) != binding["sha256"]
    ):
        raise ValueError("archived trace not bound to exact previous bytes")
    trace = json.loads(path.read_text("utf-8"))
    replay, inputs = trace["replay"], trace["inputs"]
    if (
        trace["case"] != case
        or replay["history"] != history
        or not replay["all_codebooks_exact"]
        or len(inputs) != history["frames"] + 1
        or inputs[0]["cache_length_before"] != 0
        or any(
            not row["inputs_embeds"]["sha256"] or not row["cache_position"]["sha256"]
            for row in inputs
        )
    ):
        raise ValueError("changed history, conditioning or cache in archived replay")
    needed = {"scores.npz", "pcm.npy", "complete-codes.npy"}
    for record in trace["artifacts"]:
        item = Path(record["path"]).resolve(strict=True)
        if item.name in needed:
            if (
                item.parent != path.parent
                or item.stat().st_size != record["bytes"]
                or sha256_file(item) != record["sha256"]
            ):
                raise ValueError("archived replay payload changed")
            needed.remove(item.name)
    if needed:
        raise ValueError("missing archived replay payload")
    return path.parent, inputs


def run_campaign(**ctx: Any) -> dict:
    import torch  # type: ignore[import-not-found]
    from qwen_codebook_campaign import _hidden, _score, _teachers
    from qwen_codebook_candidate import ANCHOR, MARKS, _means, _realized_axes
    from qwen_gradient_qualification import hook_inventory
    from research_qwen_gradients import LoRAGates

    root, plan = ctx["root"], ctx["plan"]
    binding = plan["dynamic_comparison"]["window2"]
    original, pick, w1, w2 = _sources(root, binding)
    if {
        k: v
        for k, v in plan.items()
        if k not in {"campaign", "question", "dynamic_comparison"}
    } != {k: v for k, v in original.items() if k not in {"campaign", "question"}}:
        raise ValueError("changed sampler, teacher, resource guard or scalar protocol")
    movements = pick["movements"]
    model, pilot = ctx["tts"].model, ctx["pilot"]
    hooks = hook_inventory(model)
    flags = [p.requires_grad for p in model.parameters()]
    teachers = _teachers(root, plan)
    cells = [(c["name"], c, ctx["histories"]["base", c["name"]]) for c in ctx["cases"]]
    cells += [
        (n + "-text-" + m, teachers[m][0], teachers[n][2]) for n in MARKS for m in MARKS
    ]
    ctx["output"].mkdir(parents=True, exist_ok=False)
    out: dict[str, Any] = {
        "status": "running",
        "window2": binding,
        "movements": movements,
        "states": {},
        "listening": "not_assessed",
        "qualified_disagreements": disagreement(
            pick["predicted_gains"],
            w2["actual_central_half_difference_along_selected_vector"],
        ),
    }

    def save() -> None:
        ctx["runner"].write_json(ctx["output"] / "dynamic.json", out)

    try:
        with pilot.selective(default=ANCHOR):
            out["beta_identity"] = ctx["legacy"].verify_weight_state(
                pilot, ctx["configs"]["beta035"], ctx["identities"]
            )
            with (
                LoRAGates(
                    model,
                    {k: pilot._factors[k] for k in movements},
                    scale=pilot.provenance["scale"],
                ) as gates,
                torch.no_grad(),
            ):
                for state, sign in (("no-op", 0), ("selected", 1), ("reverse", -1)):
                    gates.gates.copy_(
                        gates.gates.new_tensor(
                            [sign * movements[k] for k in gates.names]
                        )
                    )
                    rows: dict[str, Any] = {}
                    out["states"][state] = {"cells": rows}
                    for label, case, hist in cells:
                        if time.monotonic() >= ctx["deadline"]:
                            raise TimeoutError("dynamic comparison soft deadline")
                        saved = w2["states"][state]["validation"][label]
                        prior = w1["scores"]["beta035/" + label]
                        if (
                            prior["history"] != hist.summary()
                            or saved["forced_history"] != hist.summary()
                        ):
                            raise ValueError("16-codebook history mismatch")
                        base, expected = _trace(
                            root, prior["trace"], case, hist.summary()
                        )
                        _, compared = _trace(root, saved["trace"], case, hist.summary())
                        if expected != compared:
                            raise ValueError("W1/W2 inputs or cache trajectory differ")
                        path = ctx["output"] / f"fixed-{state}-{label}"
                        run = ctx["runner"].trajectory(
                            ctx["tts"],
                            ctx["prompt"],
                            case,
                            ctx["generation"],
                            path,
                            observed=True,
                            history=hist,
                        )
                        if run["inputs"] != expected:
                            raise ValueError(
                                "dynamic input conditioning or cache differs from W2"
                            )
                        if not sign:
                            ctx["early"].require_saved_equal(path, base)
                        scores, _ = _score(
                            model.talker,
                            hist.values.long(),
                            run,
                            _hidden(path, model.talker, hist.frames),
                            plan["codebooks"],
                            None,
                            set(),
                            None,
                            None,
                            ctx["deadline"],
                            check_fd=False,
                        )
                        frames = scores["frames"]
                        row = rows[label] = {
                            "history": hist.summary(),
                            "trace": ctx["runner"].artifact(path / "trace.json"),
                            "sampled_decisions": saved["sampled_decisions"],
                            "sampled": _means(frames, saved["sampled_decisions"]),
                            "full": _means(frames, list(range(hist.frames))),
                        }
                        if not sign and any(
                            row[k] != saved[k] for k in ("sampled", "full")
                        ):
                            raise ValueError(
                                "dynamic no-op does not reproduce anchor metrics"
                            )
                        save()
                    out["states"][state]["axes"] = {
                        s: _realized_axes(rows, s) for s in ("sampled", "full")
                    }
                    out["states"][state]["dynamic_minus_materialized"] = {
                        s: {
                            k: x - w2["states"][state]["axes"][s][k]
                            for k, x in axes.items()
                        }
                        for s, axes in out["states"][state]["axes"].items()
                    }
        signed = [out["states"][k]["axes"]["sampled"] for k in ("selected", "reverse")]
        out["central_comparison"] = {
            k: {
                "dynamic": (signed[0][k] - signed[1][k]) / 2,
                "materialized": w2[
                    "actual_central_half_difference_along_selected_vector"
                ][k],
                "linear": x,
            }
            for k, x in pick["predicted_gains"].items()
        }
        out["status"] = "pass"
    except TimeoutError as exc:
        out.update(status="partial_soft_deadline", error=str(exc))
    except Exception as exc:
        out.update(status="failed", error=str(exc))
        raise
    finally:
        try:
            pilot.restore_and_verify()
            out["base_identity"] = ctx["legacy"].verify_weight_state(
                pilot, ctx["configs"]["base"], ctx["identities"]
            )
            if (
                hook_inventory(model) != hooks
                or [p.requires_grad for p in model.parameters()] != flags
            ):
                raise ValueError("dynamic gate hooks/flags not restored")
            out["restored"] = True
        except Exception:
            out["status"] = "failed_restore_or_postflight"
            raise
        finally:
            save()
    return out


if __name__ == "__main__":
    import argparse

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--workspace", type=Path, required=True)
    parser.add_argument("--window2", type=Path, required=True)
    args = parser.parse_args()
    print(
        json.dumps(
            build_plan(args.workspace.resolve(strict=True), args.window2), indent=2
        )
    )
