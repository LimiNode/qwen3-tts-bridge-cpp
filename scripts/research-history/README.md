# Historical LoRA sensitivity runner

`lora-pilot-20261129.py` is the recovered final runner for the 2026-11-29
30-case pilot. It is retained for review, not as the qualified EOS diagnostic.
The early intermediate runs omitted the two low-memory loader kwargs;
the recovered version supplies both for the endpoint retries.

**Known diagnostic defect:** `first_codebook_eos` inspects the already-trimmed
codes returned by Qwen. Its `false` values do not establish the stop reason.
Do not use this field for EOS qualification. The corrected source laboratory
observes actual selected tokens before Qwen's outer trimming instead.

Historical runtime: CPython 3.11.9, torch 2.10.0+cu128, Transformers 4.57.3,
safetensors 0.8.0. The Qwen package was loaded from the global user site
through `PYTHONPATH` in an ESpeech environment. That setup is not the new
source-lab contract. The exact wheel/source identity is recorded by the
corrective source-lab manifest; no unverifiable Git revision is invented for
a PyPI installation.

The loader in that Transformers version discards `low_cpu_mem_usage` and
`offload_state_dict` (`modeling_utils.py`, `from_pretrained`). These kwargs
are no-ops, not an explanation for the successful retry. Sharding and the
available Windows commit headroom were the material loading conditions.
The pilot's receipts retain the originally reported arguments for audit.

To reproduce the historical workload, use the isolated source-lab environment
and pass `--model-dir`, `--reference`, `--output-dir`, and `--seed 64`.
All six request texts, original aligned ICL transcript, sampler options and
the per-request RNG reset are in the runner. This creates **new, unassessed**
WAVs; do not transfer the earlier listening verdicts to them. There is no
reason to rerun the complete beta matrix merely to repair documentation.
