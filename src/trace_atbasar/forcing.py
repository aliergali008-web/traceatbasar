"""Solver-neutral forcing checks on analytical examples (no historical inputs or calibration)."""

import hashlib
from itertools import pairwise
from math import fsum, isclose, isfinite
from typing import NamedTuple

from .common import TraceError, canonical


class SharedProfile(NamedTuple):
    chainages_m: tuple[float, ...]
    times_s: tuple[float, ...]
    stages_m: tuple[tuple[float, ...], ...]

    @property
    def content_sha256(self) -> str:
        return hashlib.sha256(canonical(self._asdict())).hexdigest()


def _times(times_s):
    times = tuple(map(float, times_s))
    if len(times) < 2 or not all(isfinite(v) for v in times):
        raise ValueError("Need at least two finite timestamps in elapsed seconds")
    if any(t1 <= t0 for t0, t1 in pairwise(times)):
        raise ValueError("Time must increase without duplicates")
    return times


def build_profile(times_s, gauge_stages_m, chainages_m, gauge_chainage_m, slopes) -> SharedProfile:
    """Evaluate H=Hg-S(s-sg) on an increasing downstream axis. The residual is zero."""
    t = _times(times_s)
    xs = tuple(map(float, chainages_m))
    if (
        not xs
        or not all(map(isfinite, xs))
        or any(b <= a for a, b in pairwise(xs))
        or gauge_chainage_m not in xs
    ):
        raise ValueError("Ordered downstream chainages must include the gauge location")
    if not (len(t) == len(gauge_stages_m) == len(slopes)):
        raise ValueError("Gauge and slope must be specified at every timestamp")
    if not all(map(isfinite, (*gauge_stages_m, *slopes))):
        raise ValueError("Profile inputs must be finite")
    values = tuple(
        tuple(float(h - slope * (x - gauge_chainage_m)) for x in xs)
        for h, slope in zip(gauge_stages_m, slopes)
    )
    if not all(isfinite(h) for series in values for h in series):
        raise ValueError("Profile is not finite")
    return SharedProfile(xs, t, values)


def volume_m3(times_s, flows_m3s) -> float:
    """Trapezoidal integral of an explicitly piecewise-linear signed hydrograph."""
    times = _times(times_s)
    if len(times) != len(flows_m3s) or not all(map(isfinite, flows_m3s)):
        raise ValueError("Supply one finite flow in m³/s for each timestamp")
    return fsum(
        (times[i + 1] - start) * (flows_m3s[i] + flows_m3s[i + 1]) / 2
        for i, start in enumerate(times[:-1])
    )


def positive_volume_m3(times_s, flows_m3s):
    """Positive area of a piecewise-linear signed hydrograph, including zero crossings."""
    _times(times_s)
    volume_m3(times_s, flows_m3s)
    areas = []
    for t0, t1, a, b in zip(times_s, times_s[1:], flows_m3s, flows_m3s[1:]):
        if a <= 0 and b <= 0:
            continue
        if a >= 0 and b >= 0:
            areas.append((t1 - t0) * (a + b) / 2)
        else:
            positive = max(a, b)
            areas.append((t1 - t0) * positive / abs(b - a) * positive / 2)
    return fsum(areas)


def mass_balance(
    times_s,
    external_signed_m3s: dict,
    local_input_m3s,
    infiltration_m3s,
    pumping_m3s,
    delta_storage_m3: float,
    reference_m3: float,
) -> dict:
    """Control volume excludes the river reservoir. No internal transfers are external terms.

    Supply each external interface separately, with inflow positive; local sources/losses
    are integrated rates for the entire floodplain, in m³/s. Use gross inflow to scale QA.
    """
    if not isfinite(reference_m3) or reference_m3 <= 0 or not isfinite(delta_storage_m3):
        raise ValueError("Reference volume must be positive; storage change must be finite")
    if any(v < 0 for vector in (local_input_m3s, infiltration_m3s, pumping_m3s) for v in vector):
        raise ValueError("Use nonnegative local source and loss rates")
    local = volume_m3(times_s, local_input_m3s)
    gross = (
        fsum(positive_volume_m3(times_s, rates) for rates in external_signed_m3s.values()) + local
    )
    net = fsum(volume_m3(times_s, rates) for rates in external_signed_m3s.values()) + local
    net -= volume_m3(times_s, infiltration_m3s) + volume_m3(times_s, pumping_m3s)
    residual = delta_storage_m3 - net
    return {
        "external_net_with_local_terms_m3": net,
        "gross_in_m3": gross,
        "signed_residual_m3": residual,
        "absolute_residual_m3": abs(residual),
        "relative_residual": abs(residual) / max(gross, reference_m3),
    }


def check_paired_profiles(
    digests: dict[str, str], expected: str, *, planned_arms: set[str]
) -> None:
    if (
        len(planned_arms) < 2
        or set(digests) != planned_arms
        or len(expected) != 64
        or any(c not in "0123456789abcdef" for c in expected)
        or any(d != expected for d in digests.values())
    ):
        raise TraceError("UNPAIRED_BOUNDARY", "Missing arm or inconsistent forcing hash", 6)


def synthetic_example() -> dict:
    times = (0.0, 60.0, 120.0)
    profile = build_profile(times, [1, 2, 1], [0, 100], 0, [0.001] * 3)
    arms = {arm: profile.content_sha256 for arm in ("SYN_A", "SYN_B")}
    check_paired_profiles(arms, profile.content_sha256, planned_arms={"SYN_A", "SYN_B"})
    budget = mass_balance(times, {"ESYN_lateral": [0, 2, 0]}, [0] * 3, [0] * 3, [0] * 3, 120, 1)
    if not isclose(budget["absolute_residual_m3"], 0.0, abs_tol=1e-12):
        raise TraceError("SYN_MASS", "Analytical triangle balance failed", 6)
    return {
        "event": "ESYN",
        "profile": profile._asdict(),
        "hash_by_arm": arms,
        "balance": budget,
        "method": "analytical piecewise-linear; no solver output",
    }
