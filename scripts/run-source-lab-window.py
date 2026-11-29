"""Run a frozen sequential source-lab plan with one shared resource deadline."""

from __future__ import annotations

import argparse
import json
import os
import shutil
import subprocess
import time
from datetime import datetime, timezone
from pathlib import Path

import psutil


def gpu_used(uuid: str) -> int:
    value = subprocess.check_output(
        [
            "nvidia-smi",
            "--id=" + uuid,
            "--query-gpu=memory.used",
            "--format=csv,noheader,nounits",
        ],
        text=True,
        timeout=10,
    )
    return int(value.strip()) * 1024**2


def stop_owned_tree(process: subprocess.Popen) -> None:
    if process.poll() is not None:
        return
    owned = psutil.Process(process.pid)
    children = owned.children(recursive=True)
    for child in reversed(children):
        try:
            child.terminate()
        except psutil.NoSuchProcess:
            pass
    process.terminate()
    _, alive = psutil.wait_procs(children, timeout=5)
    for child in alive:
        child.kill()
    process.wait(timeout=10)


def process_tree_rss(process: subprocess.Popen) -> int:
    """Return RSS for the owned process tree (including CUDA helper workers)."""
    try:
        owned = psutil.Process(process.pid)
        return sum(
            item.memory_info().rss
            for item in [owned, *owned.children(recursive=True)]
            if item.is_running()
        )
    except psutil.Error:
        return 0


def host_memory_snapshot() -> dict[str, int]:
    virtual = psutil.virtual_memory()
    swap = psutil.swap_memory()
    return {
        "rss_available_bytes": int(virtual.available),
        "commit_used_bytes": int(virtual.used),
        "commit_limit_bytes": int(virtual.total),
        "pagefile_used_bytes": int(swap.used),
        "pagefile_total_bytes": int(swap.total),
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--plan", type=Path, required=True)
    parser.add_argument("--seconds", type=int, default=1800)
    args = parser.parse_args()
    if not 1 <= args.seconds <= 1800:
        raise ValueError("window must be in [1,1800] seconds")
    plan = json.loads(args.plan.read_text(encoding="utf-8"))
    root = Path(plan["workspace"]).resolve(strict=True)
    output = Path(plan["output"]).resolve(strict=True)
    if root not in output.parents or ".tmp" not in output.relative_to(root).parts:
        raise ValueError("output must be under workspace .tmp")
    receipt = output / "window.json"
    if receipt.exists():
        raise FileExistsError(receipt)
    uuid = plan["gpu_uuid"]
    limits = plan.get("limits", {})
    max_rss = int(limits.get("max_rss_bytes", 0))
    max_commit = int(limits.get("max_commit_bytes", 0))
    max_pagefile = int(limits.get("max_pagefile_bytes", 0))
    if gpu_used(uuid) > 512 * 1024**2:
        raise RuntimeError("GPU is not idle; no model process launched")
    started = time.monotonic()
    deadline = started + args.seconds
    result = {
        "started_utc": datetime.now(timezone.utc).isoformat(),
        "budget_seconds": args.seconds,
        "jobs": [],
        "scope": "research_only",
    }
    env = dict(os.environ)
    env.update(
        CUDA_VISIBLE_DEVICES=uuid,
        PYTHONNOUSERSITE="1",
        HF_HUB_OFFLINE="1",
        TRANSFORMERS_OFFLINE="1",
        TOKENIZERS_PARALLELISM="false",
    )
    env.pop("PYTHONPATH", None)
    for job in plan["jobs"]:
        name = job["name"]
        if not name or any(
            c not in "abcdefghijklmnopqrstuvwxyz0123456789-_" for c in name
        ):
            raise ValueError("invalid job name")
        process = None
        reason = None
        peak = 0
        peak_rss = 0
        peak_memory: dict[str, int] = {}
        with (
            (output / (name + ".stdout.log")).open("xb") as stdout,
            (output / (name + ".stderr.log")).open("xb") as stderr,
        ):
            try:
                if time.monotonic() >= deadline:
                    reason = "shared_deadline_before_launch"
                else:
                    process = subprocess.Popen(
                        job["command"], cwd=root, env=env, stdout=stdout, stderr=stderr
                    )
                while process is not None and process.poll() is None:
                    used = gpu_used(uuid)
                    peak = max(peak, used)
                    peak_rss = max(peak_rss, process_tree_rss(process))
                    memory = host_memory_snapshot()
                    peak_memory = {
                        key: max(peak_memory.get(key, 0), value)
                        for key, value in memory.items()
                    }
                    payload = sum(
                        p.stat().st_size for p in output.rglob("*") if p.is_file()
                    )
                    if time.monotonic() >= deadline:
                        reason = "shared_deadline"
                    elif shutil.disk_usage(root).free < 2 * 1024**3:
                        reason = "disk_reserve"
                    elif payload > 1024**3:
                        reason = "output_cap"
                    elif used > 18 * 1024**3:
                        reason = "vram_cap"
                    elif max_rss and peak_rss > max_rss:
                        reason = "rss_cap"
                    elif max_commit and memory["commit_used_bytes"] > max_commit:
                        reason = "commit_cap"
                    elif max_pagefile and memory["pagefile_used_bytes"] > max_pagefile:
                        reason = "pagefile_cap"
                    if reason:
                        stop_owned_tree(process)
                        break
                    time.sleep(2)
            finally:
                if process is not None and process.poll() is None:
                    stop_owned_tree(process)
        result["jobs"].append(
            {
                "name": name,
                "returncode": process.returncode if process else None,
                "stopped_by": reason,
                "peak_gpu_bytes": peak,
                "peak_rss_bytes": peak_rss,
                "peak_memory": peak_memory,
            }
        )
        result["elapsed_seconds"] = time.monotonic() - started
        receipt.write_text(json.dumps(result, indent=2) + "\n", encoding="utf-8")
        print(json.dumps(result["jobs"][-1]), flush=True)
        if reason or process is None or process.returncode != 0:
            raise SystemExit(1)


if __name__ == "__main__":
    main()
