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
   The initial screen is 12 gates (O and gate projections at layers
   0/1/7/14/21/27), **not** all 196. Stress metrics cover full words;
   stress derivatives use one decision five frames from the end, not a
   verified phoneme boundary. An exploratory finite difference is not a
   guarantee of ranking accuracy at all gates.
2. **Select or stop.** Freeze the next plan against the *completed*
   window 1 receipt. Require a signed move to protect both short texts'
   coarse and residual NLL, pooled continuation, natural ending, and the
   wrong-minus-correct mark margin for each donor. Rank eligible moves by
   worst then mean normalized gain. If no scalar qualifies, test the 16
   singular directions of **one** matrix only if it exhibits a speech/mark
   trade-off. Stop if none warrants testing. No search of 3,136 directions.
3. **Test realized weights.** Only for an admitted scalar or direction:
   compare β=.35 no-op, +/− signed step and a same-tensor realized-norm
   random control. For one direction the proposed materialization is
   `BF16(W_base.float() + .35 ΔW + d σ_k u_k v_kᵀ)`, `d = ±.15`;
   for a whole projection use the scalar-gated ΔW instead. Every other
   weight retains its verified anchor. Generate *free* short and development
   WAVs and separately test the reserved development stress teacher.
   Advancement is not automatic. No final held-out or checkpoint export.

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
