"""Bounded corrective LoRA research on exact full-codec teacher tapes.

All model weights are frozen. Only the new FP32 Talker factors are optimized;
the real Predictor is differentiable with respect to its Talker input.
"""

from __future__ import annotations

import math
import re
import time
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from qwen_predictor_probe import predictor_logits, residual_kl, residual_nll
from research_qwen_gradients import forward_tape_rows

ANCHOR = {
    "base_sha256": "38fc7fc51c5e776e840414b6fd443962e9411b9654888fd7913e4da643cb857c",
    "ru_adapter_sha256": (
        "702338d0e81ef8d04715ebd19ebe5eaf43b83446c04ee37f1a9108a9235f2b99"
    ),
    "beta": 0.35,
}
TARGET = re.compile(r"talker\.model\.layers\.([0-9]+)\.self_attn\.o_proj\.weight")
MAX_FRAMES = 64
MAX_PREFILL = 384
MAX_EXAMPLES = 8
MAX_STEPS = 32
MAX_TARGETS = 8
WEIGHTS = {
    "coarse": 1.0,
    "residual": 1.0,
    "continue": 1.0,
    "terminal_eos": 1.0,
    "stress": 0.25,
    "preservation": 1.0,
}


@dataclass(frozen=True)
class CompiledTeacher:
    codes: Any
    correct: Any
    wrong: Any = None
    label_mask: Any = None


def _validate(teacher: CompiledTeacher, vocab: int) -> Any:
    import torch  # type: ignore[import-not-found]

    codes = teacher.codes
    if (
        codes.ndim != 2
        or not 1 <= codes.shape[0] <= MAX_FRAMES
        or codes.shape[1] != 16
        or codes.dtype != torch.long
        or codes.min() < 0
        or codes.max() >= vocab
    ):
        raise ValueError("teacher needs nonempty [frames,16] audio IDs, never EOS")
    count = len(codes) + 1
    for tape in (teacher.correct, teacher.wrong):
        if tape is not None and (
            len(tape.steps) != count
            or len(tape.cache_lengths) != count
            or tape.cache_lengths[0] != 0
        ):
            raise ValueError("one pre-code row per frame plus the terminal decision")
    if teacher.wrong is not None:
        if teacher.wrong.cache_lengths != teacher.correct.cache_lengths:
            raise ValueError("stress counterfactual changed cache geometry")
        changed = False
        for correct, wrong in zip(
            teacher.correct.steps, teacher.wrong.steps, strict=True
        ):
            if correct.keys() != wrong.keys():
                raise ValueError("stress counterfactual changed decoder input schema")
            for name in correct:
                a, b = correct[name], wrong[name]
                if name == "inputs_embeds":
                    if a.shape != b.shape or a.dtype != b.dtype:
                        raise ValueError("stress counterfactual changed input shape")
                    changed |= not torch.equal(a, b)
                elif not (
                    a.dtype == b.dtype and torch.equal(a, b)
                    if torch.is_tensor(a)
                    else a == b
                ):
                    raise ValueError(
                        "stress counterfactual changed non-text conditioning"
                    )
        if not changed:
            raise ValueError("stress counterfactual has identical embeddings")
    mask = teacher.label_mask
    if mask is None:
        return torch.ones(count, dtype=torch.bool, device=codes.device)
    if (
        mask.dtype != torch.bool
        or mask.shape != (count,)
        or not mask[-1]
        or not mask[:-1].any()
    ):
        raise ValueError("mask requires audio labels and an unmasked terminal EOS")
    return mask


