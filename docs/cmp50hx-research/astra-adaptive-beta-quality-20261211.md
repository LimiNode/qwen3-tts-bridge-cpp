# Global LoRA strength: quality inside the screened range

The [first completed screen](astra-adaptive-beta-window2-20261206.md)
found no mechanical warning at .35, .40, .45 or .49 on eight short
cases; .50 produced a four-frame EOS history on “Да.” (seed 64). This
shows neither a monotone boundary nor a quality optimum. In the
[exact blind development comparison](../reports/astra-adaptive-beta-cmp50hx-20261206-run-002.json),
.49 had 6/8 clips without a reported issue, versus 3/8 for .35. The
listener no longer reported the distorted пла́чу and замо́к, quiet
му́ка, or wrong stress on проце́ссор at .49. Both versions of the atlas
sentence had a possible first-syllable stress on она́; the .49 English
reply was quiet, but its words were correct. These are exploratory
observations on the exact clips, not independent rates or an acceptance.

## What to compare

- **Existing short screen**, no new generation: three unprocessed WAVs
  per case and seed from .40/.45/.49, eight groups, archived reference.
  Start with the two “Да.” triplets (tracks 01–06); the other six groups
  are in the local index. Record defects and ties by track number before
  consulting the local key.
- **Stage 1**, [frozen .40/.45 plan](astra-adaptive-beta-quality-interior-plan-20261211.json):
  [completed on the CMP 50HX](astra-adaptive-beta-quality-interior-20261211.md).
  Both strengths completed the [same eight quality cases](astra-adaptive-beta-cases-20261206.json).
  The blind packet includes the original .35 and .49 WAVs without
  regeneration. The user listened to all eight groups of four; the scoped
  result is recorded in the [interior report](astra-adaptive-beta-quality-interior-20261211.md)
  and canonical receipt.
- **Stage 2**, [frozen .36/.37/.38 plan](astra-adaptive-beta-quality-near-anchor-plan-20261211.json):
  [completed on the CMP 50HX](astra-adaptive-beta-quality-near-anchor-20261219.md)
  in a separate window. All three new suites completed with no mechanical
  flags. The user heard all 40 clips. The [listening receipt](../reports/astra-adaptive-beta-quality-cmp50hx-20261219-run-002.json)
  records 26 without issues, three acceptable with reservations and 11
  with defects.

## Development shortlist after both listens (2026-12-20)

Compare **.40 and .49** on additional seeds and fresh development text
before spending another window on nearby strengths. In the interior
packet .40 had no issue on eight phrases. Its short-screen English reply
at seed 64 was quiet but acceptable. At .49 the final замо́к was clear
and no word defect was reported in the latest packet, but All right.
at seed 65 was consistently quieter and earlier judgments on она varied.
The repeated .35/.49 controls are not extra samples.

At .45, the listener noted она and an abrupt but complete Да. in separate
packets. At .36–.38 every version of the second замо́к was distorted,
even though .38 produced the preferred она … атла́с. There is no overall
winner or independent qualification. Do not treat this shortlist as a
production preset or launch authorization.

Record presence and completeness of speech, exact words and stress, extra
phonemes, audibility, pacing, voice, and endings separately. Prefer audible
complete speech; compare pronunciation and other trade-offs on the same
case, including ties. No ranking by strength, EOS, frame count, or RMS.
Use stage results to decide whether to test neighboring points at .01
around an audible improvement; .42/.44/.46/.48 are options, not a queued
sweep. Do not refine .49–.50 in this stage. Qualify any shortlist on
additional development seeds and fresh development phrases in a later
window. The final held-out set remains out of scope.

### Fresh matched comparison

