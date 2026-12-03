# Bounded weight experiment at global beta=.35

Status: CPU measurements published; GPU steps below are **not run** in the
CPU receipt. No new weight candidate, release or export. See the [actual
CPU results](../reports/astra-codebook-cpu-20261203.md) first.

1. **Qualify the objective.** Run the [frozen window 1 plan](astra-codebook-window1-plan-20261203.json)
   through `run-qwen-lora-hybrids.py`. Reuse the qualified loader,
   short corpus, sampler, all source identities, original ICL and exact
   restore checks. Base and β=.35 run freely as controls. Then score healthy
   short histories and the two human-confirmed marked stress teachers,
   holding the entire audio fixed while swapping just the mark. Report
   continuing-frame c0 NLL, residual NLL/conditional KL, end EOS and
   signed gradients. Do not select by EOS or frame count alone.
   The revised screen covers one attention output projection at **each of
   the 28 layers**, not all 196 individual matrices. This gives layer-wide
   coverage of a projection implicated by the earlier controlled edits,
   while sharing a forward across gate coordinates. Stress likelihoods
   cover the whole utterance; derivatives sample decisions 8, 5 and 2
   frames before the end of both word-final synthetic teachers. These
   positions do not establish phoneme boundaries. Inspect rank agreement
   across positions, as well as mean signed slopes. An exploratory finite
   difference is not a guarantee of ranking accuracy at every gate.
2. **Select a bounded correction.** Freeze the follow-up from the
   *completed*, hash-bound first campaign. Retain the single-gate screen
   for comparison, but also examine sparse signed combinations that can
   compensate one another within explicit speech and ending limits. Use
   both mark contrasts and regularize the size of the move around .35.
   Only a trade-off in a specific tensor warrants the 16-direction
   spectral fallback. The selection settings in the follow-up plan are
   frozen before materialization. No search of 3,136 directions.
3. **Test realized weights.** Compare the exact β=.35 anchor, the
   selected correction, its reverse, and a matched control. Compute
   finite changes from the actual BF16 weights: a dynamic slope need not
   survive rounding. For whole-matrix gates use
   `BF16(W_base.float() + (.35 + x_i) ΔW_i)`; for a spectral edit, add
   the signed combination of singular components to the unrounded .35
   merge before casting. All unselected weights stay at the anchor.
   Report positive wrong-minus-correct margins separately from mere
   improvements of negative margins. Generate *free* short/development
   WAVs. The two synthetic teachers are not independent human recordings;
   the additional teacher is development, not final held-out. No
   automatic listening verdict, checkpoint export, or release promotion.

At most three separately frozen windows of 1,800 s and at most 5,400 s
total; only CMP 50HX UUID `GPU-40361931-6cb5-ac58-a059-5ba3e70986fb`.
One model process; 18 GiB GPU, 24 GiB RSS, 1 GiB new artifacts/window,
2 GiB free disk, 8 GiB Windows commit headroom. The supervisor must cover
CUDA preflight and all model work in a window. A failed launch/guarded
attempt is not permission to add an extra window. Stop on failed identity,
alignment, parity, restore, nonfinite values, resource cap or deadline.

Research interpreter: `.tmp/source-lab-20261129/venv/Scripts/python.exe`
in the primary checkout. The prepared machine-local two-job supervisor plan
is `.tmp/base-acceptance/astra-codebooks-cmp50hx-20261203/window-plan-001.json`.
After authorization, create the **new** `run-001` output directory named
by the supervisor plan and start from the research worktree:

```powershell
& $researchPython -E -s scripts/run-source-lab-window.py --plan $windowPlan --seconds 1800
```

For replication on another machine, the supervisor JSON uses the previously
qualified `cuda-preflight` job followed by
`run-qwen-lora-hybrids.py --workspace ROOT --plan FROZEN_PLAN --output NEW_RUN/campaign`.
Never run the model job directly to bypass limits. To construct the next
frozen plan on CPU (stdout is JSON):

```powershell
& $researchPython -E -s scripts/qwen_codebook_candidate.py --workspace $primaryCheckout --window1 $window1Result
# Only after a completed spectral fallback:
& $researchPython -E -s scripts/qwen_codebook_candidate.py --workspace $primaryCheckout --window1 $window1Result --window2 $window2Result
```

If selection emits `stop_no_admission`, do not start a GPU job. Freeze any
nonempty next plan and budget before launching. End the branch when no
direction qualifies; a blocked release is a meaningful result.

### If the second window already materializes a sparse correction

The three windows are a ceiling, not a required number of runs. Compare
the proposed vector to its **observed** positive/reverse BF16 half-difference
on the *same* sampled decisions as the Jacobian. Compare signs on both
marked teachers; separately check the two full-utterance margins and short
continuation/ending costs. Random control is a comparator, not another
candidate. Do not select or refit on the additional development word or a
final held-out set.

- If the measured family of controls supports the correction, stop and give
  the reviewer paired free WAVs. An improvement from a negative to a less
  negative margin is not correct-mark preference.
- If an intended mark gain changes sign in the BF16 central comparison
  (both absolute effects at least 0.001 nat on the matched samples), the
  *same* signed vector applied dynamically in FP32 on the verified .35
  anchor can distinguish a local-linear prediction error from sensitivity
  to how the change is applied. Test no new coefficient: compare the two
  short histories and the two mark contrasts against no-op and reverse.
  Forward activations are still cast to the resident dtype. This test is
  diagnostic; it does not produce a deployable FP32 model.
- If sampled and full results disagree but there is no sign contradiction
  with BF16 on matched sampled positions, rounding is not diagnosed by that
  discrepancy. Report positional limitations and give the free WAVs before
  any new tuning. If a window is partial, do not claim a completed control.