def _score(talker: Any, tape: Any, codes: Any, mask: Any) -> tuple:
    import torch  # type: ignore[import-not-found]

    eos = talker.config.codec_eos_token_id
    vocab = talker.config.code_predictor_config.vocab_size
    decisions = [i for i in range(len(codes)) if mask[i]]
    saved = forward_tape_rows(talker, tape, {*decisions, len(codes)})
    rows = torch.stack([saved[i][0] for i in (*decisions, len(codes))])
    hidden = torch.cat([saved[i][1] for i in decisions])
    frames = codes[decisions].to(rows.device)
    if not vocab <= eos < rows.shape[-1] or not torch.isfinite(rows).all():
        raise ValueError("EOS must be finite and disjoint from audio IDs")
    coarse = rows[:, :vocab]
    eos_odds = rows[:, eos] - coarse.logsumexp(-1)
    predictions = predictor_logits(talker, hidden, frames)
    losses = {
        "coarse": -coarse[:-1].log_softmax(-1).gather(1, frames[:, :1]).mean(),
        "residual": residual_nll(predictions, frames).mean(),
        "continue": torch.nn.functional.softplus(eos_odds[:-1]).mean(),
        "terminal_eos": torch.nn.functional.softplus(-eos_odds[-1]),
    }
    return losses, (torch.cat((coarse, rows[:, eos : eos + 1]), 1), predictions)


def loss_terms(
    talker: Any, teacher: CompiledTeacher, *, donor: tuple | None = None
) -> tuple[dict, tuple]:
    """Score observed IDs, not a causal-LM loss with an extra label shift."""
    import torch  # type: ignore[import-not-found]

    vocab = talker.config.code_predictor_config.vocab_size
    mask = _validate(teacher, vocab)
    terms, scores = _score(talker, teacher.correct, teacher.codes, mask)
    if teacher.wrong is not None:
        wrong, _ = _score(talker, teacher.wrong, teacher.codes, mask)
        # Compare exactly the same complete target audio, keeping EOS/length
        # out of the mark contrast. Positive margin favors the correct mark.
        margin = (
            wrong["coarse"] - terms["coarse"] + wrong["residual"] - terms["residual"]
        )
        terms["stress"] = torch.nn.functional.softplus(-margin)
        terms["stress_margin"] = margin
    if donor is not None:
        c0, residual = scores
        reference = donor[0].detach().to(c0.device).log_softmax(-1)
        terms["preservation"] = (
            reference.exp() * (reference - c0.log_softmax(-1))
        ).sum(-1).mean() + residual_kl(donor[1], residual).mean()
    return terms, scores


