"""Teacher-forced diagnostics for the pinned 16-codebook Qwen3-TTS Talker.

One row is one real codec frame, never a terminal EOS. The caller supplies
the normalized Talker hidden state that produced that frame's c0 logits (the
same past_hidden passed to Predictor), and the complete fixed frame. Swapping
only hidden while keeping the frame fixed tests the conditioning path; this
is not free generation. No weights, hooks, RNG or persistent caches change.
"""

from __future__ import annotations

from typing import Any


def _validate_codes(codes: Any, vocab_size: int) -> None:
    import torch  # type: ignore[import-not-found]

    if (codes.ndim != 2 or not codes.shape[0] or codes.shape[1] != 16
            or codes.dtype != torch.long or codes.min() < 0
            or codes.max() >= vocab_size):
        raise ValueError("nonempty [N,16] long audio-code frames required (no EOS)")


def predictor_logits(talker: Any, hidden: Any, codes: Any, *,
                     sequential: bool = False) -> Any:
    """Return raw [N,15,V] logits; column j scores c_(j+1) given c_0..c_j.

    No gradient context is imposed. Freeze model parameters at the caller when
    differentiating a Talker gate; do not detach its hidden state. Batch only
    as many independent frames as needed for this probe.
    """
    import torch  # type: ignore[import-not-found]

    predictor = talker.code_predictor
    vocab_size = predictor.config.vocab_size
    _validate_codes(codes, vocab_size)
    if hidden.ndim == 2:
        hidden = hidden.unsqueeze(1)
    if (predictor.training or predictor.config.num_code_groups != 16
            or hidden.shape != (codes.shape[0], 1, talker.config.hidden_size)
            or hidden.device != codes.device or not torch.isfinite(hidden).all()):
        raise ValueError("eval 16-codebook Predictor and matched finite hidden needed")

    prefill = torch.cat((hidden, talker.get_input_embeddings()(codes[:, :1])), dim=1)
    if sequential:
        # Independent oracle: real inference forward's step counter, embedding
        # selection and fresh KV cache, with observed IDs instead of sampling.
        output = predictor(inputs_embeds=prefill, use_cache=True, return_dict=True)
        rows = [output.logits[:, -1]]
        for book in range(1, 15):
            cache = output.past_key_values
            if (output.generation_steps != book or cache is None
                    or cache.get_seq_length() != book + 1):
                raise ValueError("unexpected Predictor cache/next-book alignment")
            output = predictor(input_ids=codes[:, book:book + 1],
                               generation_steps=output.generation_steps,
                               past_key_values=cache, use_cache=True, return_dict=True)
            rows.append(output.logits[:, -1])
        logits = torch.stack(rows, dim=1)
    else:
        # Training head j-1 reads position j. Do not feed c15, or use the
        # generic causal-LM loss which would shift our aligned labels again.
        embed = predictor.get_input_embeddings()
        inputs = torch.cat([prefill, *(embed[j - 1](codes[:, j:j + 1])
                                       for j in range(1, 15))], dim=1)
        logits = predictor.forward_finetune(inputs_embeds=inputs, labels=None,
                                            use_cache=False).logits
    if (logits.shape != (codes.shape[0], 15, vocab_size)
            or not torch.isfinite(logits).all()):
        raise ValueError("invalid or nonfinite Predictor logits")
    return logits


def _log_prob(logits: Any) -> Any:
    import torch  # type: ignore[import-not-found]

    if (logits.ndim != 3 or not logits.shape[0] or logits.shape[1] != 15
            or logits.shape[-1] < 2 or not logits.is_floating_point()
            or not torch.isfinite(logits).all()):
        raise ValueError("finite [N,15,V] Predictor logits required")
    return logits.float().log_softmax(-1)


def residual_nll(logits: Any, codes: Any) -> Any:
    """Direct negative log probability of each observed residual code, in nats."""
    log_prob = _log_prob(logits)
    _validate_codes(codes, logits.shape[-1])
    if logits.shape[0] != codes.shape[0] or logits.device != codes.device:
        raise ValueError("matched logits and codec frames required")
    return -log_prob.gather(-1, codes[:, 1:, None]).squeeze(-1)


def residual_kl(donor_logits: Any, logits: Any) -> Any:
    """KL(donor || candidate) in nats per frame/book on identical forced IDs."""
    if logits.shape != donor_logits.shape:
        raise ValueError("matched donor and candidate Predictor logits required")
    ref = _log_prob(donor_logits.detach().to(logits.device))
    return (ref.exp() * (ref - _log_prob(logits))).sum(-1)


def predictor_parity(parallel: Any, sequential: Any) -> dict:
    """Measure raw/log-prob error per book; the frozen protocol sets tolerances."""
    if parallel.shape != sequential.shape or parallel.dtype != sequential.dtype:
        raise ValueError("matched Predictor shapes and dtypes required for parity")
    ref, alt = parallel.detach(), sequential.detach().to(parallel.device)
    prob_errors = (_log_prob(ref) - _log_prob(alt)).abs().amax(dim=(0, 2))
    errors = (ref.float() - alt.float()).abs().amax(dim=(0, 2))
    return {
        "frames": ref.shape[0],
        "book_rows": ref.shape[0] * 15,
        "max_abs_logits": errors.max().item(),
        "max_abs_logits_by_book": errors.tolist(),
        "max_abs_log_probs": prob_errors.max().item(),
        "max_abs_log_probs_by_book": prob_errors.tolist(),
        "argmax_matches": int((ref.argmax(-1) == alt.argmax(-1)).sum().item()),
    }
