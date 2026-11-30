"""In-memory RU-stress LoRA strength pilot (research-only).

This module never writes a checkpoint.  It validates the published Base and
adapter provenance once, keeps one resident model, and applies each beta from
an immutable BF16 snapshot using the exact FP32-then-BF16 rounding contract of
``merge-russian-stress-lora.py``.
"""

from __future__ import annotations

import argparse
import hashlib
import importlib.util
import json
import math
import random
import time
from collections.abc import Iterator, Mapping
from contextlib import contextmanager
from pathlib import Path
from typing import Any, Iterable

BETA_VALUES = (0.25, 0.30, 0.35, 0.40, 0.45, 0.50)


def _load_merger() -> Any:
    path = Path(__file__).with_name("merge-russian-stress-lora.py")
    spec = importlib.util.spec_from_file_location("merge_russian_stress_lora", path)
    if spec is None or spec.loader is None:
        raise RuntimeError(f"cannot load merger helper: {path}")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _load_identity() -> Any:
    path = Path(__file__).with_name("source_lab_identity.py")
    spec = importlib.util.spec_from_file_location("source_lab_identity", path)
    if spec is None or spec.loader is None:
        raise RuntimeError(f"cannot load identity helper: {path}")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _load_interventions() -> Any:
    path = Path(__file__).with_name("research_qwen_interventions.py")
    spec = importlib.util.spec_from_file_location("research_qwen_interventions", path)
    if spec is None or spec.loader is None:
        raise RuntimeError(f"cannot load intervention helper: {path}")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def _validate_beta_values(betas: Iterable[float]) -> tuple[float, ...]:
    values = tuple(float(value) for value in betas)
    if not values:
        raise ValueError("at least one beta is required")
    if any(not math.isfinite(value) or not 0.0 <= value <= 1.0 for value in values):
        raise ValueError("beta must be finite and in [0, 1]")
    if len(set(values)) != len(values):
        raise ValueError("beta values must be unique")
    return values


def validate_provenance(
    base_dir: Path,
    adapter_dir: Path,
    *,
    expected_base_revision: str,
    expected_base_sha256: str,
    expected_adapter_sha256: str,
    expected_pair_count: int,
) -> dict[str, Any]:
    """Validate immutable input identities without loading a second model."""
    merger = _load_merger()
    base_path = base_dir / "model.safetensors"
    adapter_path = adapter_dir / "adapter.safetensors"
    metadata_path = adapter_dir / "adapter.json"
    if not all(path.is_file() for path in (base_path, adapter_path, metadata_path)):
        raise FileNotFoundError("Base/adapter pilot inputs are incomplete")
    base_sha = sha256_file(base_path)
    adapter_sha = sha256_file(adapter_path)
    if base_sha != expected_base_sha256:
        raise ValueError(f"Base SHA-256 mismatch: {base_sha} != {expected_base_sha256}")
    if adapter_sha != expected_adapter_sha256:
        raise ValueError(
            f"adapter SHA-256 mismatch: {adapter_sha} != {expected_adapter_sha256}"
        )
    missing_metadata = [
        name
        for name in merger.CONVERTER_METADATA_FILES
        if not (base_dir / name).is_file()
    ]
    if missing_metadata:
        raise FileNotFoundError(
            "missing Base converter metadata: " + ", ".join(missing_metadata)
        )
    metadata = json.loads(metadata_path.read_text(encoding="utf-8"))
    if not isinstance(metadata, dict):
        raise ValueError("adapter metadata must be an object")
    rank, alpha = merger._validate_provenance(metadata, expected_base_revision)
    pairs = merger._pair_lora_tensors(adapter_path, expected_pair_count)
    return {
        "base_dir": str(base_dir.resolve()),
        "adapter_dir": str(adapter_dir.resolve()),
        "base_sha256": base_sha,
        "adapter_sha256": adapter_sha,
        "base_revision": expected_base_revision,
        "adapter_base_revision": metadata["base_revision"],
        "adapter_applied_to": metadata["applied_to"],
        "rank": rank,
        "alpha": alpha,
        "scale": alpha / rank,
        "lora_pair_count": len(pairs),
        "target_modules": metadata["target_modules"],
        "converter_metadata": {
            name: sha256_file(base_dir / name)
            for name in merger.CONVERTER_METADATA_FILES
        },
        "pairs": pairs,
    }


