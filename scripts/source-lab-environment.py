"""Freeze and audit a dedicated Windows source-lab environment (no model load)."""

from __future__ import annotations

import argparse
import hashlib
import importlib.metadata
import importlib.util
import json
import platform
import site
import sys
from pathlib import Path


def sha256(path: Path) -> str:
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def source_identity(root: Path) -> dict:
    files = {
        path.relative_to(root).as_posix(): sha256(path)
        for path in sorted(root.rglob("*"))
        if path.is_file() and path.suffix in (".py", ".npz")
    }
    digest = hashlib.sha256(json.dumps(files, sort_keys=True).encode()).hexdigest()
    return {"tree_sha256": digest, "files": files}


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--install-report", type=Path, required=True)
    parser.add_argument("--manifest", type=Path, required=True)
    parser.add_argument("--lock", type=Path, required=True)
    parser.add_argument("--historical-source", type=Path)
    args = parser.parse_args()
    if sys.prefix == sys.base_prefix or site.ENABLE_USER_SITE or not sys.flags.isolated:
        raise RuntimeError(
            "run with dedicated venv Python -I; user site must be disabled"
        )
    origins = {}
    for name in ("qwen_tts", "torch", "transformers", "safetensors", "accelerate"):
        spec = importlib.util.find_spec(name)
        if spec is None or spec.origin is None:
            raise RuntimeError(f"module unavailable: {name}")
        path = Path(spec.origin).resolve()
        if Path(sys.prefix).resolve() not in path.parents:
            raise RuntimeError(f"module escaped the dedicated environment: {name}")
        origins[name] = str(path)
    report = json.loads(args.install_report.read_text(encoding="utf-8"))
    lines = [
        "# Windows x64 / CPython 3.11.9; source lab only, not worker requirements.",
        "--extra-index-url https://download.pytorch.org/whl/cu128",
        "--require-hashes",
    ]
    for item in sorted(
        report["install"], key=lambda value: value["metadata"]["name"].lower()
    ):
        metadata = item["metadata"]
        digest = item["download_info"]["archive_info"]["hashes"]["sha256"]
        lines.append(
            f"{metadata['name']}=={metadata['version']} --hash=sha256:{digest}"
        )
    qwen = source_identity(Path(origins["qwen_tts"]).parent)
    historical = (
        source_identity(args.historical_source) if args.historical_source else None
    )
    result = {
        "python": sys.version,
        "python_executable_sha256": sha256(Path(sys.executable)),
        "base_python_executable_sha256": sha256(Path(sys.base_prefix) / "python.exe"),
        "python311_dll_sha256": sha256(Path(sys.base_prefix) / "python311.dll"),
        "platform": platform.platform(),
        "isolated": bool(sys.flags.isolated),
        "enable_user_site": site.ENABLE_USER_SITE,
        "module_origins": origins,
        "packages": {
            d.metadata["Name"]: d.version for d in importlib.metadata.distributions()
        },
        "qwen_source": qwen,
        "historical_source": historical,
        "historical_qwen_source_identical": historical == qwen if historical else None,
        "source_revision": (
            "PyPI qwen-tts 0.0.4 wheel; no Git checkout revision asserted"
        ),
        "install_report_sha256": sha256(args.install_report),
    }
    for path in (args.manifest, args.lock):
        if path.exists():
            raise FileExistsError(path)
        path.parent.mkdir(parents=True, exist_ok=True)
    args.lock.write_text("\n".join(lines) + "\n", encoding="utf-8")
    args.manifest.write_text(json.dumps(result, indent=2) + "\n", encoding="utf-8")
    print(
        json.dumps(
            {
                "isolated": True,
                "qwen_source_tree": qwen["tree_sha256"],
                "historical_qwen_source_identical": result[
                    "historical_qwen_source_identical"
                ],
            }
        )
    )


if __name__ == "__main__":
    main()
