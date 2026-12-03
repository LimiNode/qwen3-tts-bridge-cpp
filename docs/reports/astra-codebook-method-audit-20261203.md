# Independent method audit: what should a correction optimize?

Research only. Baseline revision: `212eafa1a593dff883bf717b3e01c1bda547f721`.
This is a CPU reanalysis of **existing** trajectories, a check of the pinned
model and public training code, and a choice of calibration donors. It is
not a new listening verdict or evidence of a repaired model. R1 remains NO-GO.

## The previous local objective was internally consistent but insufficient

The [504 published signed derivatives](astra-attention-gradient-measurements-20261202.json)
match the original `qualification.json` (SHA-256 `8d78f47e7ded514939291448abee590ed3873e3fe042dca30b4c1148395f6ab8`)
by context, anchor, decision, metric and tensor. These are 21 targets × two
metrics × two anchors × three histories × two decisions, **not 504 trials**.
Both histories of Ладно. have exactly the same prefill derivative vectors at
each anchor. Base self-KL has maximum absolute derivative `1.39e-8`.

At full RU the following are signed sensitivities to an **additional**
positive adapter increment, not absolute weight coefficients. Each cell
is L1 Attention O / L1 MLP gate.

| Fixed history | d(EOS log odds), prefill | d(EOS log odds), endpoint | d(audio KL), prefill | d(audio KL), endpoint |
| --- | ---: | ---: | ---: | ---: |
| RU Нет., 3 frames | +0.142 / +0.204 | +1.089 / +1.155 | +1.587 / +2.226 | −0.311 / −0.367 |
| RU Ладно., 2 frames | +0.191 / +0.296 | +0.714 / +0.884 | +1.738 / +2.434 | −0.302 / −0.286 |
| Base Ладно., 12 frames | +0.191 / +0.296 | +0.111 / +0.118 | +1.738 / +2.434 | −0.0037 / −0.0179 |

Across all 21 early targets, audio KL sensitivity flips sign from prefill to
the RU endpoint for **16/21** on Нет. and **19/21** on Ладно. A local
single-target sign screen gives 17 targets whose reduction and four whose
increase lowers EOS at *both* RU endpoints. Requiring simultaneous
improvement in audio KL at both endpoints leaves **zero targets in either
direction**. The rule was `sign * derivative < 0` for every required
context/metric, not a significance test or an optimized composite score.
This rejects that first-order criterion for those 21 scalar gates; combinations,
other layers, spectral directions and the β=.35 anchor were not tested by it.

All 20 central differences can be recomputed from the stored plus/minus
endpoints; maximum error relative to autograd was 0.514 under the prior
exploratory BF16 tolerance. Only five tensor/anchor pairs, all on the first
history, were sampled. A fresh differentiable Talker tape replays fixed
inputs with KV ancestry from prefill; it does not differentiate through a
sampled token. Dynamic output-gate gradients are not exact derivatives of
rounded, materialized BF16 checkpoints. E.g. at RU, L1 O −.25, the actual
weight edit gives audio KL **0.04949 above** its dynamic endpoint.

The [materialized intervention](astra-targeted-intervention-measurements-20261202.json)
did produce the predicted trade-off: EOS/(EOS+audio) at the RU endpoints
fell .999683→.995290 (Нет.) and .996885→.986416 (Ладно.), whereas audio-only
KL(Base‖edited) rose 8.111→8.936 and 6.174→6.637. At the healthy Base
Ладно. endpoint EOS also fell (.01847→.01576) and KL rose (.346→.370).
These probabilities are not the post-sampler selection probabilities. No
usable response among [12 short recordings](astra-targeted-interventions-listening-20261202.json)
is evidence against this **speech correction**; it does not establish that
the increase in KL caused a particular sound. No per-track voice failure
can be inferred from the folder-wide development listening observation.

## First divergence: a mismatching code is not an acoustic error label

