"""A bounded, non-monotone beta search over mechanical screening observations.

The caller supplies point costs/budget and trusted point classifications.
Nothing here starts a run, predicts an unobserved classification or qualifies
speech. An attempted but incomplete point is not retried automatically.
"""

from __future__ import annotations

import re
from collections.abc import Mapping

COARSE = ("0.35", "0.40", "0.45", "0.50")
_COARSE = (3500, 4000, 4500, 5000)  # integer units of 0.0001
_STATUSES = ("clear", "suspect", "incomplete")
_RESOLUTIONS = (100, 50, 25)  # 0.01, 0.005, 0.0025


def _label(point: int) -> str:
    fraction = str(point).zfill(4).rstrip("0").ljust(2, "0")
    return f"0.{fraction}"


def _point(label: str) -> int:
    if not isinstance(label, str) or re.fullmatch(r"0\.[0-9]{2,4}", label) is None:
        raise ValueError(f"beta must be a decimal string with 2–4 digits: {label!r}")
    point = int(label[2:].ljust(4, "0"))
    if not _COARSE[0] <= point <= _COARSE[-1] or point % _RESOLUTIONS[-1]:
        raise ValueError(f"beta off the bounded search grid: {label!r}")
    return point


def decide(
    observations: Mapping[str, str],
    *,
    remaining_points: int,
    max_batch: int = 2,
) -> dict:
    """Choose fresh points, not a threshold or an acceptance decision.

    First visit all four coarse strengths independently. Incomplete points
    are not contradictory evidence and block a bracket that would cross them.
    Then inspect neighboring clear/suspect observations in either order. The
    .01 grid takes precedence; only inside brackets <= .01 and <= .005 may
    the .005 and .0025 grids refine the search, respectively. Prefer brackets
    not yet sampled between their original coarse endpoints, breaking ties
    toward higher strengths; offer the nearest interior point at each end.
    Reserve one .01 scout in the highest unsampled clear-clear coarse span
    above a suspect, if available. All decisions are budget/batch bounded.
    """
    if (
        type(remaining_points) is not int
        or remaining_points < 0
        or type(max_batch) is not int
        or max_batch < 1
    ):
        raise ValueError("nonnegative point budget and positive batch cap required")
    observed: dict[int, str] = {}
    for label, status in observations.items():
        point = _point(label)
        if point in observed or status not in _STATUSES:
            raise ValueError(
                f"duplicate beta or unrecognized screening status: {label}"
            )
        observed[point] = status
    ordered = sorted(observed)
    brackets = [
        (lo, hi)
        for lo, hi in zip(ordered, ordered[1:], strict=False)
        if {observed[lo], observed[hi]} == {"clear", "suspect"}
    ]

    def evidence(lo: int, hi: int) -> dict:
        return {
            "left": _label(lo),
            "right": _label(hi),
            "left_status": observed[lo],
            "right_status": observed[hi],
        }

    def result(reason: str, proposals: list[dict]) -> dict:
        batch = proposals[: min(remaining_points, max_batch)]
        return {
            "status": "schedule" if batch else "stop",
            "reason": reason,
            "points": [p["beta"] for p in batch],
            "probes": batch,
            "observations": {_label(p): observed[p] for p in ordered},
            "transition_brackets": [evidence(lo, hi) for lo, hi in brackets],
            "speech_quality": "not_assessed",
        }

    if not remaining_points:
        return result("point_budget_exhausted", [])
    missing = [
        {"beta": _label(p), "kind": "coarse"} for p in _COARSE if p not in observed
    ]
    if missing:
        return result("complete_independent_coarse_screen", missing)

    # Keep one upper watch point even after a higher coarse point recovered.
    # Do not keep densifying a clear-clear interval with no contrary signal.
    coarse_intervals = list(zip(_COARSE, _COARSE[1:], strict=False))
    scout = None
    for lo, hi in reversed(coarse_intervals):
        if (
            observed[lo] == observed[hi] == "clear"
            and any(p < lo and observed[p] == "suspect" for p in ordered)
            and not any(lo < p < hi for p in ordered)
        ):
            scout = {
                "beta": _label(hi - _RESOLUTIONS[0]),
                "kind": "upper_interval_scout",
                "resolution": _label(_RESOLUTIONS[0]),
                "bracket": evidence(lo, hi),
            }
            break

    def priority(bounds: tuple[int, int]) -> tuple[int, int]:
        lo, hi = bounds
        parent_lo, parent_hi = next(
            (a, b) for a, b in coarse_intervals if a <= lo < hi <= b
        )
        return sum(parent_lo < p < parent_hi for p in ordered), -hi

    for i, step in enumerate(_RESOLUTIONS):
        near_high, near_low = [], []
        for lo, hi in sorted(brackets, key=priority):
            if i and hi - lo > _RESOLUTIONS[i - 1]:
                continue
            left = (lo // step + 1) * step
            right = ((hi - 1) // step) * step
            if left > right:
                continue
            for point, destination in ((right, near_high), (left, near_low)):
                if point == left == right and destination is near_low:
                    continue
                destination.append(
                    {
                        "beta": _label(point),
                        "kind": "observed_transition",
                        "resolution": _label(step),
                        "bracket": evidence(lo, hi),
                    }
                )
        if not i and scout:
            # With one fresh slot, first inspect a confirmed transition. On
            # the next admission reserve the scout even if that edge persists.
            lead = 0 if set(ordered) - set(_COARSE) else 1
            proposals = [*near_high[:lead], scout, *near_high[lead:], *near_low]
        else:
            proposals = near_high + near_low
        if proposals:
            return result("bounded_local_screen", proposals)

    return result(
        "minimum_warranted_resolution_reached"
        if brackets
        else "no_observed_transition",
        [],
    )