class CorrectiveLoRA:
    """Own small correction factors and remove all training hooks on exit."""

    def __init__(
        self,
        model: Any,
        targets: list[str],
        *,
        rank: int,
        seed: int,
        anchor: dict | None = None,
    ) -> None:
        import torch  # type: ignore[import-not-found]

        if (
            rank not in (4, 8)
            or not 1 <= len(set(targets)) == len(targets) <= MAX_TARGETS
            or any(TARGET.fullmatch(name) is None for name in targets)
        ):
            raise ValueError(
                "rank 4/8 and up to eight exact Talker attention O targets"
            )
        self.model = model
        self.rank = rank
        self.anchor = dict(ANCHOR if anchor is None else anchor)
        self.enabled = True
        self._handles: list = []
        self._flags: list = []
        self._modes: list = []
        self._modules = {}
        self.factors: dict[str, tuple[Any, Any]] = {}
        gen = torch.Generator(device="cpu").manual_seed(seed)
        for key in sorted(targets):
            module = model.get_submodule(key.removesuffix(".weight"))
            if not isinstance(module, torch.nn.Linear) or (
                rank > min(module.in_features, module.out_features)
            ):
                raise ValueError(f"target/rank does not match a linear matrix: {key}")
            self._modules[key] = module
            a = torch.randn(rank, module.in_features, generator=gen)
            a = a.mul_(module.in_features**-0.5).to(module.weight.device)
            b = torch.zeros(module.out_features, rank, device=module.weight.device)
            self.factors[key] = (torch.nn.Parameter(b), torch.nn.Parameter(a))

    def parameters(self) -> list:
        return [v for pair in self.factors.values() for v in pair]

    def __enter__(self) -> CorrectiveLoRA:
        import torch  # type: ignore[import-not-found]

        if self._flags:
            raise RuntimeError("correction already active")
        self._flags = [(p, p.requires_grad) for p in self.model.parameters()]
        self._modes = [(m, m.training) for m in self.model.modules()]
        try:
            self.model.eval().requires_grad_(False)
            for key, module in self._modules.items():
                b, a = self.factors[key]

                def hook(_module: Any, args: Any, result: Any, b=b, a=a) -> Any:
                    if not self.enabled:
                        return result
                    delta = torch.nn.functional.linear(
                        torch.nn.functional.linear(args[0].float(), a),
                        b,
                    )
                    return (result.float() + delta).to(result.dtype)

                self._handles.append(module.register_forward_hook(hook))
        except BaseException:
            self.__exit__()
            raise
        return self

    def __exit__(self, *_: Any) -> None:
        for handle in reversed(self._handles):
            handle.remove()
        self._handles.clear()
        for param, enabled in self._flags:
            param.requires_grad_(enabled)
        self._flags.clear()
        for module, training in self._modes:
            module.training = training
        self._modes.clear()

    def merge_values(self) -> dict:
        """Return materialized targets, not a second model or checkpoint."""
        import torch  # type: ignore[import-not-found]

        with torch.no_grad():
            return {
                name: (self._modules[name].weight.float() + (b @ a)).to(
                    self._modules[name].weight.dtype
                )
                for name, (b, a) in self.factors.items()
            }

    def save(self, path: Path) -> None:
        import json

        from safetensors.torch import save  # type: ignore[import-not-found]

        tensors = {
            f"{name}.{suffix}": tensor.detach().cpu().contiguous()
            for name, (b, a) in self.factors.items()
            for suffix, tensor in (("lora_B", b), ("lora_A", a))
        }
        meta = {
            "format": "qwen-corrective-lora-v1",
            "rank": str(self.rank),
            "alpha": str(self.rank),
            "anchor": json.dumps(self.anchor, sort_keys=True),
        }
        with path.open("xb") as stream:
            stream.write(save(tensors, meta))

    def load(self, path: Path) -> None:
        import json

        import torch  # type: ignore[import-not-found]
        from safetensors import safe_open  # type: ignore[import-not-found]

        with safe_open(str(path), framework="pt", device="cpu") as data:
            expected = {
                f"{name}.{key}": tensor
                for name, (b, a) in self.factors.items()
                for key, tensor in (("lora_B", b), ("lora_A", a))
            }
            meta = data.metadata()
            if (
                not meta
                or meta["format"] != "qwen-corrective-lora-v1"
                or int(meta["rank"]) != self.rank
                or int(meta["alpha"]) != self.rank
                or json.loads(meta["anchor"]) != self.anchor
                or set(data.keys()) != expected.keys()
            ):
                raise ValueError("adapter format, scale, targets or anchor differs")
            values = {key: data.get_tensor(key) for key in expected}
            if any(
                v.shape != expected[k].shape
                or v.dtype != torch.float32
                or not torch.isfinite(v).all()
                for k, v in values.items()
            ):
                raise ValueError("invalid correction factor")
            with torch.no_grad():
                for key, value in values.items():
                    expected[key].copy_(value)


