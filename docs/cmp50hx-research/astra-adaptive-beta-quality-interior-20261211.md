# Quality interior window — β=.40/.45 (2026-12-11)

The [frozen interior stage](astra-adaptive-beta-quality-interior-plan-20261211.json)
completed on the CMP 50HX in 747.4 s including CUDA preflight. The
[receipt](../reports/astra-adaptive-beta-quality-cmp50hx-20261211-run-001.json)
identifies the run, reference, blind packet and its local key. Minimum
observed Windows commit headroom was 16.40 GiB; peak GPU use was 8.87 GiB
and peak runner RSS was 4.76 GiB. Neither job hit a guard.

Each of the [eight quality cases](astra-adaptive-beta-cases-20261206.json)
has two fresh outputs (.40, .45) and two unchanged controls (.35, .49)
from [run-002](../reports/astra-adaptive-beta-cmp50hx-20261206-run-002.json).
The controls retain their original listening record; this is a separate
comparison, not 32 independent new generations.

- Within every group the text, seed, language, token limit and initial
  Talker inputs matched. Both new weight states matched the earlier screen.
- All 32 histories ended at EOS without a mechanical warning. The saved
  16-codebook histories, logits, scores and WAVs were rehashed; codebook
  zero matched the selected Talker tokens before EOS.
- The restored Base matched all 196 target and 284 non-target tensors.
  The before/after Base WAV, PCM, codec history and score files were
  byte-identical. This was a same-process repeat, not a restart test.

## Blind listening result

The local folder
`.tmp/base-acceptance/astra-adaptive-beta-quality-cmp50hx-20261211/run-001/listening-quality/`
contains the reference (00), eight groups of four randomized clips and a
public text index. All 33 WAVs match their unprocessed sources. The user
listened to all 32 clips. Reported issues were: 03 (fade and мучка-like
му́ка), 06-08 (unnatural stress in она), 13 (замоек for the final замо́к),
18 (процессОр), 22 and 24 (quiet but acceptable), and 30 (overlong а in
пла́чу). The remaining tracks were treated as normal in this scope. This is
a scoped listening failure, not a ranking or release qualification.

After unblinding, .40 (01, 05, 10, 16, 20, 23, 26, 31) had no issues on
these eight recordings. At .45, 07 had the она concern and 24 was quiet
but acceptable. The other six .45 recordings were normal.

The separate short-screen packet at
`.tmp/base-acceptance/astra-adaptive-beta-cmp50hx-20261206/run-002/listening-screen-interior/`
was also listened to. Track 03 ended abruptly after completing the phrase;
tracks 07 and 11-12 were quiet but normal; all other tracks in that stated
scope were treated as normal. The exact observations are recorded in the
run-002 receipt. In this **short screen**, 03 was .45 Да. / 64; quiet
07 was .40 All right. / 64 and 11–12 were .45/.49 All right. / 65.
These numbers are local to the short-screen folder.

The [near-anchor stage](astra-adaptive-beta-quality-near-anchor-20261219.md)
at .36/.37/.38 subsequently completed, including blind listening.
No training, held-out use, checkpoint export or production change.
R1 remains **NO-GO**.