Reopened free traces and their bound WAV/codes/PCM/scores in the primary
checkout, rehashed all four payloads per trajectory, checked the empty
initial cache/prefill signatures and verified each first codebook against
the actual Talker selections before terminal EOS. These ten traces have
no forced prefix. Historical `screen-cf-*` traces, despite their name, are
**not** free: they force two complete Base frames.

| Case, seed | Free state | First Talker ID | Residual codes different from Base in frame 0 (of 15) | Free frames | Listening scope |
| --- | --- | ---: | ---: | ---: | --- |
| Нет., 64 | Base / full RU / CF | 842 / 663 / 663 | 0 / 13 / 13 | 11 / 3 / 3 | Base normal; RU/CF no voice |
| Нет., 64 | Hybrid A / β=.35 | 842 / 842 | 12 / 13 | 6 / 14 | A very fast, possible extra «да»; β normal |
| Ладно., 2027 | Base / full RU / CF | 424 / 1720 / 1720 | 0 / 15 / 15 | 12 / 2 / 2 | Base normal; RU/CF no voice |
| Ладно., 2027 | Hybrid A / β=.35 | 842 / 424 | 13 / 10 | 13 / 13 | Both normal |

For each text the first external input signatures agree across states.
Normalized Talker hidden bytes at that position differ from Base for all
four other states. Crucially, β=.35 and Hybrid A **both** share Base's
first coarse code for Нет., and the *normal* β=.35 trajectory disagrees
with Base on more residual codes than the abnormal A. Maximizing exact
code matches to a single healthy donor is not a suitable acceptance gate.
The [hybrid](astra-lora-hybrids-listening-20261130.json),
[CF](astra-controls-listening-20261130.json) and
[β=.35](astra-lora-refinement-listening-20261201.json) ratings refer to
their respective free WAVs, not forced controls. The original seed resets
Python, NumPy and torch for each free call. Identical seeds do not keep
later inputs or RNG schedules matched once autoregressive histories differ.

There is already a discriminating fixed-prefix result: feeding RU exactly
two healthy Base Ладно. frames yields raw EOS .00649, versus .99688 on
the two RU frames. For Нет., the corresponding values are .00142 and
.04825. See the [complete-prefix measurements](astra-causal-history-measurements-20261130.json),
rechecked against the saved results identity `88f53ade…`. On free RU
Ладно., raw EOS after one frame is already .99969 but the *effective*
probability is zero; only after two frames is it .99845. The ordinary
sampler and an artificial terminal prefix boundary must not be conflated
with the raw model. Neither a forced history nor its decoding is evidence
for producing healthy frames unassisted.

## Teacher alignment and source audit

The local pinned `qwen_tts/core/models/modeling_qwen3_tts.py`
(PyPI qwen-tts 0.0.4; SHA-256 `9c5b54d9435604c6cbfda0fbbaeb77d4c959b0f95592b00f40c507f5364ede38`)
returns the normalized **previous Talker position's** hidden vector as
`past_hidden`; Predictor generation concatenates it with the embedding of
the *selected coarse token for the current frame*. The 15 predicted codes
and coarse embedding then form the next Talker input. `forward_sub_talker_finetune`
uses the corresponding hidden and teacher codes 0…14 to predict codes 1…15.
There is no residual prediction target for EOS. Unchanged Predictor weights
therefore do not imply unchanged residual logits. The new qualification
must compare each of 15 heads on the same prefixes to the sequential path;
merely comparing the mean loss could hide a shifted head.

