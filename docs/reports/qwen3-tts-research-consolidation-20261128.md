# Qwen3-TTS research consolidation

Date: 2026-11-28  
Status: active research; this document does not change production defaults,
ABI 6, QTB, model pins, or the frozen R1 package.

## Scope and evidence status

This note consolidates the CMP 50HX phase-2 evidence and the human listening
assessment supplied on 2026-11-28. The layers are kept separate:

1. mechanical execution and code/PCM checks;
2. semantic listening of the named WAV files;
3. release disposition.

The phase-2 source identities remain the Engine #53 and Engine #51 research
candidates (`3a896743ada11cba6bfa7e6fd69c06ec39a10283` and
`541f1f702e725dc002e0e9ebf6f1460dca8c3100`). They are not production pins.
The bridge research heads are `77f625561d40ac575fc075d91826adfa8b9cb06b`
and `ce6b0f30b12dd6b802f19dad5a2d259c6a9005b`, both draft stacked PRs.

The raw WAV, model files, tensor dumps and runner logs remain in ignored
`.tmp/` payloads. This tracked note records their paths and semantic outcome,
not a portable audio package.

## Measurement lineage

The evidence has two non-interchangeable lineages. Historical Python/Faster
and Faster E8/W33 measurements describe the persistent Python worker and its
conditioning/streaming path. The later native direct-engine measurements
describe qwentts.cpp/GGUF or direct codec probes. A timing or quality result
from one lineage is not a result for the other, and neither lineage transfers
automatically between CMP 50HX and RTX 4090. Receipts therefore name the
backend, engine revision, model hashes and surface under test; this note does
not merge the numbers into one aggregate benchmark.

The same separation applies to voice quality: original aligned ICL cloning and
normative U+0301 stress contrasts are required for the quality-cloning profile.
The rejected experimental full-text ICL input geometry is not a requirement.
Short references remain opt-in latency diagnostics and require their own
voice-identity check.

## Corrected phase-2 listening result

The exact listening set was `.tmp/listening-pending-20261128/`. The following
results supersede the earlier `human_listening: not_run` handoff; earlier
negative results are preserved.

| Set | Mechanical result | Listening result | Observed semantic result |
| --- | --- | --- | --- |
| A — EOS and first frames | pass | fail | Base controls are normal, but the startup candidate speaks `All right` in the wrong voice and the CF candidate ends at `проце` in `процессор`. |
| B — terminal decoder | pass | partial | All three CF18 variants end at `проце`; all three RU06 variants are normal. Full terminal decoding does not recover the missing phoneme. |
| C — voice stability | pass | partial | The short RU case changes voice in the second half; the remaining tested short/medium/original cases are stable. |
| F — Engine #51 batch | fail | fail | Six WAVs are clean; F07 (`n3-en-short-seed-5204`) reaches `MAX_TOKENS` without natural EOS or audible voice. |
| EOS-hold | pass | partial | Base short/long controls are normal. RU/RU-CF short controls remain non-speech; long controls are mostly complete, with a small abrupt-tail defect in two CF cases. |

Consequently, a mechanical completion result is not a speech-quality pass;
F07 is explicitly a natural-EOS failure, not an early-EOS case.
The canonical structured receipt records the semantic failure and keeps the
release disposition blocked:
[`native-eos-phase2-listening-cmp50hx-20261128.json`](native-eos-phase2-listening-cmp50hx-20261128.json).

The separate ESpeech alternative-model smoke is not part of that native Qwen
receipt: execution completed, but listening failed (`ru-yes` normal,
`ru-ladno` silent, `ru-medium` missing the final `а`, `ru-long` complete but
too fast). No ESpeech result is transferred to a Qwen backend or release gate.

### F07 technical audit

The saved F07 records already provide a useful negative-control comparison;
no new GPU run is needed to identify the first boundary. Solo and N=3 both
produce 256 frames, 491,520 samples, `finish_reason: 2` and zero buffered
samples, then retire normally. The first code difference is at frame 125,
codebook 0 (`solo=1318`, `N=3=668`). Thus the batch path does have a numerical
divergence after lane compaction, but the semantic failure is not caused only
by batching: the matched solo artifact is also silent and hits the same
256-frame limit. A merge decision for Engine #51 therefore remains separate
from this model-quality failure; the next useful check is a clean-process
repeat only if a maintainer needs reproducibility evidence.

