"""Verify the recovered locked research venv without changing installed packages."""

from __future__ import annotations

import argparse
import hashlib
import importlib.metadata
import importlib.util
import json
import platform
import re
import site
import sys
from pathlib import Path


def sha256(path: Path) -> str:
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def locked_versions(path: Path) -> dict[str, str]:
    """Read exact distribution pins; fail on unrecognised requirement lines."""
    result = {}
    for line in path.read_text(encoding="utf-8").splitlines():
        if not line.strip() or line.startswith(("#", "--")):
            continue
        match = re.fullmatch(r"([\w.-]+)==([^ ]+) --hash=sha256:[a-f0-9]{64}", line)
        if not match:
            raise ValueError(f"not an exact hashed requirement: {line}")
        result[match[1]] = match[2]
    if not result:
        raise ValueError("empty research lock")
    return result


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--lock", type=Path, required=True)
    parser.add_argument("--historical-environment", type=Path, required=True)
    parser.add_argument("--historical-receipt", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--cuda", action="store_true")
    parser.add_argument("--expected-device-name", default="NVIDIA CMP 50HX")
    args = parser.parse_args()
    if args.output.exists():
        raise FileExistsError(args.output)
    if sys.prefix == sys.base_prefix or site.ENABLE_USER_SITE or not sys.flags.isolated:
        raise RuntimeError("use the dedicated research venv with -I")
    historical = json.loads(args.historical_environment.read_text(encoding="utf-8"))
    expected = json.loads(args.historical_receipt.read_text(encoding="utf-8"))
    versions = locked_versions(args.lock)
    for name, version in versions.items():
        actual = importlib.metadata.version(name)
        if actual != version:
            raise ValueError(f"locked version mismatch: {name}: {actual} != {version}")
    origins = {}
    for name in historical["module_origins"]:
        spec = importlib.util.find_spec(name)
        if spec is None or spec.origin is None:
            raise ValueError(f"missing module: {name}")
        origin = Path(spec.origin).resolve()
        if Path(sys.prefix).resolve() not in origin.parents:
            raise ValueError(f"module escaped research venv: {name}: {origin}")
        origins[name] = str(origin)
    qwen_root = Path(origins["qwen_tts"]).parent
    files = {
        path.relative_to(qwen_root).as_posix(): sha256(path)
        for path in sorted(qwen_root.rglob("*"))
        if path.is_file() and path.suffix in (".py", ".npz")
    }
    if files != historical["qwen_source"]["files"]:
        raise ValueError("Qwen source differs from historical research environment")
    from transformers.generation import utils

    sampler_hash = sha256(Path(utils.__file__))
    if sampler_hash != expected["environment"]["transformers_sampler_source_sha256"]:
        raise ValueError("Transformers sampler source changed")
    if sha256(Path(sys.executable)) != historical["python_executable_sha256"]:
        raise ValueError("research Python executable changed")
    import torch

    result = {
        "scope": "research_only_runtime_verification",
        "executable": sys.executable,
        "sys_prefix": sys.prefix,
        "python": platform.python_version(),
        "isolated": bool(sys.flags.isolated),
        "module_origins": origins,
        "locked_packages_verified": versions,
        "lock_sha256": sha256(args.lock),
        "qwen_source_tree_sha256": historical["qwen_source"]["tree_sha256"],
        "transformers_sampler_sha256": sampler_hash,
        "cuda_runtime": torch.version.cuda,
        "cuda_probe": "not_requested",
        "note": (
            "Installed versions and selected sources verified; wheel archive hashes "
            "are install provenance, not a full installed-file audit."
        ),
    }
    if args.cuda:
        if not torch.cuda.is_available() or torch.cuda.device_count() != 1:
            raise RuntimeError(
                "expose only the approved CMP 50HX via CUDA_VISIBLE_DEVICES"
            )
        name = torch.cuda.get_device_name(0)
        if name != args.expected_device_name:
            raise ValueError(f"unexpected CUDA device: {name}")
        with torch.inference_mode():
            matrix = torch.arange(
                16, device="cuda:0", dtype=torch.float32
            ).reshape(4, 4)
            actual = (matrix @ matrix.T).cpu()
            reference = torch.arange(16, dtype=torch.float32).reshape(4, 4)
            if not torch.equal(actual, reference @ reference.T):
                raise RuntimeError("CUDA FP32 tensor operation differs")
            bf16 = torch.ones((4, 4), device="cuda:0", dtype=torch.bfloat16)
            if not torch.equal(
                (bf16 @ bf16).cpu(),
                torch.full((4, 4), 4, dtype=torch.bfloat16),
            ):
                raise RuntimeError("CUDA BF16 tensor operation differs")
            torch.cuda.synchronize()
        result.update(
            cuda_probe="pass",
            device=name,
            compute_capability=list(torch.cuda.get_device_capability(0)),
            bf16_native=torch.cuda.is_bf16_supported(including_emulation=False),
            bf16_including_emulation=torch.cuda.is_bf16_supported(),
        )
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(result, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(result, indent=2))


if __name__ == "__main__":
    main()