def overfit(
    model: Any,
    correction: CorrectiveLoRA,
    examples: list,
    *,
    steps: int,
    learning_rate: float,
    deadline: float,
) -> dict:
    """One utterance graph at a time; train-only rows, no quality promotion."""
    import torch  # type: ignore[import-not-found]

    if (
        correction.model is not model
        or not 1 <= len(examples) <= MAX_EXAMPLES
        or len({name for name, _, _ in examples}) != len(examples)
        or not len(examples) <= steps <= MAX_STEPS
        or not 0 < learning_rate <= 0.01
        or all(kind == "preservation" for _, kind, _ in examples)
        or any(
            kind not in ("supervised", "stress", "preservation")
            or (teacher.wrong is not None) != (kind == "stress")
            for _, kind, teacher in examples
        )
    ):
        raise ValueError(
            "bounded smoke requires prepared train rows and a supervised target"
        )
    opt = torch.optim.AdamW(correction.parameters(), lr=learning_rate, weight_decay=0)

    def objective(kind: str, terms: dict) -> Any:
        # Preservation inputs never receive synthetic pronunciation targets.
        if kind == "preservation":
            return terms["preservation"]
        return sum(v * WEIGHTS[k] for k, v in terms.items() if k in WEIGHTS)

    def admit() -> None:
        if time.monotonic() >= deadline:
            raise TimeoutError("corrective LoRA smoke deadline")

    def evaluate() -> dict:
        result = {}
        with torch.no_grad():
            for name, kind, example in examples:
                admit()
                terms, _ = loss_terms(model.talker, example, donor=donors.get(name))
                result[name] = {
                    **{k: float(v) for k, v in terms.items()},
                    "objective": float(objective(kind, terms)),
                }
        return result

    donors: dict = {}
    with correction:
        correction.enabled = False
        try:
            with torch.no_grad():
                for name, kind, example in examples:
                    if kind == "preservation":
                        admit()
                        _, donors[name] = loss_terms(model.talker, example)
        finally:
            correction.enabled = True
        initial = evaluate()
        grad_norms = []
        for i in range(steps):
            admit()
            name, kind, example = examples[i % len(examples)]
            opt.zero_grad(set_to_none=True)
            terms, _ = loss_terms(model.talker, example, donor=donors.get(name))
            loss = objective(kind, terms)
            if not torch.isfinite(loss):
                raise ValueError(f"nonfinite loss: {name}")
            loss.backward()
            if any(x.grad is not None for x in model.parameters()):
                raise ValueError("a frozen model parameter received a gradient")
            if any(p.grad is None for p in correction.parameters()):
                raise ValueError("correction factor disconnected from objective")
            norm = torch.nn.utils.clip_grad_norm_(
                correction.parameters(),
                max_norm=1.0,
                error_if_nonfinite=True,
            )
            grad_norms.append(float(norm))
            opt.step()
        final = evaluate()
    if not any(n > 0 and math.isfinite(n) for n in grad_norms):
        raise ValueError("no correction gradient was observed")
    return {
        "initial": initial,
        "final": final,
        "grad_norms": grad_norms,
        "speech_quality": "not_assessed",
    }