## Repository and publication state (checked 2026-11-29)

- Bridge #336 is merged; `main` is
  `cf487b693f1e34d3e3e2139cd0f2874b1ab242f8`. The earlier direct ledger push
  at `2d6de73a` is historical; further publication uses PRs, not direct pushes.
- Bridge #337 (`9bdb71da` before this corrective update) is a draft follow-up.
  The older #335 (`77f62556`) and #334 (`ce6b0f30`) research candidates are
  historical lineages, not production pins or newly accepted quality evidence.
- Engine #51 is merged at `91052c1ac79790532fb591da51a08bc78a2eb51a`.
  The phase-2 receipt still identifies the actual tested `541f1f70` candidate;
  it is not rewritten as a test of the merge commit.
- Engine #53 remains a draft. The review correctly found that EOS-hold commit
  `1f7f799e84ce48eb120e76bb470e8d251e985341` was local only (HTTP 422,
  remote at `3a896743`). It was subsequently pushed on 2026-11-29;
  the GitHub commit API now resolves that exact SHA and
  `research/eos-logit-control` points to it. Publication is not qualification
  or promotion; the negative listening outcomes remain unchanged.
- The bridge engine pin is unchanged. Research worktrees and local runners
  are not automatically equivalent to the pinned production baseline.

## Durable conclusions

1. Prefill is the dominant warm TTFA component in the native traces (about
   153 ms of about 179 ms for the measured 236-context case). Shortening the
   reference can lower first-PCM latency (about 83 ms versus about 178 ms in
   one matrix), but it is an opt-in latency/voice-identity trade-off, not a
   safe default.
2. Early EOS is reproduced in the original PyTorch path and is not explained
   by terminal WAV flushing alone. `eos-hold`, temperature changes and terminal
   decoder variants do not provide a general fix for the short RU/RU-CF cases.
3. Buffered retry/rollback can recover individual failures only before the
   first irreversible PCM publication. It is a recovery policy with added
   latency, not a model correction.
4. Existing fade/smoothing is appropriate for a sharp but complete tail. It
   cannot recreate a missing phoneme; CF18 is the negative control.
5. Base is more stable on the tested short responses than RU-stress/RU-CF, but
   Base is not a replacement for the required model/profile behaviour of
   controlled Russian stress. For clone-quality acceptance, original aligned
   ICL cloning and normative U+0301 stress contrasts remain mandatory;
   short-reference latency runs are opt-in diagnostics and cannot promote a
   profile. The old RU-stress
   acceptance receipt remains historical evidence and is not silently rewritten.
6. Prefix-KV reuse produced a latency gain but failed numerical/audio parity;
   production reuse remains prohibited. ESpeech did not pass the smoke gate.
   MOSS-TTS is still `not_run`.

## Next decision-oriented work

### P0 — finish evidence before new inference

- Keep the corrected receipt and phase-2 listening table indexed.
- The saved matched solo/N=3 audit above separates F07's model-quality failure
  from batching. Engine #51 has since merged; its merge does not turn F07 into
  a quality pass or promote the bridge engine pin.
- The CPU-only fade check is now complete on the saved CF baseline, CF
  `eos-hold-2` and CF18 terminal WAVs. With the current 15 ms fade and 85 ms
  completion silence, all three preserve the emitted prefix byte-for-byte,
  keep a contiguous sample timeline and append exactly 2,040 zero frames at
  24 kHz. CF18 remains a negative semantic control: the postprocessor only
  changes the tail and cannot recreate its missing phoneme. The temporary
  probe and its command are not part of the public API or production path;
  the existing `audio_post_processor_test` and
  `qwen_tts_save_wav_callbacks_test` also passed.

### P0 — model-level hypothesis

The one-seed LoRA sensitivity pilot is mechanically complete and partially
assessed by the user. Its 30-file table records 13 explicit failures and 17
`not_assessed` outputs; omission from a negative listening list is not a pass.
No global LoRA strength is selected. The existing merger uses rank 16 and
alpha 32, so the research equation is

