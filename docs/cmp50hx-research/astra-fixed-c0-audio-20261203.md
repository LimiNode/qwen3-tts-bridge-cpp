# Paired acoustic control for the hidden-state experiment

Follow-up after the CPU conditional KL measurement, before sampling audio.
On the two complete Base short histories (11/12 frames), fix duration, c0
and the Talker history to Base. Redraw only books 1–15 twice: first with
the recorded Base hidden at each decision, then with the corresponding
full-RU hidden from the identical forced history. Use the actual pinned
Predictor generator, CPU FP32/eager, top-k 50, top-p 1, temperature .9;
use the same CPU seed 91803 and batch/frame order in each arm. Repeat the
Base arm after RU and require exact codes. Compare only within each text.

The redraw is autoregressive **within** a frame; its codes do not feed back
into the next Talker hidden. This is neither fully free generation nor a
corrected model. No conclusion about natural stopping, or the sole cause of
articulation/voice defects. The original source-verified Base WAV and a CPU
re-decode of its original codes distinguish the effect of residual resampling
from decoder/runtime differences. Use the original reference WAV, encode it
with the source-bound speech tokenizer on CPU, prepend its reference codes
and apply the pinned reference trim. No extra fade, normalization or editing.
Keep exact codes, PCM, file hashes, paired controls and unassessed verdicts.
No new GPU authorization is consumed. Stop on changed input weights,
prefix/hidden alignment, reference, nonfinite output or control mismatch.
