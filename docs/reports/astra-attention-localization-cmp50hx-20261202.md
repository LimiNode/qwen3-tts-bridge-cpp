# Hybrid D development and real-Qwen gradient qualification

Status: scoped mechanical/gradient qualification passed; subsequent human
development listening **failed**. D has3/10 normal tracks, six pronunciation
defects and one vowel-duration concern; reused beta=.35 has8/10 normal tracks
and two defects. See the [per-file listening report](astra-attention-localization-listening-20261202.json).
Research only, **R1 NO-GO**. No production changes, checkpoint export,
held-out evaluation, head search or broad beta sweep.

## Evidence and execution

The [canonical receipt](astra-attention-localization-cmp50hx-20261202.json)
binds the local payloads, and the [complete compact measurements](astra-attention-gradient-measurements-20261202.json)
publish every signed target score, finite-difference sample and materialized
probe. The [frozen protocol](../cmp50hx-research/astra-attention-localization-20261202.md)
and plan were published at `755bcc14833852bc36f598360ccbe726dfabc598` before
the new user-authorized window. That is the experiment source revision;
postflight auditor/report changes are committed separately afterward.

The window started at 2026-12-02 01:44:41 UTC and took **1004.266 seconds
(16m44.266s)** including CUDA preflight. Both jobs returned zero; no resource
stop, timeout or monitor error. One resident Qwen process used CMP 50HX only.
The locked Python 3.11.9 / torch 2.10.0+cu128 / Transformers 4.57.3 /
Qwen-TTS 0.0.4 environment and pinned sources were revalidated, including
real FP32/BF16 CUDA operations. BF16 is emulated on SM75.

- Monitored peak GPU usage: 7,161,774,080 bytes (6.67 GiB).
- Maximum backward allocated/reserved: 6,327,355,904 / 6,966,738,944 bytes.
- Monitored process RSS peak: 5,288,755,200 bytes.
- Minimum Windows commit headroom: 31,385,784,320 bytes, measured with
  `GetPerformanceInfo`, above the 8 GiB reserve.
- Postflight inventory: 124 files, 22,474,231 bytes; free disk remained above
  the 2 GiB reserve. GPU returned to 11 MiB / idle after process exit.

## D development: generated and assessed by the user

Hybrid D uses beta=0 on layers 0--2 and beta=.35 on layers 3--27. All ten
development cases at seed65 completed, retained all 16 codebooks and stopped
on EOS. Their full prefill conditioning was checked against the ten existing
beta=.35 controls: original aligned reference/transcript including terminal
LF, corpus, language and sampler. Controls were rehashed, not regenerated.
Free trajectories after prefill may differ by design.

| Case | D complete codec frames | Listening |
| --- | ---: | --- |
| stress contrast | 60 | pronunciation defects: заемок / замоек |
| му́ка / мука́ | 35 / 31 | pronunciation defects: муека / мукае |
| а́тлас / атла́с | 44 / 41 | pronunciation defects: аетлас / атлаес |
| пла́чу / плачу́ | 27 / 27 | prolonged а concern / pronunciation defect плачую |
| MGU long | 100 | normal by user, including stress |
| All right | 16 | normal by user |
| natural ending | 72 | normal by user |

The CPU postflight independently recomputed 463 score rows, checked 48
trajectory payload bindings, twelve gradient tape/trace bindings, all 21
listening copies, and the exact restored historical Base trajectory.
Nonempty PCM and EOS are not evidence of full spoken text or correct stress.

Local paired packet:
`.tmp/base-acceptance/astra-attention-localization-cmp50hx-20261202/run-001/listening-d-versus-beta035`.
00 is the original reference; 01--10 are new D, 11--20 the corresponding
existing beta=.35 controls. Compare 01/11 through 10/20. Files are byte-exact
copies, without fading, trimming, padding, resampling or normalization.
The manifest/README retain exact texts. Assess full text, phonemes, intended
stress, voice, naturalness and tail separately. In the unmarked MGU sentence,
the expected normative pronunciation is **проце́ссор**, not процессо́р.
Prior beta listening remains in its [original report](astra-lora-refinement-listening-20261201.json).
The subsequent [actual user assessment](astra-attention-localization-listening-20261202.json)
is now recorded for all20 candidates; copying alone did not create it.
The reference has no new rating. The user explicitly declared all unlisted
candidate tracks normal, without defects and with correct stress.

## Human observations and candidate decision

Six D files have clear word/phoneme distortions (01--05 and07); D06 retains
the intended word/stress but has an unusually prolonged а. Do not recast
duration as a wrong-stress failure or D07's broadly correct stress as correct
pronunciation. D08--10 are normal under the user's stated scope.
The good two short D replies from December1 therefore did not qualify D's
development pronunciation. **Do not advance D to independent-seed expansion
on this failed gate.**

For the identical saved beta=.35 controls,11 has a distorted second замо́к
(heard замоек), and18 has explicit процессо́р rather than normative проце́ссор.
The other eight are normal in this assessment. This is a new human observation
of the same audio, not an independent synthesis sample. In the earlier report11
was normal,15 had a minor atlas residual and18 had a tentative processor stress
concern. Preserve that dated report: the current observation changes11 to a
pronunciation defect,15 to normal by explicit exclusion, and18 to a confirmed
reported stress error. Do not count the two assessments as independent trials.