\[
W_{merged}=W_{base}+\beta\frac{\alpha}{r}BA,
\qquad \beta\in\{0,0.25,0.5,0.75,1\}.
\]

Correct source-level EOS diagnostics before further model hypotheses; do not
mass-convert GGUF.
Keep reference, ICL, temperature, sampler and seed fixed. A candidate is useful
only if it improves complete speech on held-out phrases while preserving the
normative stress contrasts (`за́мок/замо́к`, `му́ка/мука́`,
`докуме́нты/до́кументы`) and voice identity. Lower EOS probability by itself
is not a success criterion.

### P1/P2 — bounded follow-up

- Compare natural reference fragments of equal length (8–12 s) to separate
  reference duration from phonetic content.
- Repeat only the three promising temperature settings on fixed new seeds;
  close the direction if no stable advantage appears.
- Keep MOSS-TTS as a separate alternative-model study. Do not continue ESpeech
  integration based on this smoke result.
- Qualify pre-commit retry by recovery rate, false intervention rate, useful
  PCM latency, cancellation and deadline behaviour.

No new broad EOS penalty/hold, full-text ICL or prefix-KV matrix is justified
without a new discriminating hypothesis.

## Corrective follow-up (2026-11-29)

Bridge #336 is merged at `cf487b693f1e34d3e3e2139cd0f2874b1ab242f8`; the
corrective merger tests and receipt changes are therefore part of `main`.
Engine #51 is merged in `qwentts.cpp` at `91052c1ac79790532fb591da51a08bc78a2eb51a`.
The bridge engine pin remains unchanged by design; pin promotion is a separate
compatibility decision.

The EOS-hold publication claim was incorrect; see the checked remote state
above. The local commit and its tests remain research-only, not a production
engine pin.

The initial monolithic β=`0.25` load did fail with Windows `OSError 1455`
(paging-file/commit pressure). That failed attempt is preserved, but its
resource-blocked status is superseded by a mechanically complete 30-generation
pilot using sharded checkpoints and bounded endpoint loader flags. The
[tracked pilot report](qwen3-tts-lora-sensitivity-cmp50hx-20261129.json)
records five β values, six texts, seed 64, one reference and the exact listening
artifacts. The user reported nine outputs without speech, two voice changes
and two stress/pronunciation failures. The remaining 17 outputs have no
explicit positive verdict and remain `not_assessed`.

An important diagnostic defect invalidates the pilot's historical
`first_codebook_eos: false` field as stop evidence: its runner inspected codes
after Qwen had already removed EOS. The historical values remain in the report,
but the actual stop reason is unknown for those runs. Neither frame count nor
RMS repairs that omission. Stage-1 instrumentation must observe raw Talker
logits, masks, the effective sampling distribution and the selected token
before trimming. This correction does not invalidate the WAV listening reports.

Whole-checkpoint tensor identity after sharding and equivalence of the two
loader-flag sets are separate verification gates, not established by the
successful load alone. A reproducible isolated source laboratory is the next
bounded preparation task, not a rerun of all 30 beta cases.

The current CPU-only fade probe was rerun against the saved baseline and CF18
terminal WAVs. At 24 kHz with a 15 ms fade and 85 ms completion silence it
reported `prefix_equal=1`, contiguous timeline, and 2,040 zero silence frames
for each checked file. The CF18 recording remains a negative semantic control:
the postprocessor can smooth a sharp complete tail, but cannot recreate a
missing phoneme. The command and input paths remain local under `.tmp/`; no
new model generation was needed.

The detailed RU06 listening record is: `04-ru06-retained.wav`,
`05-ru06-full.wav` and `06-ru06-t1.wav` were all reported normal, while the
three CF18 variants ended at `проце`. The earlier listening note also marked
the RU06 group as normal; that earlier note is retained as historical
evidence, not silently replaced by the later terminal-decoder observation.

MOSS-TTS is documented separately in
[`moss-tts-alternatives-20261129.md`](moss-tts-alternatives-20261129.md). The
bounded next step is a pinned CPU/ONNX smoke of MOSS-TTS-Nano. No MOSS
dependency, model, production backend or acceptance claim is added here.
