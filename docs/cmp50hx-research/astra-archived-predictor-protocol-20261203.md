# Archived Predictor intervention: fixed tokens, different Talker states

Research only, from PR #339 at `212eafa1`. No new generation, GPU, model
export, held-out access or change to a previous listening verdict.

**Question.** On exactly the same decoder inputs and residual-book prefixes,
does changing only the Talker state supplied to the unchanged Predictor
change its conditional audio predictions? Is the short-history endpoint
representative of the first frame and of healthy complete histories?

Use the frozen stage-1 run-002 histories (two complete frames each, from
Base, RU and CF, for Нет. and Ладно.) with Base, RU, CF and global beta=.35
Talker states; and the hybrid campaign's complete healthy Base histories
(11 and 12 frames) with Base, RU, hybrid A and B. These are matched
within-history contrasts, not independent samples. No mark-conditioned
teacher is inferred from Base; the stress contrast requires a separate study.

- Use the exact original pre-head BF16 state at decision `t`, not at
  `t+1`. Pinned Qwen returns this same post-final-norm value as
  `past_hidden`. Hold c0 and all preceding residual codes fixed. Score
  the target for each of the 15 residual books before consuming it. Swap
  only the archived hidden state; the source-bound Predictor and c0
  embedding must match across original models.
- Check all input payloads against the frozen inventories. Require raw
  tensor identities for the actual Predictor and c0 embedding, identical
  full codes and decoder input signatures within each comparison, N
  frames for N+1 Talker rows, and agreement of selected IDs with c0.
- CPU FP32/eager evaluation of exact BF16 weights and states is an
  independent numerical experiment, **not** a bitwise CMP replay. Qualify
  the parallel teacher-forced logits against sequential cached inference
  on full prefixes (all 15 heads, absolute logit error <=0.001), and
  require identical-input controls to have zero KL within 1e-6.
- Report KL(Base || recipient), per-book target NLL, and archived Talker
  EOS/audio log odds and audio-only KL separately. The extra terminal row
  has **no** residual targets. A forced two-frame boundary is not natural
  EOS. A complete Base history's terminal position is an expected ending;
  that does not make the forced recipient stop freely at that position.
- Fail closed on identity, alignment, nonfinite or parity failure. No
  ranking, corrected model, speech quality or release decision follows
  from this experiment alone. Keep each raw result under
  `.tmp/base-acceptance/astra-codebook-cpu-20261203/`.
