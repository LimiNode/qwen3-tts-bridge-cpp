"""Run at most 32 train-only corrective LoRA steps on CPU; never export a model."""

from __future__ import annotations

import argparse
import json
import os
import shutil
import sys
import time
from pathlib import Path

from qwen_corrective_lora import (
    MAX_STEPS,
    CorrectiveLoRA,
    cpu_anchor,
    load_compiled,
    overfit,
)


def main() -> None:
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--workspace", type=Path, required=True)
    cli.add_argument("--manifest", type=Path, required=True)
    cli.add_argument("--output", type=Path, required=True)
    cli.add_argument("--rank", choices=(4, 8), default=4, type=int)
    cli.add_argument("--layers", nargs="+", type=int, default=[0, 1, 2])
    cli.add_argument("--steps", default=4, type=int)
    cli.add_argument("--seconds", default=1200, type=int)
    cli.add_argument("--learning-rate", default=0.005, type=float)
    cli.add_argument("--seed", default=20261203, type=int)
    args = cli.parse_args()
    if (
        not sys.flags.ignore_environment
        or not sys.flags.no_user_site
        or sys.prefix == sys.base_prefix
        or os.environ.get("CUDA_VISIBLE_DEVICES") != "-1"
    ):
        cli.error("use the locked lab venv with -E -s and CUDA_VISIBLE_DEVICES=-1")
    if (
        not 1 <= args.seconds <= 1800
        or not 1 <= args.steps <= MAX_STEPS
        or not 0 < args.learning_rate <= 0.01
        or not 1 <= len(set(args.layers)) == len(args.layers) <= 8
        or any(not 0 <= i < 28 for i in args.layers)
    ):
        cli.error("bounded corrective smoke settings required")
    root = args.workspace.resolve(strict=True)
    manifest = args.manifest.resolve(strict=True)
    output = args.output.resolve()
    if not output.is_relative_to(root / ".tmp/base-acceptance") or (
        output == root / ".tmp/base-acceptance" or output.exists()
    ):
        cli.error(
            "output must be a new directory within workspace .tmp/base-acceptance"
        )
    if not manifest.is_relative_to(root) or not manifest.is_file():
        cli.error("compiled manifest must be a file within workspace")
    if manifest.stat().st_size > 4 * 1024**2:
        cli.error("compiled manifest exceeds 4 MiB")
    if shutil.disk_usage(root).free < 2 * 1024**3:
        cli.error("preserve at least 2 GiB free disk")

    import psutil  # type: ignore[import-not-found]
    import torch  # type: ignore[import-not-found]
    from lora_beta_pilot import sha256_file
    from source_lab_identity import resident_tensor_identity

    torch.set_num_threads(4)
    started = time.monotonic()
    manifest_sha = sha256_file(manifest)
    examples = load_compiled(root, manifest)
    if len(examples) > args.steps:
        cli.error("each train example must receive at least one smoke step")
    if sha256_file(manifest) != manifest_sha:
        raise ValueError("compiled manifest changed while loading")
    targets = [f"talker.model.layers.{i}.self_attn.o_proj.weight" for i in args.layers]
    output.mkdir(parents=True, exist_ok=False)
    adapter = output / "correction.safetensors"
    with cpu_anchor(root) as (tts, anchor):
        if time.monotonic() >= started + args.seconds:
            raise TimeoutError("corrective CPU deadline elapsed during anchor load")
        correction = CorrectiveLoRA(
            tts.model, targets, rank=args.rank, seed=args.seed, anchor=anchor
        )
        result = overfit(
            tts.model,
            correction,
            examples,
            steps=args.steps,
            learning_rate=args.learning_rate,
            deadline=started + args.seconds,
        )
        correction.save(adapter)
        reload = CorrectiveLoRA(
            tts.model, targets, rank=args.rank, seed=args.seed + 1, anchor=anchor
        )
        reload.load(adapter)
        if not all(
            torch.equal(a, b)
            for a, b in zip(correction.parameters(), reload.parameters(), strict=True)
        ):
            raise ValueError("adapter round-trip differs")
        merged = correction.merge_values()
        round_trip = reload.merge_values()
        if not all(torch.equal(merged[k], round_trip[k]) for k in merged):
            raise ValueError("materialized round-trip differs")
        state = tts.model.state_dict()
        result["materialized"] = {
            k: {
                "changed_from_anchor": not torch.equal(value, state[k]),
                "effective_tensor": resident_tensor_identity(value),
            }
            for k, value in merged.items()
        }
        result["trainable_parameters"] = sum(p.numel() for p in correction.parameters())
    if time.monotonic() >= started + args.seconds:
        raise TimeoutError("corrective CPU deadline elapsed before receipt write")
    rss = psutil.Process().memory_info()
    result.update(
        scope="cpu_train_only_smoke_not_qualification",
        device="cpu",
        anchor=anchor,
        base_restored=True,
        rank=args.rank,
        steps=args.steps,
        learning_rate=args.learning_rate,
        torch_version=str(torch.__version__),
        python=sys.version.split()[0],
        seed=args.seed,
        targets=targets,
        compiled_manifest_sha256=manifest_sha,
        adapter_sha256=sha256_file(adapter),
        elapsed_seconds=time.monotonic() - started,
        rss_after_run_bytes=rss.rss,
        peak_rss_bytes=getattr(rss, "peak_wset", None),
        model_writes=False,
    )
    with (output / "smoke.json").open("x", encoding="utf-8") as stream:
        json.dump(result, stream, ensure_ascii=False, allow_nan=False, indent=2)
        stream.write("\n")


if __name__ == "__main__":
    main()
