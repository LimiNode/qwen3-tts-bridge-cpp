# Native RU-stress b048: development only

**Frozen before native generation. Not a qualification result.** The source
pilot in [#345, window D](https://github.com/LimiNode/qwen3-tts-bridge-cpp/blob/f7e7d92436ab32f75f7bfed5e0eabc0520d7e530/docs/cmp50hx-research/astra-adaptive-beta-quality-contrast-20261227.md)
used in-memory BF16, five selected texts and ten cases. Its listening verdicts
do not qualify a serialized checkpoint, native Q8_0, another voice, or R1.
The control is the existing full-strength split **ru-stress**, not Base,
not the published oracle and not another experimental beta. No change to
the [R1 scope](../beta-release-scope.md), package profiles, held-out tests,
QTB, submodule pins, adapter runtime or product defaults. Release is blocked.

## Read-only preparation

The [conversion record](../reports/russian-stress-native-conversion.json)
pins Base and adapter. The monolith supported by the existing merger is
available on this machine: there is no need to reassemble the shards or
change a source pin. From the working tree, with a CPU-capable research
Python including PyTorch and safetensors:

```powershell
$inputs = @('--base-dir', $Base, '--lab-base-dir', $LabBase, '--adapter-dir', $Lora)
& $ResearchPython -B -I -X utf8 scripts/preflight-ru-stress-b048.py @inputs
if ($LASTEXITCODE) { throw 'Identity or BF16 parity failed' }
```

All variables denote explicit local paths. The script maps CPU tensors,
checks raw BF16 bytes, shapes and names across both layouts and reconstructs
one projection at a time. It does not generate audio or write a checkpoint.
For the source revision use Base `fd4b254389122332181a7c3db7f27e918eec64e3`; for the
adapter use `e644ae00257fdd4db0e51b11057370dff6be8bc2`. Adapter rank 16, alpha 32.
Do not pass 0.96 as the user-facing multiplier: that would apply the
adapter scale twice. Preserve the FP32 sequence, including separate multiplies:

```text
delta = (B.float() @ A.float()) * 2.0
target = (Base.float() + delta * 0.48).to(BF16)
```

The [preflight](../../scripts/preflight-ru-stress-b048.py) pins projections
of the [run-004 records](https://github.com/LimiNode/qwen3-tts-bridge-cpp/blob/f7e7d92436ab32f75f7bfed5e0eabc0520d7e530/docs/reports/astra-adaptive-beta-quality-cmp50hx-20261227-run-004.json).
For independent reproduction, hash canonical JSON (Python
`json.dumps(value, sort_keys=True, separators=(",", ":")).encode()`)
over the following objects:

| Archived object | Original file SHA-256 | Projection |
| --- | --- | --- |
| `base-identity.json` | `16b4867f5ca4092b61b4a58807852ad8adcdc406c833118a26c69de5f84fe9fe` | `tensors` and `auxiliary` separately |
| `results.json` | `afb9a5016908212acf9cad2f7e7a9f3d8a68a549e4aacd2cccd3f997519f38c3` | `adaptive_beta_quality.weights["0.48"].target_sha256` |

**Local CPU dry run, 2026-12-27**: PyTorch 2.10.0+cu128, CPU only, three
threads. All 480 BF16 tensors (15 shards) were byte-identical to the
pinned Base, including the 196 Talker targets and 284 other tensors. Nine
auxiliary files matched in both trees: five conversion inputs and four
speech-tokenizer files. The tenth lab entry is the independently pinned
shard index. All 196 recomputed target hashes matched D. The existing
full-strength checkpoint was rejected by the optional serialized-weight
check, starting with layer 0 down-projection. No weights saved, no native
inference and no transfer of listening evidence. This verifies preparation,
not an acceptance gate.

## Offline build after storage approval

Use a fresh, **non-existing** `$Candidate` under the approved model root and a
new, private `$Run` under `.tmp/base-acceptance/<run-id>/` for JSON/logs.
Reserve at least 16 GiB on the model volume for merged BF16 (~3.86 GB),
F32 GGUF (~7.72 GB), Q8_0 (~2.08 GB) and working space. Do not rely on
overwriting or deleting any prior profile. Existing research storage was
insufficient for this step. No output SHA, conversion or profile exists yet.

Use the engine from Bridge's own pin, **not** a performance research tip:
qwentts.cpp `130cb99af9ae12d554962fd0920e08fb4268af01`, GGML `c044c6f03892f9d5e98213b05f8afea1f8b0d3c9`.
Require clean pins. Resolve `$Engine` to that checkout and `$Quantize` to
its CPU Release quantizer built in the recorded MSVC environment. Record
SHA-256 of both tools, quantizer binary and dependencies, Python environment,
build flags, generated files and final pair. The Python converter reads
UTF-8 BPE files. Make each invocation fail closed on nonzero exit; never use
the converter's directory scan, which skips an existing output.

```powershell
if (Test-Path -LiteralPath $Candidate) { throw 'Use an unused profile directory' }
$Merged = Join-Path $Candidate 'merged'
$F32 = Join-Path $Candidate 'ru-stress-b048-F32.gguf'
$Q8 = Join-Path $Candidate 'ru-stress-b048-Q8_0.gguf'
& $ResearchPython -I -B -X utf8 scripts/merge-russian-stress-lora.py `
  --base-dir $Base --adapter-dir $Lora --adapter-strength 0.48 `
  --output-dir $Merged --receipt (Join-Path $Run 'merge.json')
if ($LASTEXITCODE) { throw 'Merge failed' }
& $ResearchPython -I -B -X utf8 scripts/preflight-ru-stress-b048.py @inputs --merged-dir $Merged
if ($LASTEXITCODE) { throw 'Serialized weights disagree' }
& $ConverterPython -I -B -X utf8 -c "import runpy,sys,pathlib as p; convert=runpy.run_path(sys.argv[1])['convert_talker_base']; sys.exit(convert(p.Path(sys.argv[2]), p.Path(sys.argv[3]), '1.7B'))" `
  (Join-Path $Engine 'convert.py') $Merged $F32
if ($LASTEXITCODE) { throw 'Conversion failed' }
& $Quantize $F32 $Q8 Q8_0
if ($LASTEXITCODE) { throw 'Quantization failed' }
Get-FileHash -LiteralPath $F32,$Q8 -Algorithm SHA256
```

Freeze the generated hashes before inference; verify the Talker tensor
inventory, tokenizer metadata, expected quantization mix, codec and loader
pair. Use a separate machine-local profile with explicit U+0301 rendering
and fresh model-bound conditioning. Do not use any existing prepared
`.spk`/`.rvq` sidecars. Do not download files or publish artifacts. Creating a
model is a separate storage operation, not part of a 1 GiB results budget.

## Paired development comparison (not run)

Freeze [the manifest](../acceptance/native-ru-stress-b048-development.json)
before any synthesis. Canonical JSON SHA-256 (same rule as above):
`b87c9b19a4bcd390742b3d2f48d5c669cb099703d1b23cbd3cc414fb95052f80`. Keep it outside the package.
For each of the 12 development texts use both seeds
in manifest order, one row per seed, per model: 24 new WAVs per profile,
48 total. Use the same source-text bytes for both arms. Distinct combining
stress positions define distinct inputs: the only intended text difference
in each minimal pair is U+0301 placement. Compare both profiles on all texts,
including the English diagnostics; do not infer English support from EOS.
Check that пи́ли (drank) contrasts with пили́ (saw, imperative), and бе́лки
(squirrels) with белки́ (proteins). These four explicit contrasts are required,
not optional style preferences. Reject the candidate for a wrong target stress
on either seed. Do not count regression rows toward the 24.

The non-overlap scan covered 24 tracked JSON documents in
`docs/cmp50hx-research/` at #345 `f7e7d92436ab32f75f7bfed5e0eabc0520d7e530`,
plus the [R1 post-merge corpus](https://github.com/LimiNode/qwen3-tts-bridge-cpp/blob/4dc9c38e24fdf0d65cbb0860042854b7670309b0/docs/acceptance/native-r1-aa2770ec-corpus.json).
There was no exact text collision after NFC, case-folding and whitespace
collapse, and no isolated decimal occurrence of either new seed in those
files. This is bounded to that inventory, not the entire training history.
E, replay and the final held-out protocol remain frozen and unexecuted.

Known regressions have their own seed lists. The lab seed 83 on **Да.** is
a probe, not the same RNG stream across engines. Repeat the historical
raw abbreviations at 2/4/14/21/31, watching for three-frame speech; check
each stressed final consonant, elongated vowel and the workshop stress
with and without U+0301. Seed 83 for the English dates and workshop
probes is a new fixed control: the historical launcher had no recorded
seed. Keep the historical Base dates cap as a separate Base gate, not evidence
for either RU profile. There are 17 regression rows per profile. Run paired
diagnostic checks on mismatches separately; do not silently count them
as independent new recordings.

Use one native process at a time, identical worker/runtime/DLL hashes, GPU,
codec, voice, sampler, frontend and request order in each arm. Keep a 2,048
frame cap as the product default; cap the five seeded raw abbreviations at
256 for discovery parity. Keep previous unseeded cases diagnostic.
For each text record the original/input UTF-8 bytes and full effective text
after preparation, warning list and SHA-256 of both; compare before audio.
For development use pinned tts-front with explicit stress; for raw regressions
bypass normalization; preserve combining marks for all explicit cases. Include
the product-path English numbers case and the historical raw replay separately.
Block comparison if the frontend changes a specified stress or already
supplies a grammatical error; preserve that as a frontend finding.

Use the original aligned ICL WAV and transcript pinned in the manifest in both
arms. The transcript ends in LF **without** a final full stop. The historical
native registry uses the same WAV but ends in a period: do not silently reuse
that text. Prepare an isolated WAV-only registry with
`preserve_reference_text_whitespace=true` or record a conditioning mismatch.
Record the actual prompt and prepared-reference hashes separately per GGUF.

Randomize opaque listening IDs independently of synthesis seeds and escrow
the key until every row is rated. Keep byte-identical WAVs; bind raw PCM,
all 16 codebooks where available, WAV, seed, EOS reason, PCM length, cold/warm
latency and runtime logs to each row. Record silence, missed words, shortened
endings, pronunciation, identity and level separately. Missing or partial
speech, wrong voice and hangs block advancement even at natural EOS. A retry
cannot replace a failed take. Score blind ties and uncertainty as such. Keep
persistent A→B→A phrase-history and fresh-restart repeats separately from the
24-pair estimate. For discordances run the matched unquantized native F32
controls separately before attributing anything to Q8; do not compare a
different sampler as if quantization were the only variable.

No GPU is scheduled. Separate explicit windows are required; preserve the
existing CMP-only, one-process, timeout, VRAM, disk and Windows commit gates.
Only CMP 50HX, one worker, ≤30 minutes including preflight, ≤18 GiB GPU,
≤1 GiB results, ≥3 GiB disk before launch and ≥2 GiB during, ≥40 GiB Windows
commit headroom at admission and ≥8 GiB during. No RTX 4090 in these windows.
If a matrix does not fit, split by predeclared groups, retain partial evidence,
and do not release an incomplete blind packet. Qualify listening on exact WAV
hashes, then rerun the independent frozen R1 gates. A different scope requires
an explicit release decision; no fallback to Base or change to #342 here.
