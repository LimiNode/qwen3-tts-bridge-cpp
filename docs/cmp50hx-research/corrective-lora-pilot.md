# Corrective LoRA pilot at the global β=.35 anchor

Status: research only; CPU preparation. **No GPU window is authorized by this
plan; R1 remains NO-GO.** The previous weight-space study rejects its chosen
three-projection edit, not all other LoRA directions. No production API,
checkpoint, release pins, or protocol changes are part of this work.

## What to fit

Prefer a separately removable corrective adapter on the verified global
β=.35 anchor. Freeze original RU factors, Base, all embeddings, the speaker
encoder, Predictor parameters, and the speech tokenizer/decoder. Attach the
new factors only to explicitly named Talker linears. Do not detach the
Talker hidden state on the way to the frozen Predictor. Start with B=0
so attaching the adapter is an identity. Keep both anchor and correction
identified; do not overwrite or export a baseline model.

For each tensor, define `D_ru = (B_ru @ A_ru) * scale_ru`. The training
anchor is the existing one-round `W_035 = BF16(W_Base.float() + .35 * D_ru)`.
Dynamic training adds the correction to the linear output using FP32
factors, then casts the activation. The pilot uses `alpha=rank` so
`scale_corr=1`. A separate local merge candidate is
`BF16(W_035.float() + (B_corr @ A_corr) * scale_corr)`. It need not
be equivalent to the dynamic path, nor to the different one-round formula
that sums both deltas on pristine Base before casting. Verify zero-correction
identity, new-factor identities and nonselected weights; then measure dynamic
and merged forward/quality parity before considering an export.

Continuing the original rank-16 adapter with .35 scale is an alternative:
on the *pristine* Base, the initial function can be reproduced by leaving the
factors intact and changing their effective scale. It changes the stress
adapter itself and ties improvement to retaining its useful behavior; the
correction cannot be independently disabled. Optimizing through a reduced
scale also changes update magnitudes. Fitting the old factors on top of a
materialized .35 anchor would instead count its old delta twice. Keep
continuation out of the first pilot.

## Data and objectives

Use the [pinned RU and CF recipes audited earlier](../reports/astra-codebook-method-audit-20261203.md)
as geometry and training references. RU gives an aligned ICL target and
correct next-row labels but its RuLS selector emphasizes 3–14 s targets;
CF compares marks on identical audio with a coarse-only loss. Neither
qualifies our short-reply coverage. Obtain consented/authorized human
short and marked readings; use voice/text/work groups for leakage control,
and keep all previously used cases out of independent final evaluation.
Synthetic audio can support preservation after human review; it is not the
ground truth for learning normative stress.

For N validated target codec frames, prefill predicts c0 of frame 0, and a
fresh-cache forced replay consumes the previous full 16-code frame before
predicting the next. At decision N, target terminal EOS, not an audio code.
At emitted frames, measure c0 audio NLL and EOS-vs-audio continuation NLL
separately. Predictor heads 0–14 score codes 1–15 conditioned on the same
previous codes using the existing direct residual NLL helper; no generic
causal shift or residual EOS. A right/wrong mark contrast changes only the
mark, holding target codes and reference fixed. Preserve useful behaviors
with explicit anchor distillation on separate, listener-checked rows.
Retain individual terms; a gain in one term cannot be called a listening win.
No global EOS suppression or pathological short outputs as gold labels.

## Resources: inference evidence and static accounting, not a measured step

The local pinned Base identity lists **480 tensors / 3,857,354,880 B**
(3.59 GiB), before codec/speaker wrappers, allocator, activations, cached
states, or Windows driver overhead. Each of three candidate smoke O
projections has shape 2048 × 2048. Three targets are a sizing example,
not evidence that those layers are best. For FP32 factors and gradients
with two FP32 AdamW moments, count `16 * r * sum(in + out)` bytes:

