# Corrective LoRA: Russian corpus sourcing and admission

Status, 2026-12-03: source metadata and an offline acquisition gate checked.
**No real-audio training cohort is qualified or bundled.** The accompanying
recording list is a text-only annotation aid. CPU smoke fixtures are not
human speech and are not release evidence. No GPU work or corpus acquisition
was started.

## What is actually available

| Source (inspected revision) | Evidence and rights | Decision for this study |
|---|---|---|
| Workspace caches and experiment archives | Targeted search in the repository's `models/`, `.models/`, `.tmp/`, and local Hugging Face caches found no copy of a named real-speech corpus below. Existing WAV/PCM/code histories include synthetic Base and β=.35 generations with some exact-file listening verdicts; voice references are not a reviewed and licensed training set. | Keep historical failures and paired WAVs as development evidence. No local recording is automatically admitted to training; use only explicitly approved synthetic preservation examples, not as stress ground truth. |
| Nearby local dialogue extracts | A local collection of web/video dialogue excerpts and source transcripts exists. The local materials inspected do not establish training/voice rights or target-level accent and tail review for this corpus. | Exclude; do not redistribute excerpts, speaker details, or raw manifests. |
| [FLEURS Russian `ru_ru`](https://huggingface.co/datasets/google/fleurs/tree/70bb2e84b976b7e960aa89f1c648e09c59f894dd/data/ru_ru) | Public data at a pinned revision, CC BY 4.0 in the [card](https://huggingface.co/datasets/google/fleurs/blob/70bb2e84b976b7e960aa89f1c648e09c59f894dd/README.md). Read prompts with raw and normalized text; the author's train speakers differ from dev/test, but the inspected TSV has no reliable per-take speaker ID for same-voice ICL. Transcript checks below do not verify audio. | Candidate for audited longer read-speech preservation only if exact rights, transcript, tails and same-speaker reference linkage can be demonstrated. Not the core short/stress corpus or sealed evaluation. |
| [Russian LibriSpeech / RuLS, SLR96](https://huggingface.co/datasets/istupakov/russian_librispeech/blob/a519c986bb3342cc8136d3d14e5ad8a4f1e1a2bd/README.TXT) | LibriVox audiobook clips; README declares public domain **in the USA**. The same HF revision's [card](https://huggingface.co/datasets/istupakov/russian_librispeech/blob/a519c986bb3342cc8136d3d14e5ad8a4f1e1a2bd/README.md) additionally tags CC BY 4.0; do not treat that tag as clearing every underlying work in every jurisdiction. Manifest has original/normalized text, duration and an alignment score, reader/book path IDs, not verified per-word stress. Upstream example paths show the same book ID in dev/test. | Practical lead for longer same-reader ICL and preservation after rights, work/reader disjointness and audio review, **not** independent held-out for a model whose RU adapter already trained on RuLS. Do not equate transcript score or automatic accenting with heard stress. |
| [Golos](https://github.com/salute-developers/golos/blob/5c5c5f87044803fcccdf7e149ef5384c95cff107/golos/README.md) | Public Crowd/Farfield ASR source with manual transcripts. The linked [licence PDF](https://github.com/salute-developers/golos/blob/5c5c5f87044803fcccdf7e149ef5384c95cff107/license/en_us.pdf) expressly says **not** a Creative Commons licence; §§2–3 reserve personality/privacy rights and contain adapted-material conditions. PDF SHA-256 `14f4845e9c8d3de875cbac4139491da368ab1040a7f565e02894477279134d22`. No clip-level stress, endpoint or reference-speaker qualification was made. | Search metadata first for exact short replies; don't fetch multi-GB shards merely to find them. Hold out of training until responsible rights review and reliable anonymous speaker/reference linkage. Farfield is not a clean tail teacher by default. |
| [SOVA RuDevices mirror](https://huggingface.co/datasets/bond005/sova_rudevices/blob/d9197eacfb0afff29d90a2d4e7d0d98a5dfb54bc/README.md) | Card says CC BY 4.0 and manual 16-kHz Russian transcripts; also says extra speaker information is absent, source splits can share speakers and speaker identities may not be sought. No human stress/tail judgement verified. | Potential plain short-command candidate source for future rights review; current ICL recipe needs reliable pseudonymous same-speaker linkage, so no admission or independent evaluation from this mirror. |
| [RUSLAN](https://github.com/ruslan-corpus/ruslan-corpus.github.io/blob/1b2506280b78f585b32a9b0f7ebdb5d8f843d57a/index.html) | Authors describe 22,200 annotated clips, >31 hours, one speaker, CC BY-NC-SA 4.0; annotation alone does not establish spoken stress. | Exclude from the default correction dataset. Non-commercial/share-alike obligations and one-speaker limitation make it unsuitable as the general training/hold-out basis. |

This is a scoped inventory, not proof that no other local dataset exists.
Only metadata/terms were read. No bulk dataset or recording was fetched or
copied. Media reuse, derivative redistribution and permission to use a
person's voice are distinct decisions; a download, ASR licence, or automatic
alignment does not establish all of them.

For FLEURS, the UTF-8 TSVs under the pinned `data/ru_ru/` each have seven
columns. Exact standalone short replies count column 4 after case/punctuation
normalization; acute counts U+0301 in columns 3 or 4.

| Split TSV | Recordings | Standalone Да/Нет/Ладно/Хорошо | Rows with U+0301 | SHA-256 |
|---|---:|---:|---:|---|
| train | 2562 | 0 | 1 | `a18a051553daba44130d323ff8c7387dcde64ce855ade317c53209c0922885dc` |
| dev | 356 | 0 | 0 | `25d9dc88a7533fc0f303354a8e6d3c8186c557229c9a0024487090a11226171e` |
| test | 775 | 0 | 0 | `cd54f261220f49afbb4c128633a737eca4a22f6c0a8233d3cc891478d06676e6` |

The single marked TSV example (`Бо́льшая`) is text metadata, not
validation of its audio. Reproduce with the pinned TSV endpoints, a tab
reader and the two counts above; do not download the audio archives to
repeat the metadata check.

## Acquisition and real teacher review

Use consenting Russian speakers for the missing conditions: complete short
answers, word-final unstressed syllables, both sides of clear stress
contrasts and natural ending controls. Collect isolated takes with a quiet
tail and no fade/automatic gating, and separately record same-speaker
aligned-ICL reference sentences. Keep exact transcripts of what the speaker
said, not just prompt text. A rejected or ambiguous take stays rejected; an
automatic accentor/aligner may propose marks or regions but cannot approve
them. Keep original bytes, rate/layout, and derivation (trim/resample tool,
settings and source hash) when exporting the training PCM WAV.

The [starter script](corrective-lora-recording-prompts-20261203.json) gives
train acquisition prompts, not accepted data. Short prompts include the
requested high-frequency replies plus novel alternatives. Acquire at
least two clean independent takes per prompt/voice before down-selection.
For each target word, have a fluent Russian reviewer confirm the actual
spoken vowel, exact text, intelligibility and completion; listen to the
last syllable explicitly. Check that the reference is a different utterance
of the same pseudonymous consenting voice with an exact transcript. Start
with complete references in the original aligned ICL geometry; vary
reference duration across distinct records in development and final
evaluation, rather than copying the same cropped reference between splits.
Include full-utterance neutral material to avoid making the model a
single-word specialist.

For a paired contrast, record both correct pronunciations in separate WAVs,
using the same neutral carrier and intended meanings for elicitation, then
also record semantically natural sentences where possible. Each WAV's
correct and wrong text differ **only** by moving U+0301 to a different
vowel in the same word. The wrong mark is a negative condition on that
**same** complete audio and never another positive recording or EOS label.
Do not accent ё separately. Inspect both directions. Keep EOS target tied
to the final accepted real audio frame, not an earlier VAD shutoff or a
forced stop. No ambiguous reduced syllable, clipped/denoised tail, or
pathologically short synthetic trace is a positive teacher.

For the first small overfit check, curate two complete short replies and
two opposite placements from one new homograph family; optionally add a
natural sentence and one vetted preservation control. These are engineering
fixtures. Only expand after masking, gradient flow, adapter save/load and
materialization are checked. Candidate speech assessment still requires
new unforced samples and human review.

## Local manifest and independent cohorts

Copy the [non-admitted template](corrective-lora-corpus-template.json)
under `.tmp/base-acceptance/<run-id>/` and fill one manifest per cohort.
Only the **train manifest** is consumed by the tape compiler/trainer.
Right-to-train and voice-use scope, reviewer identity, attribution and
source revision/collection release must be real. A private consent receipt
can be referenced by an opaque identifier, without committing personal
audio, consent documents, full names, or nonpublic prompts. Where target
and reference have different rights holders or licenses, verify both and
record a joint audit reference covering both; never infer rights from this
file format.

- `id` is a stable pseudonymous row key that carries through compilation.
  `audio.path` and `reference.path` are forward-slash relative WAV paths
  inside the manifest directory, each with a lowercase SHA-256.
- `purpose`: `supervised` for authentic aligned normal speech;
  `stress` for authentic marked positive speech with its paired
  `wrong_text`; `preservation` for vetted anchor behaviour. Any
  `origin: synthetic` is **train preservation only**. All other stages
  retain actual human references and targets. `text` and `ref_text`
  are exact NFC strings; normalization for leak detection is never fed to
  the model.
- Use one `voice_id` per actual voice across all corpora and aliases.
  `group.text_family` groups all inflections/carriers/variants of the
  contrast or prompt family; `group.source_work` identifies the same
  audiobook, chapter collection or recording batch broadly enough that
  derivations/re-encodes cannot evade grouping.
- Split by connected ownership groups: no shared reader/voice, source work
  or target/reference recording, normalized prompt, or homograph family
  across train, development and held-out. Review aliases and near-duplicates
  manually (including crops, alternate encodings and variants of old
  transcripts), because hashes detect exact bytes, not shared content.
  No original RuLS/ESpeech training sources or old research prompts in
  independent held-out. Do not move an awkward development failure into
  held-out or count another seed of known text as independent.
- Reserve new texts, target lexemes and voices for held-out with a separate
  custodian. Seal its local manifest by SHA-256 before training or choosing
  a rank/step; do not commit its contents. Use development only for choices.
  Historical exact-file tests remain calibration, not evidence for the
  independent cohort. The bundled denylist sources cover the tracked
  earlier manifests named in the validator; add archived prompt manifests
  and a curator's text-family exclusion list before sealing.

Run the model-free gate as custodian after acquisition:

```powershell
& $researchPython scripts/qwen_corrective_corpus.py $trainManifest $devManifest $heldOutManifest
```

Add `--exclude-text-manifest OLD_JSON` (repeatable) for additional older
manifest data; the reader picks up `text`, `ref_text`, `wrong_text` and
`reference_text` from JSON lists and objects. The command checks exact
assets, required admission fields, one-mark moves, explicit review/rights
flags and cross-cohort overlap, and prints aggregate counts without sealed
texts. It does not listen, establish consent, verify legal claims, or detect
acoustic near-duplicates. As no qualifying real dataset was available on
2026-12-03, this gate has only fixture evidence; a real manifest must pass
before GPU training is proposed.