- [RU trainer, pinned](https://github.com/olluorg/voicy/blob/fe0d2a411af202b53e1f9a25f5bfb7a7525a9f3c/scripts/stress_ft_train.py):
  builder fuses aligned reference text/codes, last ICL position predicts
  first frame; one terminal EOS target follows the final coarse code.
  Frozen Predictor propagates gradient to the Talker hidden state.
  Loss is coarse CE + 0.3 × residual CE. It uses returned residual **logits**
  and labels `codes[:,1:]` directly, avoiding a second causal label shift.
- [RU data selector](https://github.com/olluorg/voicy/blob/fe0d2a411af202b53e1f9a25f5bfb7a7525a9f3c/scripts/stress_ft_data.py):
  RuLS targets are 3–14 s, references *another* utterance of that reader
  4–10 s, plain reference transcript, combining U+0301 after a vowel with
  per-word mark probability .7. The local adapter metadata reports 11.9 h
  RuLS + 3,000 ESpeech shifted-stress utterances; the [ESpeech selector](https://github.com/olluorg/voicy/blob/fe0d2a411af202b53e1f9a25f5bfb7a7525a9f3c/scripts/stress_ft_espeech.py)
  also selects normative same-voice reference codes of length 50–125.
  This is **not** an empirically measured length histogram of the whole
  training mixture. Our 17.600 s reference and ≤1 s Base words are outside
  the RuLS selector's intervals. Historical [native reference tests](qwen3-tts-research-consolidation-20261128.md)
  found ~83 vs ~178 ms first PCM in one comparison and a short-reference
  voice failure; no inference that shortening fixes EOS or cloning.
- CF [metadata](https://huggingface.co/siriusfreak/qwen3-tts-12hz-1.7b-ru-stress-cf/blob/c16b3af3db3095120efc1ebb73f6522442bcb3b1/lora/adapter.json),
  [trainer](https://huggingface.co/siriusfreak/qwen3-tts-12hz-1.7b-ru-stress-cf/blob/c16b3af3db3095120efc1ebb73f6522442bcb3b1/scripts/train_variant.py)
  and [probe](https://huggingface.co/siriusfreak/qwen3-tts-12hz-1.7b-ru-stress-cf/blob/c16b3af3db3095120efc1ebb73f6522442bcb3b1/scripts/probe.py)
  were inspected at the same public revision. The recipe adds a counterfactual
  hinge on *summed coarse-code* NLL, verified and self-distilled data, then
  hard positives/negatives. The probe holds real audio fixed, moves or
  removes one mark and sums log-likelihood **including terminal EOS**. It
  does not measure Predictor losses. For our short sample, report frame and
  terminal terms separately; pair the same marked audio in both directions
  and avoid treating frames, reread WAVs or books as independent speakers.
  No training-label bug was identified by this audit.

## Calibration donors (not held-out and not a universal speech target)

The minimal bidirectional pair is β=.35 **му́ка / мука́**, same carrier
sentence «Он произнёс слово …», seed 65. [Tracks 12 and 13](astra-attention-localization-listening-20261202.json)
are normal by the user's explicit all-others-normal rule; unlike the замо́к
contrast or атлас, neither has a later contradictory/residual defect.
These are synthesized donors, **not independently recorded human speech**.
Original WAV, listening copy, codes, scores and PCM were checked against
the tracked verdict and local trace. Relative to
`.tmp/base-acceptance/astra-lora-refinement-cmp50hx-20261201/run-001/campaign/`:

| Donor directory | Frames × books | SHA-256 of complete-codes.npy | SHA-256 of audio.wav |
| --- | ---: | --- | --- |
| `development-beta035-ru-muka-acute` | 30 × 16 | `13836df7381b971c67ea80c7d151592e59b7bcfd30375c7c8c01d6b8d7e84370` | `ebcdc5ee6ad81aa508148f6a8a7f1b1921e5483bd917271a7afabb116298b75b` |
| `development-beta035-ru-muka-final` | 28 × 16 | `e9424e978ebf00574d933fd0af3e80ae168295b2aa8016f7db0565c159875359` | `b238254bea168232c41610c3775aa47bd2cb421ce4bd7df417e9b8262ab39464` |

The original aligned ICL reference WAV is `90e5f7576991ea5b9f0a85e9109f7bd31ff667c4a12d58783a06c650796c3ca1`;
the UTF-8 reference transcript **with terminal LF** hashes to `5e52183b1b467a0c91813ea1805ca2db5f685460b2ca0f0e7fea75d2163bed1c`.
Prefill signatures have the same 230 positions but intentionally different
embeddings. Compare correct and wrong marks on **each same target audio**;
do not compare NLLs for different durations as though paired. Use normal
unmarked Base tracks 05/06 in the hybrid receipt for interpolation and a
normal terminal control, not as the only stress teacher.

## Decision boundaries for the new study

- H1 (excess EOS) has support on short RU histories, but a selective
  reduction and a Base-like frame count did not suffice. H2 (bad early
  acoustic trajectory) and H3 (hidden-to-Predictor conditioning) have
  temporal evidence, not proof of the particular speech or voice cause.
  Force the same coarse ID and swap the hidden conditioning in isolation;
  include identity and reverse controls. Then compare a **free** output.
- H4 (coverage/geometry) is plausible from the recipes and reference
  measurements; the data mixture and acoustic content confound a blanket
  duration explanation. H5 (separable stress/reliability directions)
  remains open. Selection must protect stress-mark sensitivity, voiced
  duration/ending and ordinary code likelihood at β=.35, not only EOS at β=1.
- [Spectral Surgery](https://arxiv.org/abs/2603.03995) adjusts singular values
  in learned LoRA directions under a magnitude constraint; its Llama/Qwen
  *text* benchmarks are not TTS validation. QR of B and Aᵀ plus SVD of their
  small core permits real rank-16 directions without a dense full SVD.
  [Qwen-TTS acoustic probes](https://arxiv.org/abs/2610.40505) distinguish
  predictability from successful steering. [AtP*](https://arxiv.org/abs/2403.00745)
  addresses false negatives of gradient activation-patching approximations;
  [EAP-IG](https://arxiv.org/abs/2403.17806) evaluates circuit faithfulness,
  not just overlap. Ordinary scalar-gate derivatives are neither algorithm.
  Test a materialized edit, matched random/reverse/no-op controls and listening
  before considering promotion; a single conditional waveform, KL sign or
  speaker proxy is insufficient.

## Static test on actual RU factors: rounding changes the direction

Before inspecting results, fixed three same-shape O projections (layers
1, 14 and 27) and three perturbations per matrix: top singular direction,
second direction, reversed top. Their designed norm is the same *within
each matrix*, 0.10 × its second singular value. The [CPU measurement](astra-codebook-spectral-cpu-20261203.json)
binds the adapter, prior inventory, verified Base manifest and the exact
qualification source. One Base shard at a time; no weights or audio exported.

| Layer | Numerical rank | Relative reconstruction error | Continuous norm | Realized BF16 norm: top / second / reversed | Top cosine with intended direction |
| ---: | ---: | ---: | ---: | --- | ---: |
| 1 | 16 | 1.10e−7 | .01622 | .04040 / .03910 / .04026 | .408 |
| 14 | 16 | 1.07e−7 | .01614 | .03787 / .03796 / .03792 | .429 |
| 27 | 16 | 1.07e−7 | .01510 | .03665 / .03589 / .03644 | .415 |

Verified both singular equations against the FP32 scaled dense update,
all 16 singular values against the historical inventory, and each
zero-step tensor **exactly** against the direct one-round β=.35 merge.
The numerical rank threshold is `eps_fp32 × max(shape) × sigma_max`.
The eigenvectors are not being estimated from a difference of two rounded
checkpoints. Yet the difference of the *rounded effective weights* for a
nonzero intervention is materially different from its ideal direction.
Across the nine comparisons the cosine is .408–.430 and 670,173–689,901
BF16 elements change per matrix. This is measured quantization behavior;
neither singular value size nor these norms show a useful speech correction.
Measure actual weight displacements before calling two edits norm-matched.

Reproduce on the locked research CPU interpreter (thread counts as in
the measurement), using the primary checkout's evidence, not the worktree
as an artifact root:

```powershell
$env:CUDA_VISIBLE_DEVICES = '-1'
$env:OMP_NUM_THREADS = '2'
$env:MKL_NUM_THREADS = '2'
& $researchPython scripts/qwen_lora_spectrum.py --artifact-root $primaryCheckout --adapter $adapterFile
```
