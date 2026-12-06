# Adaptive global LoRA strength: first CMP 50HX window

Research only. The [frozen protocol](astra-adaptive-beta-window1-plan-20261206.json)
and [case manifest](astra-adaptive-beta-cases-20261206.json) specify an
experiment, not a result or GPU authorization. Run only after the workspace
cleanup gate and separate user authorization for one new 30-minute window.
Leave corrective LoRA (#342), native/production pins, ABI, QTB, R1, final
held-out inputs and model files untouched. No checkpoint export, merge or
training. R1 remains **NO-GO**.

The [SSD preflight](astra-adaptive-beta-storage-20261206.md) records
the cleanup scope and measured free space. Selected and Reverse did not
give a joint listening benefit on their tested clips: Reverse made the
muted ка clearer in one pair, but altered prosody or pronunciation in
others. The experiments neither establish .35 as optimal nor exhaust
spectral and other selective edits on the real model. Corrective training
remains an option, not an established requirement.

[Window 1 result](astra-adaptive-beta-window1-20261206.md): the Windows
commit guard stopped the run before the first point completed. This
protocol remains the basis for a separately approved continuation.

## What this window can establish

- **A — coarse screen:** independently test .35, .40, .45 and .50 in the
  same eight short cases. Retain the historically useful seed 64 on all
  four replies, the early failure context for Ладно. seed 2027, and other
  known seed 72/65 cases. The actual EOS choice, completed audio-codebook
  frames and waveform are distinct records. Ordinary EOS is desirable.
  Silence-like/short outputs or a generation cap are diagnostic warnings;
  no automatic metric establishes that a word was spoken.
- **B — refinements:** use observed adjacent clear/suspect results in either
  order, first on the .01 grid and then .005 or .0025 in the applicable
  tighter bracket. A recovery at higher β need not imply intervening points
  also recover; probe an upper interval when supported and budgeted. No
  binary search, interpolation across an incomplete point, or claim about
  an unmeasured threshold. At most seven total screen points, including
  coarse. A .005 or .0025 resolution is possible, not promised.
- **C — development listening:** budget permitting, generate the short and
  stress/voice/tail cases at .35 and up to two provisional alternatives
  (three strengths total). Review the full phrase, stress, phonemes,
  prosody, last syllable, sustained voice and ending. Normative Russian
  stress is **проце́ссор**; the preserved long sentence deliberately leaves
  the word unmarked. A larger screened β does not outrank a smaller β
  that listeners find better. Validate any chosen candidate on additional
  development seeds/text before selection, in a separately authorized
  window if needed; still do not use final held-out data.

Use the [historical seed-64 pilot](../reports/qwen3-tts-lora-strength-pilot-cmp50hx-20261130.json)
as a source of risk cases, not this window's measurements: β=.50/Да. had
four complete frames followed by EOS but no audible speech. In the
[earlier .00–1.00 matrix](../reports/qwen3-tts-lora-sensitivity-cmp50hx-20261129.json)
the older stop-token diagnostic was invalid; clip-local listening findings
remain useful, but do not assign EOS from its stop field. The
[independent .35 archive](../reports/qwen3-tts-lora-beta035-independent-cmp50hx-20261130.json),
[refinement](../reports/astra-lora-refinement-cmp50hx-20261201.json) and
[W2](../reports/astra-codebook-materialized-cmp50hx-20261203.json) preserve
matching cases, including byte-identical му́ка/seed72 WAV observations
with different listening emphasis. The
[CPU final-syllable study](../reports/astra-final-syllable-cpu-20261203.md)
did not establish an omitted ка, early EOS or an additional decoder-wrapper
end crop. This window regenerates its .35 controls; archived cases may only
be reused in a later plan with qualified model/runtime, sampler, text,
reference, prefill and artifact identities. Never transfer a listening
verdict to different WAV bytes.

## Launch and review

From the adaptive research worktree, use the existing locked interpreter:

```powershell
$workspace = (Resolve-Path ../..).Path
$researchPython = Join-Path $workspace '.tmp/source-lab-20261129/venv/Scripts/python.exe'
$windowPlan = Join-Path $workspace '.tmp/base-acceptance/astra-adaptive-beta-cmp50hx-20261206/window-plan-001.json'
& $researchPython -E -s scripts/run-source-lab-window.py --plan $windowPlan --seconds 1800
```

The local supervisor plan names the fresh existing `run-001` directory,
CMP 50HX UUID `GPU-40361931-6cb5-ac58-a059-5ba3e70986fb`, and the two
sequential jobs: locked CUDA preflight, then
`run-qwen-lora-hybrids.py --workspace ROOT --plan FROZEN_PLAN --output NEW_RUN/campaign`.
Do not invoke the model job directly. Maintain one resident model, 18 GiB
VRAM, 24 GiB RSS, at least 8 GiB Windows commit headroom and 2 GiB free disk,
and at most 1 GiB new artifacts. The supervisor covers both jobs in its
30-minute hard limit. Model-side soft stop is 1,500 s from campaign start to
leave time for restoration and the final Base control. The plan's 145 s
screen and 255 s quality admission reserves are estimates, not measured run
times or an extension of the hard deadline.

Record case-level status and hashes as the runner progresses. Preserve
negative, partial and guarded results, but do not treat them as complete.
Verify immutable Base identity and the final repeated Base trajectory.
Only after qualifying restoration, use the separate CPU packer:

```powershell
$runRoot = Join-Path $workspace '.tmp/base-acceptance/astra-adaptive-beta-cmp50hx-20261206/run-001'
& $researchPython -E -s scripts/pack-qwen-adaptive-beta.py --workspace $workspace `
  --results "$runRoot/campaign/results.json" --output "$runRoot/listening-blind"
```

Share the listening folder with the reference, neutral track numbers and
expected text. Keep the β key outside it until feedback is recorded. Copies
are byte-identical; no fade, trim, normalization or repaired silence. The
packer prefers actual quality pairs, falling back to short pairs if
necessary. When the main packet contains quality pairs, use a separate
output directory with `--phase screen` to audition the short-screen negatives.
Verify that each paired row has the same prefill and seed, and
track separately mechanical checks, exact-file human listening and the
blocked release disposition in the acceptance receipt.
