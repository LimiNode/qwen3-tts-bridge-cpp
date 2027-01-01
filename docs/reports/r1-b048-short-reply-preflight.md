# R1 beta 0.48: offline identity gate and short replies

The local developer preflight verified files only. It did not load a model,
start a worker, use CUDA, download assets, play audio, or change the package
example or the user's configuration. Speech, playback and release acceptance
remain **not run; R1 NO-GO**.

## What was checked

The existing runtime package at Bridge `cbe59dabc253707d7b1aea81cc5bb8c5766786d7`
has release-manifest SHA-256
`4b9c9f4cebf9568d6fb37dd649d6d3eef4439ce63645b10ed0a15052a7ee8a09`.
Its source pins are qwentts.cpp `130cb99af9ae12d554962fd0920e08fb4268af01`
(CUDA x64, ABI 6) and frontend `64f73182d26de60af6c082724b1b199eb7310620`.
The frontend ID is a gitlink read at the declared package revision, not a
binary's self-reported version. This is a byte-identity and source-record
check, not a reproducible-build proof.

The dry run and read-only recheck passed for this package, the candidate Q8_0
Talker, the shared codec, and the original aligned ICL WAV and transcript.
The [development plan](../acceptance/native-ru-stress-b048-development.json)
pins the reference WAV and exact UTF-8 bytes; the 308-byte transcript ends
with LF, not CRLF or a replacement period. The writer emits exactly one
profile `ru-stress-b048` and one registry voice `b048_aligned_icl` with
`preserve_reference_text_whitespace=true` and `x_vector_only=false`.
It does not set a default profile, enable persisted native sidecars, or add
a download URL. Private registry contents stay in ignored local data.

Local binding record:
`.tmp/base-acceptance/r1-b048-offline-20270101-001/preflight.json`
(4159 bytes, SHA-256
`e45ad5a187353aa6a59c1270abd7c80f88ef4ef5befddab82efcbb29f7c2e9eb`).
This runtime is distinct from historical worker `aa2770ec` and the archived
SDK built at `01aa7e53`. Do not reuse the dry run in place of preflight on
the final SDK/runtime pair.

## Reproduce the offline check

From the Bridge repository, set the paths and the two independent release
pins from the frozen build record. Use a new ignored output directory:

```powershell
python -B scripts/prepare-native-b048-comparison.py `
  --package "$package" --bridge-revision "$revision" --manifest-sha256 "$manifestHash" `
  --model-profile ru-stress-b048 --voice-id b048_aligned_icl `
  --candidate "$talker" --codec "$codec" --wav "$referenceWav" `
  --transcript "$referenceTranscript" --output "$preflightOutput"
```

Repeat with `--check-only` before any authorized launch. The check fails on
a missing or different profile or voice, incorrect model or ICL, changed
launcher/runtime bytes, mismatched source revision, or altered generated
config/registry. Do not recover by selecting another config or by overriding
the generated paths or hashes. The launcher must use the generated config,
explicit candidate profile and voice, and offline mode. For the diagnostic
matrix use an SDK consumer which applies the exact `TtsRequest.seed`;
`start-native-play.ps1` does not expose a seed argument. The installed
SDK consumer and its QTB/offline launch wiring must be bound to the final
package before scheduling GPU time.

## Frozen diagnostic protocol

Use the [16-take manifest](../acceptance/native-r1-b048-short-replies.json).
The four new seeds did not appear in the available archived plans, case and
input records or local handoffs searched before freezing. This is not a
claim about inaccessible historical runs. Use the same seed within each pair
and preserve punctuation and tag placement. A cold launch per take keeps
startup policy fixed; if the one-window budget precludes all 16, report an
incomplete series without extending the window or switching warmup policy.
Record the SHA-256 of the plan used, effective UTF-8 bytes/token IDs, submitted
and effective seeds per child, child index, warm state, actual model SHA,
generated 16-codebook histories, first PCM, completion/termination reason,
PCM/WAV hashes and the exact local pause bounds. If the frontend maps both
variants to identical texts, treat the pair as indistinguishable and do not
count it as independent evidence of the accent's effect.

Run P01 and P05 first under the **historical** configuration and QTB client
profile, each with a fresh cold worker. Verify text bytes, request fields and
framing, ICL bindings (WAV, exact LF transcript, speaker and RVQ), all codes
in frame order, EOS, raw PCM and WAV against the December archive now pinned
in the manifest and original receipts. A mismatch stops the comparison:
retain the first divergence; do not retry/select a take or substitute the
new worker. Historical controls are not part of the 16 listening takes.
The December take archive has request records and PCM, but no raw QTB
capture. Compare decoded request fields to the archive and check framing
against the historical serializer; preserve the new wire capture. Do not
claim byte equality with an archived wire stream that is not available.

Blind each take with an opaque listening ID, keep the condition key separate,
and include the unprocessed composition and exact unprocessed first speech
segment, without normalization, trimming or fades. Ask explicitly whether
each critical word was complete, cut off, unintelligible, silent, or
uncertain. Score stress, voice identity against reference, naturalness and
the pause separately. For tagged takes, assess both segments and whether the
first word is audible before the pause; do not infer this from an overall
rating. Missing or uncertain answers are not positive results. Any confirmed
omitted word on the standard path keeps the candidate gate open, including
non-silent outputs with natural EOS. Improvement only with explicit markup
supports targeted follow-up, not a global insertion rule or forced EOS.

A separate approval and resource check are required: CMP 50HX only, 30 min
including preflight, one worker/model, up to 18 GiB VRAM and 1 GiB results.
Require at least 40 GiB Windows commit and 3 GiB disk before starting. Stop at
8 GiB commit or 2 GiB disk; no RTX 4090, no full dumps, and no lowered floors
carried forward from another window.

Remaining independent release checks include a fresh holdout with explicit
stress contrasts; two distinct voices with their own aligned ICL, warm
A → B → A, cancel and retry; clean Windows setup, offline launch, WinMM
physical playback and actual output latency distinct from callback latency;
and neutral mouth animation during a local pause, distinct from a user WAV.