class InMemoryLoRABetaPilot:
    """Apply reversible LoRA deltas to one already loaded Talker model."""

    def __init__(self, model: Any, adapter_path: Path, provenance: dict[str, Any]):
        import torch
        from safetensors import safe_open

        self._torch = torch
        self.model = model
        self.provenance = provenance
        self._state = model.state_dict()
        self._originals: dict[str, torch.Tensor] = {}
        self._factors: dict[str, tuple[torch.Tensor, torch.Tensor]] = {}
        self._selective_active = False
        pairs = provenance["pairs"]
        with safe_open(str(adapter_path), framework="pt") as adapter:
            for stem, (a_key, b_key) in pairs.items():
                target_key = "talker.model." + stem + ".weight"
                if target_key not in self._state:
                    raise ValueError(f"missing resident Base LoRA target: {target_key}")
                target = self._state[target_key]
                a_source = adapter.get_tensor(a_key)
                b_source = adapter.get_tensor(b_key)
                if target.dtype != torch.bfloat16:
                    raise ValueError(f"resident target is not BF16: {target_key}")
                if target.ndim != 2 or a_source.ndim != 2 or b_source.ndim != 2:
                    raise ValueError(
                        f"LoRA target tensors must be matrices: {target_key}"
                    )
                if (
                    a_source.shape[1] != target.shape[1]
                    or b_source.shape[0] != target.shape[0]
                    or a_source.shape[0] != b_source.shape[1]
                ):
                    raise ValueError(f"LoRA shape mismatch for {target_key}")
                if (
                    not torch.isfinite(a_source).all().item()
                    or not torch.isfinite(b_source).all().item()
                ):
                    raise ValueError(
                        f"LoRA tensor contains non-finite values: {target_key}"
                    )
                # Keep the immutable Base snapshot on CPU. Materialise one
                # full delta at a time from compact rank factors.
                self._originals[target_key] = target.detach().cpu().clone()
                self._factors[target_key] = (b_source.float(), a_source.float())
        if len(self._factors) != provenance["lora_pair_count"]:
            raise ValueError("resident LoRA target count differs from provenance")
        self.restore()

    def restore(self) -> None:
        """Restore the exact resident Base tensors captured at construction."""
        with self._torch.inference_mode():
            for key, original in self._originals.items():
                self._state[key].copy_(original.to(device=self._state[key].device))

    def verify_restored(self) -> bool:
        """Return whether every resident target equals its immutable Base copy.

        The check deliberately compares CPU values instead of relying on a
        receipt flag.  This catches a failed or partial restore, including a
        restore that copied to the wrong device.
        """
        torch = self._torch
        for key, original in self._originals.items():
            resident = self._state[key].detach().to(device="cpu")
            if not torch.equal(resident, original):
                return False
        return True

    def restore_and_verify(self) -> None:
        """Restore resident Base tensors and fail closed if they differ."""
        self.restore()
        if not self.verify_restored():
            raise RuntimeError("resident Base tensors were not restored exactly")

    def apply(self, beta: float) -> dict[str, Any]:
        beta = _validate_beta_values((beta,))[0]
        return {
            "beta": beta,
            **self._apply_strengths(dict.fromkeys(self._originals, beta)),
        }

    def apply_selective(
        self, *, default: float = 0.0,
        layer_strengths: Mapping[int, float] | None = None,
        target_strengths: Mapping[str, float] | None = None,
    ) -> dict[str, Any]:
        """Apply target > layer > default LoRA strengths from immutable Base.

        Each tensor uses exactly ``BF16(Base.float() + ((B @ A) * scale) * beta)``.
        Only compact FP32 factors and one full target delta are resident on CPU.
        Unselected targets return to Base, rather than retaining a previous edit.
        Any application failure restores and verifies all Base LoRA targets.
        The caller must discard KV caches before using changed weights.
        """
        layers = dict(layer_strengths or {})
        targets = dict(target_strengths or {})
        strengths = _load_interventions().resolve_lora_strengths(
            tuple(self._originals), default=default,
            layer_strengths=layers, target_strengths=targets,
        )
        return {
            "default_beta": default,
            "layer_strengths": layers,
            "target_strengths": targets,
            **self._apply_strengths(strengths),
        }

    @contextmanager
    def selective(
        self, *, default: float = 0.0,
        layer_strengths: Mapping[int, float] | None = None,
        target_strengths: Mapping[str, float] | None = None,
    ) -> Iterator[dict[str, Any]]:
        """Scope a selective edit between verified Base states, including errors.

        Nested scopes and entry from edited weights are rejected: restoration is
        to immutable Base, not to an arbitrary previous intervention. This scope
        does not manage inference caches; each trajectory requires a fresh cache.
        """
        if self._selective_active:
            raise RuntimeError("selective LoRA scope is already active")
        if not self.verify_restored():
            raise RuntimeError("selective LoRA scope requires restored Base")
        self._selective_active = True
        try:
            yield self.apply_selective(
                default=default, layer_strengths=layer_strengths,
                target_strengths=target_strengths,
            )
        finally:
            try:
                self.restore_and_verify()
            finally:
                self._selective_active = False

    def _apply_strengths(self, strengths: Mapping[str, float]) -> dict[str, Any]:
        torch = self._torch
        target_stats: list[dict[str, Any]] = []
        scale = float(self.provenance["scale"])
        try:
            with torch.inference_mode():
                for key, original in self._originals.items():
                    beta = strengths[key]
                    b, a = self._factors[key]
                    delta = torch.matmul(b, a) * scale
                    if (
                        not torch.isfinite(delta).all().item()
                        or delta.abs().max().item() == 0
                    ):
                        raise ValueError(f"invalid all-zero/non-finite delta: {key}")
                    effective = delta * beta
                    resident = (original.float() + effective).to(dtype=original.dtype)
                    self._state[key].copy_(resident.to(device=self._state[key].device))
                    target_stats.append(
                        {
                            "tensor": key,
                            "shape": list(original.shape),
                            "beta": beta,
                            "raw_max_abs_delta": float(delta.abs().max().item()),
                            "effective_max_abs_delta": float(
                                effective.abs().max().item()
                            ),
                            "changed_after_cast": not torch.equal(original, resident),
                        }
                    )
        except BaseException:
            self.restore_and_verify()
            raise
        return {
            "target_tensor_count": len(target_stats),
            "modified_tensor_count": sum(
                1 for stat in target_stats if stat["changed_after_cast"]
            ),
            "unchanged_after_cast_tensor_count": sum(
                1 for stat in target_stats if not stat["changed_after_cast"]
            ),
            "target_stats": target_stats,
        }

    def run(self, betas: Iterable[float] = BETA_VALUES) -> dict[str, Any]:
        values = _validate_beta_values(betas)
        try:
            results = [self.apply(beta) for beta in values]
        finally:
            # A generation/apply failure must never leave a modified resident
            # model behind for a later request or diagnostic.
            self.restore_and_verify()
        return {
            "schema_version": 1,
            "scope": "research_only_in_memory_lora_beta_pilot",
            "betas": list(values),
            "base_state_restored_after_pilot": True,
            "checkpoint_writes": False,
            "results": results,
        }