Within this paired ten-phrase seed65 sample beta=.35 has fewer concerns than
D, but it is not defect-free or production-qualified. Generic normal wording
does not separately establish reference-voice similarity, dedicated tail
assessment or sequential isolation; those canonical criteria remain unassessed.
All21 source/copy WAV pairs were rehashed for this update, including reference.
Frozen WAV/PCM, traces, inventory and generation-time not_assessed labels are
unchanged. The tracked listening report/canonical receipt own the current gate.

## Real gradient path: qualified within the frozen exploratory contract

All three full-history contexts completed under separate Base and full
RU-stress resident anchors: RU `Ладно.` (two frames), RU `Нет.` (three),
and normal Base `Ладно.` (twelve). Histories retain all sixteen codebooks.
Decision0 and the complete-history endpoint give twelve zero-gate forward
comparisons, all exact against original-generator logits. Grad-OFF/ON and
post-scope repeats passed. Fresh differentiable KV caches preserve ancestry
to prefill; EOS prefill derivatives are finite and nonzero. Hooks, parameter
flags, resident Base targets and final historical Base generation restored.
This differentiates the exact Talker input tape, not the Predictor sampler
or an end-to-end differentiable free-synthesis pipeline.

The published 504 signed scores cover all21 early targets (12 Attention,
nine MLP), both metrics, anchors and decisions. Gates are **additional signed
low-rank output deltas** at zero on the loaded anchor, not absolute beta.
The smooth diagnostics use raw EOS versus log-sum-exp of explicit audio IDs,
and audio-only `KL(Base || anchor)` on identical histories. Service tokens
are excluded. Base self-KL is stationary; tiny floating-point derivatives
around 1e-8 are not an importance ranking.

| Frozen history, endpoint | Base EOS log odds | RU EOS log odds | RU audio KL | Largest RU absolute EOS derivative |
| --- | ---: | ---: | ---: | --- |
| RU Ладно., 2 | -12.3625 | 5.7683 | 6.1735 | L1 MLP gate, +0.8844 |
| RU Нет., 3 | -13.4587 | 8.0568 | 8.1112 | L1 MLP gate, +1.1553 |
| Base Ладно., 12 | -1.6743 | -3.9728 | 0.3455 | L1 MLP gate, +0.1181 |

L1 Attention output is the leading Attention EOS derivative at both short
RU endpoints (+0.7144/+1.0888); however **L1 MLP gate is larger**. At the
normal ending other MLP derivatives also compete, with different signs.
These observations support a small Attention/MLP comparison, not suppression
of MLP results, an identified EOS neuron, or a universal correction.
Absolute ranking is local; signed changes must be retained for interventions.

All **20/20** central dynamic-gate comparisons at steps .125/.25 on the first
context met the frozen exploratory BF16 bound:
`abs(fd - grad) <= .25 + .30 * max(abs(fd), abs(grad))`.
Maximum absolute discrepancy was .51353. This deliberately loose finite-step
check is not high-precision derivative equivalence; no failed step was dropped
or tolerance tuned after measurement. Other contexts have exact parity and
finite gradients, but **no additional FD sampling** was performed there.

Two separate actual materialized BF16 probes quantified the difference from
their corresponding dynamic gate endpoint; they were not assumed equivalent:

| Anchor / selected target / absolute beta | Materialized minus dynamic EOS | Materialized minus dynamic audio KL |
| --- | ---: | ---: |
| Base / L2 Attention Q / .25 | -0.0880413 | -0.00039565 |
| RU / L1 Attention O / .75 | +0.00342941 | +0.0494919 |

Those numerical probes did not generate corrective free speech and do not
establish that a projected edit repairs early EOS while preserving stress.

## Accent inputs and remaining work

The [nine frozen counterfactual inputs](../cmp50hx-research/astra-stress-counterfactuals-20261202.json)
and [actual CPU tokenizer trace](astra-stress-tokenization-20261202.json)
retain unmarked/first-vowel/final-vowel variants with identical surrounding
contexts. All nine roundtrip exactly; six U+0301 marks follow the intended
vowel and appear as token53839. Atlas-final also changes neighboring
segmentation. The tokenizer load mirrors pinned Qwen's existing
`fix_mistral_regex=True`; no runtime flag was changed. Initial default-loader
scratch is superseded, not qualification evidence. Alternative marked
atlas/plachu stress intentionally conflicts with semantic context.
This excludes a misplaced mark in these inputs, **not** a model pronunciation
defect, data sparsity hypothesis or tokenization-mediated cause. Paired
counterfactual WAV generation remains **not_run**.

Next prepare a small frozen materialized-target experiment with unchanged,
matched-size random, norm-matched perturbation and natural-ending controls.
Retain an MLP comparator despite the Attention-priority hypothesis. Require
free speech and human listening before any correction claim. Projection/head
or rank16 QR/SVD follow only after causal support, not all196/dense search.
Subsequent GPU work needs a separate authorized resource window. D independent
seeds would require positive development listening, which this assessment did
not provide; do not run that expansion on the present evidence. Held-out remains sealed.
The larger review task is therefore **not complete**.

## Verification boundaries

Focused CPU tests rerun after postflight changes: nine campaign tests, five
auditor tests and ten gradient seam tests passed (24 total). Ruff and targeted
Pyright passed; eight canonical receipts validate, with all30 new-receipt
artifact sizes and SHA-256 bindings independently checked against local files.
The unchanged full-suite failure remains recorded in the protocol:
`test_registry_lock_file_is_reusable_after_owner_termination`, WinError32,
reproduced from old source in the same interpreter. No full local suite PASS
is claimed. Production worker/native code, pins, ABI, QTB and frozen R1 are
untouched. Restart lifecycle and release matrix were not run.