@contextmanager
def cpu_anchor(workspace: Path):
    """Load the historical beta=.35 exactly; no model download or GPU."""
    import importlib.metadata
    import importlib.util
    import json
    import os
    import runpy
    import sys

    import psutil  # type: ignore[import-not-found]
    import torch  # type: ignore[import-not-found]
    from lora_beta_pilot import (
        InMemoryLoRABetaPilot,
        _load_merger,
        sha256_file,
        validate_resident_base_identity,
    )
    from qwen_codebook_campaign import configurations
    from source_lab_identity import validate_model_dir_identity

    if os.environ.get("CUDA_VISIBLE_DEVICES") != "-1" or torch.cuda.is_initialized():
        raise RuntimeError(
            "CPU only: set CUDA_VISIBLE_DEVICES=-1 before launching Python"
        )
    scripts = Path(__file__).parent
    versions = runpy.run_path(str(scripts / "probe-source-lab-runtime.py"))[
        "locked_versions"
    ](scripts / "source-lab-requirements.lock.txt")
    if any(importlib.metadata.version(name) != want for name, want in versions.items()):
        raise ValueError("use the pinned source-lab research requirements")
    historical = json.loads(
        (
            workspace
            / ".tmp/base-acceptance/source-lab-cmp50hx-20261129"
            / "preparation/environment.json"
        ).read_text(encoding="utf-8")
    )
    qwen_spec = importlib.util.find_spec("qwen_tts")
    prefix = Path(sys.prefix).resolve()
    if (
        qwen_spec is None
        or qwen_spec.origin is None
        or not Path(qwen_spec.origin).resolve().is_relative_to(prefix)
    ):
        raise ValueError("Qwen must originate in the pinned research environment")
    source_root = Path(qwen_spec.origin).resolve().parent
    for path, digest in historical["qwen_source"]["files"].items():
        if sha256_file(source_root / path) != digest:
            raise ValueError(f"Qwen source differs from the frozen source-lab: {path}")
    from transformers.generation import utils  # type: ignore[import-not-found]

    receipt = json.loads(
        (
            scripts.parent / "docs/reports/qwen3-tts-source-lab-cmp50hx-20261129.json"
        ).read_text(encoding="utf-8")
    )
    sampler = Path(utils.__file__).resolve()
    if not sampler.is_relative_to(prefix) or (
        sha256_file(sampler)
        != receipt["environment"]["transformers_sampler_source_sha256"]
    ):
        raise ValueError("Transformers sampler differs from the frozen source-lab")
    if psutil.virtual_memory().available < 12 * 1024**3:
        raise RuntimeError(
            "need at least 12 GiB free physical RAM before CPU model load"
        )
    if os.name == "nt":
        monitor = runpy.run_path(str(scripts / "run-source-lab-window.py"))
        if (
            monitor["commit_headroom_bytes"](monitor["host_memory_snapshot"]())
            < 16 * 1024**3
        ):
            raise RuntimeError("need at least 16 GiB Windows commit headroom")
    run = runpy.run_path(str(scripts / "run-qwen-lora-hybrids.py"))
    plan_path = (
        scripts.parent
        / "docs/cmp50hx-research"
        / "astra-codebook-window1-plan-20261203.json"
    )
    plan = json.loads(plan_path.read_text(encoding="utf-8"))
    stage, _, previous, original, identities = run["validate_evidence"](
        plan, workspace, sha256_file
    )
    identity_path = stage / "model-identities.json"
    base = identities["base"]
    reference = base["checkpoint_reference"]
    adapter = workspace / original["adapter_dir"] / "adapter.safetensors"
    provenance = dict(previous["adapter_provenance"])
    if (
        reference["sha256"] != ANCHOR["base_sha256"]
        or not reference["verified"]
        or provenance["adapter_sha256"] != ANCHOR["ru_adapter_sha256"]
        or sha256_file(adapter) != ANCHOR["ru_adapter_sha256"]
        or "auxiliary" not in base
    ):
        raise ValueError(
            f"unverified Base/adapter/auxiliary identities: {identity_path}"
        )
    base_dir = Path(base["model_dir"])
    # validate_model_dir_identity expects the identity object, not the
    # multi-model historical wrapper; compare the returned raw inventory.
    actual = validate_model_dir_identity(base_dir)
    if any(actual[k] != base[k] for k in ("tensors", "auxiliary")):
        raise ValueError("the sharded Base or its auxiliary files changed")
    provenance["pairs"] = _load_merger()._pair_lora_tensors(
        adapter, provenance["lora_pair_count"]
    )
    from qwen_tts import Qwen3TTSModel  # type: ignore[import-not-found]

    tts = Qwen3TTSModel.from_pretrained(
        base_dir,
        device_map="cpu",
        dtype=torch.bfloat16,
        local_files_only=True,
        low_cpu_mem_usage=True,
        offload_state_dict=True,
    )
    if any(p.device.type != "cpu" for p in tts.model.parameters()):
        raise ValueError("non-CPU Qwen model")
    pilot = InMemoryLoRABetaPilot(tts.model, adapter, provenance)
    validate_resident_base_identity(pilot, actual)
    configs = run["configurations"](pilot._originals)
    configs.update(configurations(pilot._originals, configs["base"]["groups"]))
    try:
        with pilot.selective(default=ANCHOR["beta"]):
            anchor = run["verify_weight_state"](pilot, configs["beta035"], identities)
            if anchor["fractional_targets_exact"] != 196:
                raise ValueError("beta=.35 not applied to all RU LoRA targets")
            yield tts, dict(ANCHOR)
            run["verify_weight_state"](pilot, configs["beta035"], identities)
    finally:
        pilot.restore_and_verify()
        run["verify_weight_state"](pilot, configs["base"], identities)