def write_manifest(
    path: Path, provenance: dict[str, Any], pilot: dict[str, Any]
) -> None:
    """Write only a compact JSON receipt; reject model-like output paths."""
    if path.suffix.lower() != ".json":
        raise ValueError(
            "beta pilot manifest must be JSON; checkpoint writes are forbidden"
        )
    if path.exists():
        raise FileExistsError(path)
    payload = {
        **pilot,
        "provenance": {
            key: value for key, value in provenance.items() if key != "pairs"
        },
    }
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        json.dumps(payload, indent=2, ensure_ascii=False) + "\n", encoding="utf-8"
    )


def _artifact(path: Path) -> dict[str, Any]:
    return {
        "path": str(path),
        "bytes": path.stat().st_size,
        "sha256": sha256_file(path),
    }


def validate_resident_base_identity(
    pilot: InMemoryLoRABetaPilot, model_identity: dict[str, Any]
) -> dict[str, Any]:
    """Compare resident targets to an already validated raw tensor manifest.

    This must not mmap or reload the original monolithic checkpoint after the
    model is resident: that defeated the Windows low-commit sharded loader.
    """
    identity = _load_identity()
    expected_tensors = model_identity.get("tensors")
    if not isinstance(expected_tensors, dict):
        raise ValueError("validated Base tensor manifest is required")
    checked = 0
    for key, original in pilot._originals.items():
        if key not in expected_tensors:
            raise ValueError(f"Base tensor manifest is missing resident tensor: {key}")
        expected = expected_tensors[key]
        if identity.resident_tensor_identity(pilot._state[key]) != expected:
            raise ValueError(
                f"resident tensor differs from Base tensor manifest: {key}"
            )
        if identity.resident_tensor_identity(original) != expected:
            raise ValueError(f"restore tensor differs from Base tensor manifest: {key}")
        checked += 1
    if checked != pilot.provenance["lora_pair_count"]:
        raise ValueError("resident identity target count differs from provenance")
    return {
        "identity_basis": "validated_model_dir_raw_tensor_manifest",
        "model_dir": model_identity.get("model_dir"),
        "checkpoint_reference": model_identity.get("checkpoint_reference"),
        "target_tensor_count": checked,
        "hash_chunk_bytes": 1024 * 1024,
        "verified": True,
    }