The CMP 50HX window completed with both fresh suites and exact Base restoration.
The [canonical run-003 receipt](../reports/astra-adaptive-beta-quality-cmp50hx-20261222-run-003.json)
records the 20 blind pairs and the mechanical checks. One short EOS history
was flagged and retained in the unprocessed blind packet. All 40 cases
ended with EOS; no result was dropped or repaired. Base restoration
matched the 196 target and 284 non-target tensors, and the same-process
Base control artifacts matched byte for byte. The
[completed blind listening](astra-adaptive-beta-quality-shortlist-20261222.md)
found 16/20 recordings without issues at .49 against 11/20 at .40, but
the .49 short-EOS clip was heard as silent. Neither strength qualified;
R1 remains NO-GO.

The [shortlist plan](astra-adaptive-beta-quality-shortlist-plan-20261220.json)
keeps the previous ledger as the source of the sampler, reference and
realized weight identities, not as the source of new audio. For each of
seeds 83 and 97, generate the following at **both** .40 and .49:

- Да., Нет., Ладно. and All right. for short speech, endings and level;
- the original му́ка, атла́с, пла́чу and за́мок/замо́к sentences;
- two new contexts: “На двери блестел замо́к.” (explicit stress) and
  “Она проверила новый процессор.” (no stress hints).

This is 20 matched pairs, not independent evidence for 40 unrelated
phrases. Preserve within-pair differences and ties by seed. Record a
quiet but clear word separately from an inaudible or distorted one. A
missing word, silence or stress regression must not disappear into an
average. Compare the repeated texts and new contexts separately; two
seeds cannot establish a general failure rate.

The two states must reproduce their archived 196-target fingerprints.
Match each fresh .49 prefill to the same .40 text and seed; do not compare
new inputs to the old controls. The first admission reserves at least
1,100 seconds for the pair of suites. Recheck the second admission against
the observed first-suite time. Keep partial evidence but do not package it.

## Launch and review

Prepare a fresh local supervisor plan and an empty run directory under
`.tmp/base-acceptance/astra-adaptive-beta-quality-cmp50hx-20261211/`.
Use the [existing shared-window procedure](astra-adaptive-beta-20261206.md)
with this stage's frozen plan. For each stage, agree to a new window before
launch; its limit is 1,800 s including isolated CUDA preflight. Use the
CMP 50HX only, 18 GiB VRAM, 24 GiB runner RSS, at least 8 GiB Windows
commit headroom, at least 2 GiB free disk and at most 1 GiB new artifacts.
A 1,500 s generation soft stop reserves time for exact Base restoration and
the final control. The runner admits full suites by time budget and keeps
any partial rows without treating them as qualified.

On the current workstation, the ignored supervisor plan
`window-plan-001.json` in that directory selects the .40/.45 stage;
`window-plan-002.json` selects .36/.37/.38; `window-plan-003.json` selects
the fresh .40/.49 comparison in `run-003`. After approval, create the
stage's empty run directory and pass that local plan to
`run-source-lab-window.py --plan … --seconds 1800`. Recheck free disk
and starting Windows commit reserve immediately before the window;
for the shortlist require at least 40 GiB initial commit headroom given
the [prior host swing](astra-adaptive-beta-window1-20261206.md). The
runtime 8 GiB guard remains unchanged.

The plan binds the completed source results, historical model and sampler,
reference WAV and exact transcript bytes. Rehash archived traces and WAVs,
require a matching fresh prefill for each case, and qualify the Base
trajectory before and after generation. The original beta labels and
prior observations are not exposed in the new listener index. Only after
the final exact Base check, run the CPU packer:

```powershell
& $researchPython -E -s scripts/pack-qwen-adaptive-beta.py --workspace $workspace `
  --results "$runRoot/campaign/results.json" --output "$runRoot/listening-quality" `
  --phase quality --seed 20261211
```

Give the listener the WAV directory and index only; the coefficient
and exact source-key mappings stay in the adjacent local key. Copy
exact bytes, with no fade or normalization. Do not copy previous human
scores to newly generated tracks, even when their cases are the same.
Leave corrective LoRA (#342) untouched. No training, merged checkpoints,
production changes, release promotion or held-out use. R1 stays **NO-GO**.
