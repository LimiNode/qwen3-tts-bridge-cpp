# R1 SDK and native package review at f4f5e62b

Windows x64 development-host verification only. **Not a release, model
acceptance, clean-machine test, or human listening result.** The previous
[local integration](r1-local-integration.md) and its help/startup findings
are historical; the following archives are separate builds.

## Source and artifacts

Baseline `a31ff957c5573967f6f7b8b9acc4d4d298293c76` and the earlier local
`f48a26601fe2364f676edea1ec2f7438c6a6c837` have the same Git tree,
`8e86304036f432f5b98e111da8da390206778bd8`. This establishes source
equivalence, not binary reproducibility. The new SDK, player, saver and
worker were built from clean Bridge revision
`f4f5e62bb4fa27d968bfa3060af360279f210181` (tree
`42d62a03789c5526eaf34ceb59def5f6bfd34f83`), MSVC 19.44.35228.0 x64
Release /MD, C++17. Tests and test hooks off, frontend and WinMM on,
animation and the in-process backend off. The pinned runtime was reused,
not recompiled: qwentts.cpp `130cb99af9ae12d554962fd0920e08fb4268af01`,
CUDA ABI 6, eight DLLs, runtime manifest SHA-256
`18714c1564c6c69dd72091f5e2423ea22f07532e8edaf470284ccc5e710ed373`.
The engine, GGML, frontend and weights did not change.

| Local preview | ZIP bytes | Unpacked bytes | All files | SHA-256 of ZIP |
| --- | ---: | ---: | ---: | --- |
| `r1-sdk-msvc-x64-f4f5e62b.zip` | 5,478,809 | 40,376,768 | 106 | `0899334805cdef0112e39a6724a1e61439339e5351287fd4647d1c4aa5c1b25e` |
| `r1-native-win64-f4f5e62b.zip` | 436,030,619 | 580,263,498 | 31 | `36b9ac21593c28ae6a57fb199ab5b3d061985ea9577dddf157d898c8d4d6fe99` |

Manifest hashes (SHA-256):

- SDK `manifest.json`: `15d9b366e127cf6231ec26b93b9f24c447ea6a6f29d762d3ce9533e8071a6d99`.
- Runtime `release-manifest.json`: `9beb82c66f90e05fdc1229f290ae09ed2165011af34fe345f4afdaf8c0780c76`.
- Runtime `bin/qwen_tts_native_worker.exe`: `5f8a62e3d6e1785a4b39a3f795fe910d32bfe00e0323f937270dff0ccd4e7a05`.

`scripts/measure-release-footprint.py` agreed on each ZIP and its extracted
directory. The record includes 105/105 SDK and 29/29 runtime entries plus
the manifests and native checksum list. Models, voices, Python and the fake
ABI fixture are external. The experimental b048 GGUF pair adds 2,370,598,880
bytes if neither file is already installed. No HF release is implied.

## Regression controls

The old installed SDK reproduced the callback and header-only WAV defects
on both control and throwing test paths. The old cancellation example
classified only the scripted cancellation correctly. The same probes
against the corrected code produced these results:

| Probe | Before | After |
| --- | --- | --- |
| Direct and compound tail callback throws | 0/1 terminal notifications per request | 1/1 on both routes |
| Local DSP failure in the first span | Second prepared text delivered after the error | No later downstream event |
| Empty direct completion | Success, 44-byte WAV | Failure, 44-byte WAV, zero PCM |
| Empty compound speech step | `empty_composition_audio` | Unchanged |
| Cancellation example | 1/4 outcomes matched | Completed and cancelled exit 0; late error and timeout exit 1 |

A tail sink failure does not change the original terminal outcome. The
first exception is rethrown after notification. A direct client can report
it via `on_callback_exception`; the compound session still isolates terminal
exceptions without that hook. A local processing error does not cancel the
upstream synthesis. The caller owns incomplete files. Even nonempty PCM
can contain silence. No automatic fade or EOS change was enabled.

Stopping a client also used to reject legitimate frames while draining
the transport. In the delayed-reply test the final PCM and cancellation
arrive 200 ms into stop, followed by `shutdown_ack`. The client delivers the
terminal event once and rejects frames after the ACK. The session retry test
uses the same client after cancellation and starts a fresh PCM timeline.
Manually choosing an ID near `UINT64_MAX` can still exhaust child IDs after
partial output (`composition_failed`); use automatic IDs. Neither allocating
ID ranges nor changing direct-route deadlines is part of this fix.

## Local test matrix

Nine MSVC x64 Release configurations produced 359 passing CTest executions.
The counts include the same tests under different flags, not 359 distinct
test cases. The native worker tests use fixtures, not a loaded GPU model.

| Test hooks | Frontend | Examples | Native worker | Animation | Passed |
| --- | --- | --- | --- | --- | ---: |
| Off | On | On | On | Off | 55/55 |
| Off | Off | On | Off | Off | 46/46 |
| On | On | On | Off | On | 53/53 |
| On | On | Off | Off | On | 29/29 |
| On | On | Off | Off | Off | 26/26 |
| On | On | Off | On | Off | 31/31 |
| On | On | On | Off | Off | 49/49 |
| On | Off | Off | Off | Off | 24/24 |
| On | Off | On | Off | Off | 46/46 |

Seven focused tests passed three additional times each (21 executions):
post-processing, WAV sink, worker session, client, speech session,
cancellation outcomes and tagged WAV with the fake native runtime. The
installed review probes passed both routes and the example fixture.
The Python developer check completed with no Ruff or Pyright issues and
531 unittest cases (19 skipped, no failures). The receipt validator verified
15 existing canonical records; its 18 tests had one skip and no failures.

## Installed SDK checks

The [tagged WAV example](../../examples/tagged_wav.md) built using the
extracted SDK with Visual Studio 2022 and Ninja. Both installed consumers
(regular and compatibility targets) passed with and without the frontend.
The standard SDK example needs the frontend for **this walkthrough**, not
for basic speech composition. Tests used Windows paths with spaces and
Cyrillic characters.

Thirteen relocated package checks passed, including compiling the consumer,
three executable help commands, missing-model rejections, and running the
packaged native worker **with an isolated fake ABI**. The test produced a
WAV with 24 synthetic speech samples, a 9,600-sample pause and an optional
one-sample clip. A pre-existing directory and a modified codec were
rejected. The separate offline inventory/startup test used a system-only
PATH. No real voice switch, listening, physical WinMM onset or animation
on a device was assessed.

## Separate frontend comparison

The packaged `64f73182d26de60af6c082724b1b199eb7310620` failed 7/11
targeted normalization cases and one of two tagged speech spans. For
example, `«За 1250 рублей»` produced `«За одна тысяча двести пятьдесят
рублей»`. The separate `00eff979565f3f3d3a0a9fef6e1b9cd342c72671`
backport, linked via the same Bridge adapter and frontend-free SDK, produced
`«За одну тысячу двести пятьдесят рублей»`, passed all 11 cases and both
spans, and preserved the tested U+0301 contrasts. These are selected
`effective_text` checks, not listening or estimates of the general failure
rate. Qualify and update the pin separately.

See [offline input verification](r1-b048-short-reply-preflight.md) for the
exact model binding and the distinct, still pending real-model protocol.