def validate_materialized_merge_equivalence(
    pilot: InMemoryLoRABetaPilot,
    beta: float,
    adapter_path: Path,
    *,
    materialized_identity: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Check all resident LoRA targets against independent merger arithmetic.

    Only one reference target is materialized at a time, from the immutable
    Base snapshot and freshly read adapter factors (not the pilot's factors).
    An optional validated, serialized checkpoint manifest additionally proves
    byte identity to those checkpoint targets. This is a target-level check,
    not a claim that a complete checkpoint was written or generation matched.
    Base is restored and checked even if any comparison fails.
    """
    from safetensors import safe_open

    beta = _validate_beta_values((beta,))[0]
    identity = _load_identity()
    torch = pilot._torch
    serialized = None
    if materialized_identity is not None:
        serialized = materialized_identity.get("tensors")
        if not isinstance(serialized, dict):
            raise ValueError("materialized checkpoint tensor manifest is required")
    target_identities: dict[str, Any] = {}
    pilot.restore_and_verify()
    try:
        applied = pilot.apply(beta)
        with safe_open(str(adapter_path), framework="pt") as adapter:
            for stem, (a_key, b_key) in pilot.provenance["pairs"].items():
                key = "talker.model." + stem + ".weight"
                original = pilot._originals[key]
                # Preserve the merger's separate FP32 roundings, including
                # scale before beta. Folding them together is not equivalent.
                a = adapter.get_tensor(a_key).float()
                b = adapter.get_tensor(b_key).float()
                raw_delta = torch.matmul(b, a) * float(pilot.provenance["scale"])
                effective_delta = raw_delta * beta
                expected = (original.float() + effective_delta).to(original.dtype)
                expected_identity = identity.resident_tensor_identity(expected)
                if (
                    identity.resident_tensor_identity(pilot._state[key])
                    != expected_identity
                ):
                    raise ValueError(f"resident/materialized merge differs: {key}")
                if serialized is not None and serialized.get(key) != expected_identity:
                    raise ValueError(f"serialized/materialized merge differs: {key}")
                target_identities[key] = expected_identity
        if len(target_identities) != pilot.provenance["lora_pair_count"]:
            raise ValueError("merge equivalence target count differs from provenance")
        return {
            "beta": beta,
            "target_tensor_count": len(target_identities),
            "modified_tensor_count": applied["modified_tensor_count"],
            "equivalence_scope": (
                "serialized_checkpoint_lora_targets"
                if serialized is not None
                else "independent_materialized_reference_lora_targets"
            ),
            "target_manifest_sha256": hashlib.sha256(
                json.dumps(target_identities, sort_keys=True).encode("utf-8")
            ).hexdigest(),
            "verified": True,
            "checkpoint_writes": False,
            "base_state_restored": True,
        }
    finally:
        pilot.restore_and_verify()


def _load_cases(path: Path) -> list[dict[str, Any]]:
    value = json.loads(path.read_text(encoding="utf-8-sig"))
    if not isinstance(value, list) or not value:
        raise ValueError("cases must be a non-empty JSON list")
    names: set[str] = set()
    for case in value:
        if not isinstance(case, dict):
            raise ValueError("every case must be an object")
        name = case.get("name")
        if not isinstance(name, str) or not name or name in names:
            raise ValueError(f"invalid or duplicate case name: {name!r}")
        names.add(name)
        if not isinstance(case.get("text"), str) or not case["text"].strip():
            raise ValueError(f"missing case text: {name}")
        if not isinstance(case.get("language"), str) or not case["language"]:
            raise ValueError(f"missing case language: {name}")
    return value


def _seed_everything(seed: int, torch: Any, np: Any) -> None:
    random.seed(seed)
    np.random.seed(seed % (2**32))
    torch.manual_seed(seed)
    if torch.cuda.is_available():
        torch.cuda.manual_seed_all(seed)


def _generation_kwargs(case: dict[str, Any]) -> dict[str, Any]:
    return {
        "text": case["text"],
        "language": case["language"],
        "do_sample": True,
        "top_k": 50,
        "top_p": 1.0,
        "temperature": 0.9,
        "subtalker_dosample": True,
        "subtalker_top_k": 50,
        "subtalker_top_p": 1.0,
        "subtalker_temperature": 0.9,
        "repetition_penalty": 1.05,
        "max_new_tokens": int(case.get("max_new_tokens", 256)),
    }


def run_generation_matrix(
    tts: Any,
    pilot: InMemoryLoRABetaPilot,
    *,
    reference: Path,
    reference_text: str,
    cases: list[dict[str, Any]],
    output_dir: Path,
    seed: int,
    device: str,
    betas: Iterable[float] = BETA_VALUES,
    max_trace_steps: int = 512,
    max_trace_bytes: int = 64 * 1024 * 1024,
) -> list[dict[str, Any]]:
    """Generate the compact β corpus from one resident model.

    Every WAV is intentionally marked ``not_assessed``.  The observation hook
    runs before codec trimming and records raw EOS logits, selected IDs,
    complete frames, and the stop reason alongside PCM.
    """
    import numpy as np
    import soundfile as sf
    import torch
    from research_qwen_eos import TalkerObservation

    reference_audio, reference_rate = sf.read(
        str(reference), dtype="float32", always_2d=False
    )
    prompt = tts.create_voice_clone_prompt(
        ref_audio=(reference_audio, reference_rate),
        ref_text=reference_text,
        x_vector_only_mode=False,
    )
    output_dir.mkdir(parents=True, exist_ok=False)
    results: list[dict[str, Any]] = []
    try:
        for beta in _validate_beta_values(betas):
            delta = pilot.apply(beta)
            for case in cases:
                case_seed = int(case.get("seed", seed))
                _seed_everything(case_seed, torch, np)
                started = time.perf_counter()
                with TalkerObservation(
                    tts.model.talker,
                    enabled=True,
                    max_steps=max_trace_steps,
                    max_score_bytes=max_trace_bytes,
                ) as observation:
                    wavs, sample_rate = tts.generate_voice_clone(
                        voice_clone_prompt=prompt,
                        **_generation_kwargs(case),
                    )
                if device.startswith("cuda"):
                    torch.cuda.synchronize(device)
                wav = np.asarray(wavs[0])
                case_dir = output_dir / f"beta-{beta:.2f}-{case['name']}"
                observation.save(case_dir)
                np.save(case_dir / "pcm.npy", wav, allow_pickle=False)
                sf.write(case_dir / "audio.wav", wav, sample_rate)
                results.append(
                    {
                        "beta": beta,
                        "name": case["name"],
                        "seed": case_seed,
                        "sample_rate": sample_rate,
                        "samples": int(wav.shape[0]),
                        "duration_seconds": float(wav.shape[0] / sample_rate),
                        "elapsed_seconds": time.perf_counter() - started,
                        "delta": {
                            key: value
                            for key, value in delta.items()
                            if key != "target_stats"
                        },
                        "stop": observation.summary,
                        "trace": _artifact(case_dir / "trace.json"),
                        "codes": _artifact(case_dir / "complete-codes.npy"),
                        "sampler_scores": _artifact(case_dir / "sampler-scores.npz"),
                        "pcm": _artifact(case_dir / "pcm.npy"),
                        "wav": _artifact(case_dir / "audio.wav"),
                        "listening": "not_assessed",
                    }
                )
    finally:
        # Keep this guard around the complete matrix, including observation
        # and file-writing failures, not just the normal success path.
        pilot.restore_and_verify()
    return results


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--base-dir", type=Path, required=True)
    parser.add_argument("--adapter-dir", type=Path, required=True)
    parser.add_argument("--model-dir", type=Path, required=True)
    parser.add_argument("--manifest", type=Path, required=True)
    parser.add_argument("--reference", type=Path)
    parser.add_argument("--reference-text", type=Path)
    parser.add_argument("--cases", type=Path)
    parser.add_argument("--output-dir", type=Path)
    parser.add_argument("--seed", type=int, default=64)
    parser.add_argument(
        "--betas",
        type=float,
        nargs="+",
        default=list(BETA_VALUES),
        help="LoRA strengths to apply; defaults to the full pilot matrix",
    )
    parser.add_argument("--max-trace-steps", type=int, default=512)
    parser.add_argument("--max-trace-bytes", type=int, default=64 * 1024 * 1024)
    parser.add_argument("--device", default="cuda:0")
    parser.add_argument("--expected-base-revision", default=None)
    parser.add_argument("--expected-base-sha256", default=None)
    parser.add_argument("--expected-adapter-sha256", default=None)
    parser.add_argument("--expected-lora-pairs", type=int, default=None)
    args = parser.parse_args()
    merger = _load_merger()
    provenance = validate_provenance(
        args.base_dir,
        args.adapter_dir,
        expected_base_revision=(
            args.expected_base_revision or merger.EXPECTED_BASE_REVISION
        ),
        expected_base_sha256=args.expected_base_sha256 or merger.EXPECTED_BASE_SHA256,
        expected_adapter_sha256=(
            args.expected_adapter_sha256 or merger.EXPECTED_ADAPTER_SHA256
        ),
        expected_pair_count=args.expected_lora_pairs or merger.EXPECTED_LORA_PAIRS,
    )
    from source_lab_identity import validate_model_dir_identity

    model_identity = validate_model_dir_identity(
        args.model_dir,
        checkpoint_weights=args.base_dir / "model.safetensors",
        checkpoint_sha256=provenance["base_sha256"],
    )
    import torch
    from qwen_tts import Qwen3TTSModel

    model = Qwen3TTSModel.from_pretrained(
        str(args.model_dir),
        device_map=args.device,
        dtype=torch.bfloat16,
        local_files_only=True,
        low_cpu_mem_usage=True,
        offload_state_dict=True,
    )
    pilot = InMemoryLoRABetaPilot(
        model.model, args.adapter_dir / "adapter.safetensors", provenance
    )
    resident_identity = validate_resident_base_identity(pilot, model_identity)
    betas = _validate_beta_values(args.betas)
    result = pilot.run(betas)
    result["model_dir_identity"] = model_identity
    result["resident_base_identity"] = resident_identity
    generation_arguments = (
        args.reference,
        args.reference_text,
        args.cases,
        args.output_dir,
    )
    if any(generation_arguments) and not all(generation_arguments):
        raise ValueError(
            "reference, reference-text, cases, and output-dir must be supplied together"
        )
    if args.reference:
        cases = _load_cases(args.cases)
        reference_text = args.reference_text.read_text(encoding="utf-8-sig")
        result["generation"] = {
            "reference": _artifact(args.reference),
            "reference_text": reference_text,
            "cases": cases,
            "seed": args.seed,
            "listening": "not_assessed",
            "results": run_generation_matrix(
                model,
                pilot,
                reference=args.reference,
                reference_text=reference_text,
                cases=cases,
                output_dir=args.output_dir,
                seed=args.seed,
                device=args.device,
                betas=betas,
                max_trace_steps=args.max_trace_steps,
                max_trace_bytes=args.max_trace_bytes,
            ),
        }
    write_manifest(args.manifest, provenance, result)
    print(
        json.dumps(
            {key: value for key, value in result.items() if key != "results"},
            indent=2,
        )
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
