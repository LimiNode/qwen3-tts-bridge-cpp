# First GPU window: a sparse fit around global β=.35

The [canonical receipt](astra-codebook-fit-cmp50hx-20261203.json) binds the
weights, inputs and four free controls. The [numerical table](astra-codebook-fit-cmp50hx-20261203-measurements.json)
contains all 28 × 10 signed derivatives, the gate shortlist, candidate vector
and independently reconstructed linear changes. This window measured the
derivatives; it **did not test the proposed finite change**.

On frozen teacher histories, one gate controlled the additional dynamic LoRA
delta on the attention output projection of each Talker layer. This samples 28
of 196 matrices, not whole layers. The two stress teachers are previously
listener-assessed synthetic β=.35 samples, not independent human recordings.
On each exact 16-book history the competing text changes only the stress mark.
Positive margin means the intended mark better explains this fixed audio.
The selection margin is c0 audio NLL plus 0.3 times the mean of the 15 residual
NLLs (wrong minus correct); continuation and terminal EOS are separate terms.

| Fixed teacher | Full β=.35 margin (nats) | Three-position margin | Predicted change there | Pairwise signed rank correlations |
|---|---:|---:|---:|---|
| му́ка, 30 frames | +0.06999 | +0.30759 | +0.00564 | −0.377, +0.030, −0.062 |
| мука́, 28 frames | +0.11646 | +0.04588 | +0.00162 | −0.429, −0.539, +0.233 |

Positions are 8, 5 and 2 frames before the end, not phoneme-aligned. Each
sampled average predicts improvement, but **one position per teacher predicts
a loss**. Rankings do not consistently agree across positions. A single
dynamic finite-difference check on O1 for first-frame residual NLL on «Нет.»
gave +0.02038 per gate unit versus autograd +0.01309 (step ±.25); this checks
one direction only, not the numerical fidelity of BF16 weight edits.

No signed single gate satisfied the strict ten-axis screen. The bounded
optimizer evaluated 48,736 sparse combinations on 16 shortlisted gates,
4,831 feasible. Relative to β=.35, its best local prediction adds +.05, +.10,
+.10 to O in layers 0, 1, 2 (effective strengths .40, .45, .45). The largest
predicted protected loss is +0.01111 nats in «Ладно.» c0 NLL vs the 0.015
limit; predicted terminal EOS NLL decreases by 0.00642/0.00967 for
«Нет.»/«Ладно.». This is a trade-off, not a simultaneous strict improvement.

The free controls (all **not assessed** for speech quality) emitted
11/12 frames on Base and 14/13 at β=.35 for «Нет.»/«Ладно.» respectively;
all four sampled EOS 2150. Neither forced histories nor free-control
durations establish intelligibility, natural-sounding endings or voice
identity. After the run, all 196 target and 284 non-target tensors matched
Base, and the fresh Base «Нет.» trajectory matched the original.

The [frozen protocol](../cmp50hx-research/astra-codebook-window1-plan-20261203.json)
ran under the existing supervisor on CMP 50HX only, in 755.594 s including
CUDA preflight. Peak GPU use 8,340,373,504 bytes; peak process RSS 5,330,800,640
bytes; minimum Windows commit headroom 25,851,904,000 bytes. Both jobs exited
0 without a guard stop. Limits were 1,800 s, one model, 18 GiB GPU,
24 GiB RSS, 8 GiB commit headroom, 1 GiB output and 2 GiB free disk.
The postflight bound 13 traces, 52 payloads and recomputed 236 raw EOS rows.

The machine-local two-job supervisor plan, runtime probe and its original
results are bound in the receipt. The original run used
`run-source-lab-window.py --plan <window-plan-001.json> --seconds 1800`;
do not rerun it into the preserved destination. To reproduce the CPU summary
from the research worktree using the pinned research interpreter:

```powershell
$primary = (Resolve-Path ../..).Path
$py = Join-Path $primary '.tmp/source-lab-20261129/venv/Scripts/python.exe'
$campaign = Join-Path $primary '.tmp/base-acceptance/astra-codebooks-cmp50hx-20261203/run-001/campaign'
$env:CUDA_VISIBLE_DEVICES = '-1'
& $py -E -s scripts/summarize-qwen-codebook-fit.py (Join-Path $campaign 'results.json')
```

The optimization does not imply acceptance of a model, and no new weights were
exported. R1 remains **NO-GO**.