| Target scope | Rank 4 | Rank 8 |
|---|---:|---:|
| Three O projections | 49,152 parameters / 0.75 MiB | 98,304 / 1.50 MiB |
| All 196 original targets (sizing comparison only) | 4,358,144 / 66.50 MiB | 8,716,288 / 133.00 MiB |

These are persistent factor-related bytes, not optimizer temporary workspace.
One 64-frame residual-logit tensor (15 × 2048 FP32 scores per frame) is
7.5 MiB before backward data. At 384 prefill tokens, the eager attention
matrix alone has 4.5 MiB/layer in BF16 (16 heads), or 126 MiB across 28 layers
for one stored matrix per layer. Duplicated softmax state, the two stress
graphs, differentiable growing KV, tape replay strategy and allocator can
cost much more. Rank 8 doubles only the adapter term. Start at rank 4 for
smoke simplicity; do not select a production rank until a measured profile
and listening support it.

Existing CMP 50HX observations are calibration only: the W1 signed-gate
study recorded a 7.77 GiB monitored peak; W2 scoped BF16 evaluation peaked
at 9.65 GiB. Neither was a training step. For the first one-lane marked
step at W1-like geometry (at most about 230 prefill tokens and 30 target
frames), a planning estimate is **about 12 GiB before contingency**:
3.59 GiB for the frozen weight payload plus twice the W1 difference
`7.77 - 3.59 GiB` as a proxy for retaining the right and wrong graphs.
This intentionally double-counts some shared overhead, while new batched
Predictor activations or unfused backward work can exceed the proxy.
Allow about 2 GiB contingency (~14 GiB planning figure) and do not assume
it covers the implementation cap of 384 prefill / 64 target frames.
Reserve the full prior **18 GiB ceiling**
for planning purposes; this is a guard, not a predicted peak. Use one
resident model; record allocated, reserved and NVML VRAM, RSS, system commit,
elapsed time and actual batch geometry. Do not extrapolate to another rank,
batch, stress pair or sequence length without measuring. Preserve the prior
24 GiB RSS, 8 GiB commit headroom, 2 GiB free disk and 1 GiB artifact limits;
reuse the isolated runtime, serial supervision and CMP UUID only if a new
window is approved. No installation, full-model training or bulk data
preparation is required for the initial CPU test.

## Stop and admission

1. CPU: validate local reviews/licensing and splits; prove clean codec/label
   alignment, masking, terminal targets, finite backward to Talker adapters,
   immutable frozen weights, and adapter save/reload/merge on a small fixture.
2. Before training on speech: compile a small manifest from individually
   verified recordings. Keep train, development and sealed final evaluation
   separate. A missing vetted corpus leaves real-data qualification blocked.
3. If separately authorized: run one measured forward/backward/Adam step
   using one short record (then one marked pair). Stop on nonfinite/zero
   learning gradients, identity drift, or any resource/deadline guard.
   Only then repeat a few training steps on the small train set to verify
   overfit behavior, not to choose a speaker, claim improved speech, or
   tune against the final set. A proposed initial smoke is rank 4, three
   explicit Talker O projections, 2–3 reviewed short/marked records, no
   more than eight update steps. The first marked counterfactual should use
   an actual human recording and a separately verified same-speaker ICL
   reference.
4. No model promotion from a decreasing training loss. Generate free paired
   listening cases only in a separately authorized experiment. Check short
   intelligibility, acoustic integrity of final syllables, natural stopping,
   both mark directions, ordinary long speech and reference voice under
   varied aligned ICL, followed by untouched final evaluation.

## Reproduce the CPU preparation

The [source and corpus gate](corrective-lora-corpus-20261203.md) explains
which recordings are admissible and how to keep cohort groups disjoint.
Do not substitute the non-admitted template or the archived W2 clips for
a curated train cohort. In this worktree:

