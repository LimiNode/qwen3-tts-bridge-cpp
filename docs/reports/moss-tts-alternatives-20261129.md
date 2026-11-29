# MOSS-TTS alternative-engine audit

Date: 2026-11-29  
Status: investigation target; no production backend or model pin is changed.

## Scope

This note records a read-only audit of MOSS-TTS as a possible alternative to
the Qwen3-TTS routes. It is deliberately separate from the native Qwen
acceptance receipts and from the RU-stress LoRA experiment.

## Candidates and provenance

The upstream repositories and the inspected default-branch revisions were:

| Candidate | Repository revision | First-use role |
| --- | --- | --- |
| MOSS-TTS | `OpenMOSS/MOSS-TTS@6d24d68d3cb785c9ce8b627e18e1ae83c162c7f0` | full reference implementation; too large for the first smoke |
| MOSS-TTS-Nano | `OpenMOSS/MOSS-TTS-Nano@dc75ef90620157bc73cd2950614c79b4eba3ee01` | bounded CPU/ONNX smoke candidate |
| MOSS-TTSD | `OpenMOSS/MOSS-TTSD@dc61a9031cd05f434d09a88316d1a2c6121032b2` | separate dialogue/speech direction; not evaluated here |

The corresponding public model-card revisions observed during the audit were
recorded in the investigation log. Repository and model cards state
Apache-2.0; a release decision still requires a dependency-by-dependency
license inventory.

## Resource and capability findings

MOSS-TTS v1.5 is an approximately 8B PyTorch model with about 17 GiB of
weights. Its documented stack uses Python 3.12, CUDA PyTorch 2.9.1,
`transformers` 5.0.0 and `torchcodec`. The documented setup targets Linux and
macOS; no Windows CI or Windows inference path was found.

MOSS-TTS-Nano is the practical first candidate. Its ONNX TTS weights are about
0.63 GiB and its ONNX audio tokenizer is about 0.084 GiB. The project advertises
Russian and English, reference-audio cloning and streaming decode. The CPU
ONNX path avoids a CUDA/PyTorch requirement. The upstream documentation does
not establish Windows support, so Windows execution remains unverified.

The full model advertises IPA/Pinyin-style control and Russian support. The
Nano documentation does not establish an equivalent normative stress/IPA
contract; it must not be treated as a replacement for the required Qwen
RU-stress profile without a listening qualification.

## Decision and bounded next check

No MOSS code, dependency, model, or production profile is added by this
audit. The next useful experiment is a CPU-only Nano ONNX smoke in a separate
temporary environment, with repository and model revisions pinned before any
download:

1. Russian and English short replies;
2. Kraftwerk reference-audio cloning;
3. one medium and one long sentence;
4. incremental streaming, time to first audio, real-time factor and peak RSS;
5. human listening for complete text, voice identity, unwanted sounds and any
   stress/phonetic control that the model actually claims to support.

The smoke is a comparison experiment, not authorization to add a production
backend. A successful CPU demo would establish only that bounded path under
the measured Windows setup; it would not establish parity with Qwen or native
QTB integration.

## Evidence status

| Claim | Status |
| --- | --- |
| Nano ONNX is small enough for a bounded local smoke | confirmed by model-card inventory |
| Nano supports the required Windows runtime path | not checked |
| MOSS improves Qwen EOS or voice-clone quality | not checked |
| MOSS provides the required normative Russian stress contract | not checked |
| MOSS is suitable as a production bridge backend | not checked |
