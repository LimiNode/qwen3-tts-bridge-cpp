# Selective LoRA hybrids: CMP 50HX result

Status: mechanical experiment and short-case human listening complete. Both
hybrids have at least one listening failure. This is a
research result, not a corrected model or release acceptance. R1 remains
NO-GO.

The [canonical receipt](astra-lora-hybrids-cmp50hx-20261130.json) records exact
input/output identities, runtime and resource limits. The
[complete compact matrix](astra-lora-hybrids-measurements-20261130.json) includes
all eight free endpoints and sixteen forced endpoints, raw/effective EOS
probabilities and margins, plus same-length 3/2-frame decisions on each
history source. The raw per-decision arrays and codec histories remain local.

## Run

The frozen plan and runner were published at bridge commit
`47840992e27716a23227b09f2e9dc748dadc6d0a` before the authorized window. The
locked research interpreter passed CUDA preflight. One CMP 50HX model process
ran under the shared 30-minute supervisor; the two jobs returned zero after
597.297 seconds.

| Measurement | Result |
| --- | ---: |
| free trajectories | 8/8 |
| forced histories | 16/16 |
| peak VRAM | 6.79 GiB |
| peak process-tree RSS | 4.75 GiB |
| minimum Windows commit headroom | 50.1 GiB |
| resource stop | none |
| Base restored | exact |
| final Base repeat | exact |

The GPU window was 11:51:33.939854–12:01:31.236854 UTC. At postflight CMP 50HX
returned to 11 MiB and no experiment process remained. The 151-file payload
inventory is 6,436,054 bytes before the inventory file itself (includes CPU
verification logs and the unprocessed listening copies), well below 1 GiB.

## Mechanical observations

The selected groups were the seven LoRA projections in layers 0–2 (21 targets)
and layers 3–27 (175 targets). Both free hybrids were generated independently
of replay outcomes. Their complete frame counts were:

| State | «Нет.» | «Ладно.» |
| --- | ---: | ---: |
| Base | 11 | 12 |
| RU-stress | 3 | 2 |
| Hybrid A (late only) | 6 | 13 |
| Hybrid B (early only) | 9 | 2 |

On the complete saved RU histories, the final raw EOS probabilities were:

| State | «Нет.» after 3 RU frames | «Ладно.» after 2 RU frames |
| --- | ---: | ---: |
| Base | 0.00000143 | 0.00000428 |
| RU-stress | 0.999683 | 0.996885 |
| Hybrid A | 0.000939 | 0.013959 |
| Hybrid B | 0.615894 | 0.929076 |

These direct weight interventions show that restoring the early targets to
Base in otherwise full RU weights strongly reduces EOS preference at these
two fixed-history endpoints. Conversely, retaining only early RU targets
raises EOS preference relative to Base, without reproducing the full RU
probabilities exactly. They do not establish a universal cause, sufficient
conditions for audible speech or retention of learned stress. A longer free
trajectory does not mean the phrase was spoken correctly. Keep the outcomes
for the two phrases separate; this screen has one fixed seed per phrase.

The Base-history terminal rows also remain in the compact matrix. They are
natural Base ending contexts (11/12 frames), not the pathological RU ending
contexts (3/2 frames). Do not average those terminal probabilities as though
their histories or positions were matched.

## Verification and boundaries

The postflight CPU audit verified 138 artifact hash bindings, recomputed 194
raw/effective EOS rows from `scores.npz`, checked all 16 forced codec histories
and conditioning signatures, four exact self-history replays and the final
Base repeat. All eight resident weight-state checks recorded 480 exact
tensors: the appropriate 0/196/175/21 RU targets and unchanged Base remainder,
including all 284 non-target tensors.

Preparation tests: eight new hybrid contracts passed; 82 existing research
tests passed and one symlink-privilege test was skipped. The full Python suite
passed (623 tests discovered, eight skipped) after initializing the two pinned
Python submodules in the research worktree. Earlier incomplete-worktree test
failures are not model failures. Targeted Ruff/Pyright passed; the normal
Pyright configuration had zero errors and two existing fixture-name warnings.
No local C++ rebuild was needed; this change does not modify C++.

Quality review: the new runner owns only this frozen experiment's schedule,
weight-identity checks and evidence collection. It reuses the existing
selective merger, original generation/observer/replay path and supervisor;
there is no second inference loop, production configuration or new checkpoint.

## Human listening (2026-11-30)

The exact unprocessed free WAVs are in
[`listening-hybrids`](../../.tmp/base-acceptance/astra-lora-hybrids-cmp50hx-20261130/run-001/listening-hybrids)
with a byte/hash manifest. No fade, pause, normalization or forced-history
audio was used. The user identified defective tracks and explicitly reported
all others good. All source/copy hashes were rechecked before recording the
[per-file observations](astra-lora-hybrids-listening-20261130.json).

| Track | State / requested text | Human observation |
| --- | --- | --- |
| 01 | A / «Нет.» | Voice audible, very fast, slightly different from reference; sounds like «да нет» (uncertain perceived extra word) |
| 02 | A / «Ладно.» | Normal |
| 03 | B / «Нет.» | Normal |
| 04 | B / «Ладно.» | No voice |
| 05–06 | Base / both words | Normal |
| 07–08 | Full RU / both words | No voice |

Thus Hybrid A returns audible output on both cases, but not clean requested
speech on «Нет.». Hybrid B is normal on «Нет.» yet remains without voice on
«Ладно.». Neither hybrid passes both cases: 2/4 hybrid recordings were normal,
one had pace/voice defects and a possible extra word, one had no voice. Across
the eight generated recordings, four were normal, one defective, three had no
voice. These are subjective, case-scoped ratings, not independent replications.

For «Ладно.» alone, A normal / B no voice / full RU no voice / Base normal
supports investigating the early group in this exact seed/reference context.
For «Нет.», both hybrids are audible and only B is normal, so the same binary
explanation does not fit both phrases. A universal early-layer defect or a
completed correction is not established. The strong fixed-history EOS effect
does not guarantee natural-generation text or voice fidelity, as 01 shows.

Next recommendation: use A as a research candidate, not a replacement model;
freeze a development quality/reliability comparison and a phrase-specific
early Attention/MLP hypothesis with controls before another authorized GPU
window. Keep both short cases, stress contrasts, processor pronunciation,
short English, long endings and beta=.35 comparison distinct. Audibility is
now known; stress retention and broader reliability are still untested. The
frozen held-out corpus remains unused. No new GPU work was performed when
recording this listening result.

The frozen generation manifest and numerical measurements retain their
pre-listening `not_assessed` values for provenance. The canonical receipt and
per-file listening report own current human assessment.
