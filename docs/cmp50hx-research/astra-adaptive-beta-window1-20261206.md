# Adaptive global LoRA strength: window 1 stopped at the Windows commit guard

The approved 30-minute CMP 50HX window stopped after **299.2 s** on
2026-12-06. CUDA preflight passed. The runner verified all 480 resident Base
tensors and exactly repeated the historical Base trajectory before changing
weights. It verified the 196 effective BF16 LoRA targets at β=0.35.

The supervisor stopped the process when system-wide Windows commit headroom
fell to **8,540,418,048 bytes (7.95 GiB)**, below the agreed 8 GiB reserve by
49,516,544 bytes (47.2 MiB). Peak GPU use was 6.81 GiB and runner RSS was
4.75 GiB; neither was the stop reason. Initial system commit headroom was
33.06 GiB; the observed system-wide drop does not identify which process or
allocation accounted for it. No hardware or memory limit was relaxed.

Seven β=0.35 short trajectories were completed and journaled. Each had
verified 16-codebook histories, ordinary EOS and no mechanical screen flag.
The seven trace files and all 21 trace-bound payloads (WAV, codes and
scores) were rehashed after termination.
The eighth case (English, seed 65) had no completed trajectory. The table
reports observations, not speech, stress or voice ratings.

| Case | Seed | Complete frames |
|---|---:|---:|
| «Да.» | 64 | 16 |
| «Нет.» | 64 | 14 |
| «Ладно.» | 64 | 16 |
| “All right.” | 64 | 17 |
| «Ладно.» | 2027 | 13 |
| «Да.» | 72 | 11 |
| «Нет.» | 72 | 8 |

The final in-process Base restore and historical repeat did not produce
evidence: process termination released the model, which is not a verified
restore. The outer campaign result remains `running` on disk; the final
supervisor record is authoritative for the interrupted run. Retain the seven
WAVs, compact codec histories, logits and traces as partial evidence. No
matched packet was created. Human listening is not assessed; no coarse
point qualified, β=0.40/0.45/0.50 were never attempted, and there is no
boundary result or development audio from this window.

The local run is under
`.tmp/base-acceptance/astra-adaptive-beta-cmp50hx-20261206/run-001/`.
See the [canonical receipt](../reports/astra-adaptive-beta-cmp50hx-20261206-run-001.json)
for exact artifact bindings and the separate mechanical, listening and release
dispositions.
The engine code executed at `a616276319a56719351e3bc9b532987e043481c5`.
A separate Git checkout fix pins the frozen corpus and plan to LF across
Windows checkouts; it does not change model or experiment logic.

Before a new window, account for the observed host-wide commit swing, use
a larger *starting* reserve (the 8 GiB runtime guard remains unchanged),
and confirm explicit authorization. Use a fresh run directory and exact
Base qualification. These partial rows do not supply a prior point status
to the search. No training, held-out tests, model export, production
changes or R1 promotion.