```powershell
$primary = (Resolve-Path ../..).Path
$researchPython = Join-Path $primary '.tmp/source-lab-20261129/venv/Scripts/python.exe'
$env:CUDA_VISIBLE_DEVICES = '-1'
$env:HF_HUB_OFFLINE = '1'
& $researchPython -E -s -m unittest discover -s tests/python -p '*corrective*.py'
```

Once separate curated manifests pass the cohort gate, use explicit paths
inside the primary workspace. `$compiled` and `$smoke` must be unused
directories under `.tmp/base-acceptance/<run-id>/`. The two commands are
CPU-only:

```powershell
& $researchPython -E -s scripts/compile-qwen-corrective-teachers.py `
  --workspace $primary --dataset $trainManifest --output $compiled
& $researchPython -E -s scripts/run-qwen-corrective-lora.py `
  --workspace $primary --manifest (Join-Path $compiled 'compiled.json') `
  --output $smoke --rank 4 --layers 0 1 2 --steps 4
```

The compiler binds the train manifest and the complete audio frame IDs,
captures exact input positions/masks/embeddings, checks full history and
terminal alignment against the real pinned Qwen path, and verifies that a
fresh tape reproduces row logits and hidden states. It skips codec decode
and emits no WAV. The train runner verifies the same Base/adapter and
revalidates the compiled payload before fitting. It writes only a local
adapter and smoke report; it never serializes a merged checkpoint.

The locked CPU test set passed on small, randomly initialized instances of
the pinned Talker and Predictor, not a trained voice. The 18-update
rank-8 fixture (one O projection, two-frame synthetic teachers) reduced
the weighted stress objective from 10.692810 to 10.672578 and the short
objective from 10.405434 to 10.382788; preservation KL ended at about
0.000002. Tests verify label masks including terminal EOS, nonzero
residual-only gradient through Predictor, frozen residents and hook restore,
and adapter-only save/reload/effective-weight equality. The independent
compiler test checks both marks on the same codes through the pinned
aligned-ICL source. A trained-voice correction or training-step VRAM
measurement does not follow from these checks.

### Real-anchor CPU capture check

Separately, on Windows with CUDA hidden and four Torch CPU threads, loaded
the verified sharded 1.7B Base and in-memory materialized global β=.35.
Used only the frozen W2 no-op `ru-ladno` seed-2027 **code history**, with
the matching reference WAV and exact transcript. Rehashed the W2 result
(`253a5305c987b7de5e5a1d8aae25d811800da949f7ee08c235639f4c514a783a`),
the bound trace and source codec matrix
(`08b3922c2b2a3c62a2b19aba0a1fd5a8afea335c73158e33bc4f9aac93c76afe`).
The reference WAV identity is
`90e5f7576991ea5b9f0a85e9109f7bd31ff667c4a12d58783a06c650796c3ca1`.

The compiler's capture function reproduced all **13 × 16 codec IDs**,
14 raw decision/hidden rows (including the terminal row) exactly on a
fresh tape, with 230 prefill positions and 1,026,676 tape bytes.
Restoration to the full verified Base succeeded. The CPU check took
560.953 s including validation, load, reference encoding and restore,
and peaked at 9,097,760,768 bytes of Windows working set. CUDA was not
initialized. This measures a **capture check**, not training, acoustic
parity with GPU, or training-step VRAM. The archived synthetic example
was not added to a train cohort. No PCM, adapter or checkpoint was written.

To repeat the check without enrolling the sample, call `cpu_anchor(primary)`
from `qwen_corrective_lora.py`, use the W2 result's reference and exact
`reference_text` to call the upstream `create_voice_clone_prompt`, and
pass the resulting prompt, bound case text and
`MatchedHistory(np.load(complete-codes.npy, allow_pickle=False))` to
`capture` in `scripts/compile-qwen-corrective-teachers.py`. Use the
no-op trace from `run-002/campaign/codebook_followup/free-no-op-ru-ladno`;
this path does not use or write a compiled training manifest.
