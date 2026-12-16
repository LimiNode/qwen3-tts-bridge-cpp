# SSD preflight for adaptive global LoRA strength

Measured on the CMP 50HX workstation on 2026-12-06. E: had
21,976,752,128 free bytes immediately before cleanup and 21,981,679,616
after (20.472 GiB; observed gain 4,927,488 bytes). The 20 GiB workspace
target was already met. This is a storage check, not GPU authorization or
an acceptance receipt.

The read-only inventory counted logical lengths and separately deduplicated
files by volume and file ID (27 hardlink groups observed). It did not follow
reparse points; one junction under `.tmp/cmp50hx-fulltrace/checkpoints`
was skipped. Directory figures are approximate unique file sizes from the
scan, not predicted recoverable allocation. Free space above is the
volume measurement. The detailed machine-local inventory is retained at
`.tmp/adaptive-beta-storage-inventory.json`.

| Workspace area | Unique GiB, approx. | Contents |
|---|---:|---|
| `models/` | 41.12 | Portable model assets, including large Base and CF GGUF conversions |
| `.models/` | 37.77 | Historical sources, caches, verified shard sets; 43.91 GiB logical before deduplication |
| `.tmp/` | 22.72 | Acceptance payloads (8.51), alternatives environments (5.57), locked source lab (5.16), other local evidence |
| `.worktrees/` | 13.08 | Active and historical checkouts and ignored local payloads; 18.37 GiB logical before deduplication |
| `.git/` | 6.46 | Git metadata, objects, and linked worktree state |
| `docs/reports/` | 3.05 | Checked-in receipts and workstation evidence, including a large local Nsight trace |
| `.build/` | 1.88 | Configured builds, binaries and some manually prepared probes |
| `.venv-packaging/`, `.venv/` | 1.37, 0.09 | Local tooling |
| `dist/` | <0.01 | No substantive release payload in the primary checkout |

Removed only the ignored generated CMake configure trees
`.build/pr273-msvc-configure` and `.build/pr273-msvc-full-configure`:
318 generated files, 4,366,422 logical bytes. Both paths were checked for
tracked files, reparse points, and active builds before removal. They are
reproducible by configuring the original PR's source; no persistent build
or listening evidence was removed.

Nothing was moved or archived. Do not treat large same-named or hardlinked
files as disposable copies. Base/RU-stress/CF originals, adapter, codec and
tokenizer, active shards, the locked CUDA lab venv, reference WAV/transcript,
historical WAV/PCM/codebook/trajectory payloads and receipts, local source and
untracked changes, frozen packaging evidence, worktrees, training inputs,
and shared download caches were preserved. Other volumes had space, but
moving pinned paths is unnecessary at the observed free-space level.

## Follow-up after the interior comparison

The original 20.472 GiB observation is historical. After the
[.40/.45 window](astra-adaptive-beta-quality-interior-20261211.md), free
space on E: measured 2,829,778,944 bytes immediately before removing 14
obsolete CMake profiles and 4,840,222,720 bytes immediately afterwards.
These are volume snapshots, not a guarantee of available space for another
run. The profiles contained 3,933 generated files (2,003,924,003 logical
bytes). Their CMake cache paths matched, Git ignored them, and checks
found no tracked files, reparse points or active project builds there.

Two clean detached engine review worktrees were also removed with Git:
`review-engine51` at `541f1f702e725dc002e0e9ebf6f1460dca8c3100` and
`engine51-gpu-master` at `130cb99af9ae12d554962fd0920e08fb4268af01`.
Both commits remain on local branches. No model, acceptance payload,
release package, research environment or local source edit was removed.
Recheck disk and Windows commit independently before a new window.