def load_compiled(
    workspace: Path,
    manifest: Path,
    *,
    expected_anchor: dict | None = None,
) -> list[tuple[str, str, CompiledTeacher]]:
    """Check acquisition provenance and tensor payloads before model loading."""
    import json

    import torch  # type: ignore[import-not-found]
    from lora_beta_pilot import sha256_file
    from qwen_corrective_corpus import validate_manifest
    from research_qwen_gradients import DecoderInputTape
    from safetensors.torch import load_file  # type: ignore[import-not-found]

    data = json.loads(manifest.read_text(encoding="utf-8"))
    workspace = workspace.resolve(strict=True)
    if (
        data["schema_version"] != 1
        or data["anchor"] != (ANCHOR if expected_anchor is None else expected_anchor)
        or not 1 <= len(data["examples"]) <= MAX_EXAMPLES
    ):
        raise ValueError("unsupported schema, anchor or smoke example count")

    def bound(entry: dict, cap: int) -> Path:
        relative = Path(entry["path"])
        if relative.is_absolute() or relative.drive or ".." in relative.parts:
            raise ValueError("compiled bindings must stay under the workspace")
        path = (workspace / relative).resolve(strict=True)
        if (
            not path.is_relative_to(workspace)
            or not path.is_file()
            or not 0 < path.stat().st_size <= cap
            or sha256_file(path) != entry["sha256"]
        ):
            raise ValueError("compiled input failed size, path or SHA-256 binding")
        return path

    corpus = validate_manifest(
        bound(data["dataset_manifest"], 4 * 1024**2), expected_split="train"
    )
    source = {r["id"]: r for r in corpus["examples"]}
    loaded = []
    seen = set()
    required = {"inputs_embeds", "attention_mask", "position_ids", "cache_position"}
    for row in data["examples"]:
        name, purpose = row["id"], row["purpose"]
        if (
            name in seen
            or name not in source
            or any(
                row.get(k) != source[name].get(k)
                for k in ("split", "purpose", "text", "wrong_text")
            )
        ):
            raise ValueError(
                "compiled id/split/purpose/text differs from curated corpus"
            )
        seen.add(name)
        tensors = load_file(str(bound(row["payload"], 32 * 1024**2)), device="cpu")
        codes, mask = tensors.pop("codes"), tensors.pop("label_mask", None)
        if codes.ndim != 2 or not 1 <= len(codes) <= MAX_FRAMES:
            raise ValueError("compiled duration exceeds the smoke frame budget")

        def unpack(
            prefix: str, binding: dict, frame_count: int, tensors: dict
        ) -> DecoderInputTape:
            tape = DecoderInputTape(None)
            entries = binding["steps"]
            if not len(entries) == len(binding["cache_lengths"]) == frame_count + 1:
                raise ValueError("teacher/tape lengths differ")
            cached = 0
            width = None
            for i, (scalar, cache_len) in enumerate(
                zip(entries, binding["cache_lengths"], strict=True)
            ):
                if (
                    not isinstance(scalar, dict)
                    or type(cache_len) is not int
                    or cache_len != cached
                    or scalar.keys()
                    - {
                        "input_ids",
                        "use_cache",
                        "output_attentions",
                        "output_hidden_states",
                        "return_dict",
                    }
                    or scalar.get("input_ids") is not None
                    or any(
                        v is not None and type(v) is not bool for v in scalar.values()
                    )
                ):
                    raise ValueError(
                        "decoder tape scalar kwargs/cache were not qualified"
                    )
                fields = {k: tensors.pop(f"{prefix}.{i}.{k}") for k in required}
                emb = fields["inputs_embeds"]
                if (
                    emb.ndim != 3
                    or emb.shape[0] != 1
                    or not emb.is_floating_point()
                    or not (
                        emb.shape[1] == 1 if i else 1 <= emb.shape[1] <= MAX_PREFILL
                    )
                    or not torch.isfinite(emb).all()
                ):
                    raise ValueError("invalid or overlong decoder embedding tape")
                if width is None:
                    width = emb.shape[-1]
                n = emb.shape[1]
                positions = fields["position_ids"]
                attention = fields["attention_mask"]
                if (
                    emb.shape[-1] != width
                    or positions.shape != (3, 1, n)
                    or not torch.isfinite(positions).all()
                    or attention.shape != (1, cached + n)
                    or not ((attention == 0) | (attention == 1)).all()
                    or fields["cache_position"].dtype != torch.long
                    or not torch.equal(
                        fields["cache_position"], torch.arange(cached, cached + n)
                    )
                ):
                    raise ValueError("invalid exact decoder tape geometry")
                tape.steps.append({**scalar, **fields})
                tape.cache_lengths.append(cache_len)
                cached += n
            return tape

        teacher = CompiledTeacher(
            codes,
            unpack("correct", row["correct"], len(codes), tensors),
            unpack("wrong", row["wrong"], len(codes), tensors)
            if purpose == "stress"
            else None,
            mask,
        )
        if tensors or ("wrong" in row) != (purpose == "stress"):
            raise ValueError("unused tensors or incorrect contrast in compiled payload")
        _validate(teacher, 2048)
        loaded.append((name, purpose, teacher))
    return loaded
