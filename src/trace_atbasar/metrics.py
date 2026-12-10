"""In-memory arithmetic for preregistration design checks on synthetic examples."""

from __future__ import annotations

from collections import Counter
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from math import isclose, isfinite
from random import Random
from typing import Literal

import numpy as np
from numpy.typing import ArrayLike

SEED = 20261009
REPLICATES = 5000
SECONDARY_THRESHOLDS = {"H1b": 0.05, "H1d": 0.05, "H1c": 0.03}


@dataclass(frozen=True)
class Areas:
    """Paired areas in m², evaluated on the same FLOOD and DRY cells."""

    tp: float
    fp: float
    fn: float
    tn: float

    def __post_init__(self) -> None:
        if not all(isfinite(x) and x >= 0 for x in (self.tp, self.fp, self.fn, self.tn)):
            raise ValueError("confusion areas must be finite and nonnegative")

    @property
    def union(self) -> float:
        return self.tp + self.fp + self.fn

    @property
    def csi(self) -> float | None:
        return self.tp / self.union if self.union else None


@dataclass(frozen=True)
class ProtectedArea:
    areas: Areas
    protected_m2: float
    valid_m2: float
    unknown_m2: float
    permanent_water_m2: float
    observed_dry_m2: float
    observed_flood_m2: float
    a_false_m2: float
    missed_observed_water_m2: float
    fpr_dry: float | None
    valid_coverage: float | None


def protected_areas(
    observation: ArrayLike, prediction: ArrayLike, region: ArrayLike, *, cell_area_m2: float
) -> ProtectedArea:
    """Count equal-area cells within a supplied protected polygon raster mask."""
    obs = np.asarray(observation)
    pred = np.asarray(prediction)
    inside = np.asarray(region)
    if obs.shape != pred.shape or obs.shape != inside.shape or obs.ndim != 2:
        raise ValueError("supply aligned two-dimensional observation, prediction and region")
    if pred.dtype != bool or inside.dtype != bool:
        raise ValueError("prediction and region must be boolean rasters")
    if not isfinite(cell_area_m2) or cell_area_m2 <= 0:
        raise ValueError("cell_area_m2 must be finite and positive")
    if not np.isin(obs[inside], ("FLOOD", "DRY", "UNKNOWN", "PERMANENT_WATER")).all():
        raise ValueError("unrecognized observation inside region")

    def area(mask: np.ndarray) -> float:
        return float(np.count_nonzero(inside & mask) * cell_area_m2)

    flood = obs == "FLOOD"
    dry = obs == "DRY"
    counts = Areas(area(flood & pred), area(dry & pred), area(flood & ~pred), area(dry & ~pred))
    footprint = area(inside)
    valid = area(flood | dry)
    observed_dry = area(dry)
    return ProtectedArea(
        counts,
        footprint,
        valid,
        area(obs == "UNKNOWN"),
        area(obs == "PERMANENT_WATER"),
        observed_dry,
        area(flood),
        counts.fp,
        counts.fn,
        counts.fp / observed_dry if observed_dry else None,
        valid / footprint if footprint else None,
    )


@dataclass(frozen=True)
class ProtectedCheck:
    status: Literal["DESCRIPTIVE", "NOT_TESTED"]
    reasons: tuple[str, ...]
    fpr_at_most_one_percent: bool | None


def protected_design(report: ProtectedArea, *, minimum_dry_m2: float | None) -> ProtectedCheck:
    """Apply the proposed coverage rule and a caller-supplied prefrozen dry-area minimum."""
    if minimum_dry_m2 is not None and (not isfinite(minimum_dry_m2) or minimum_dry_m2 <= 0):
        raise ValueError("the minimum dry area must be finite and positive")
    issues = []
    if minimum_dry_m2 is None:
        issues.append("minimum_dry_area_unspecified")
    elif report.observed_dry_m2 < minimum_dry_m2:
        issues.append("insufficient_observed_dry_area")
    if report.valid_coverage is None or report.valid_coverage < 0.70:
        issues.append("valid_coverage_below_70_percent")
    if issues or report.fpr_dry is None:
        return ProtectedCheck("NOT_TESTED", tuple(issues), None)
    return ProtectedCheck("DESCRIPTIVE", (), report.fpr_dry <= 0.01)


Block = Mapping[str, Areas]
Blocks = Mapping[str, Block]


@dataclass(frozen=True)
class Contrast:
    csi: dict[str, float | None]
    differences: dict[str, float | None]
    leaders: tuple[str, ...]
    strongest_difference: float | None


def compare(sample: Sequence[Block], baselines: Sequence[str], model: str = "FULL") -> Contrast:
    """Pool areas before division. The baseline family must be declared in advance."""
    if not sample or not baselines or model in baselines or len(set(baselines)) != len(baselines):
        raise ValueError("expected blocks and distinct comparator arms")
    scores: dict[str, float | None] = {}
    pooled: dict[str, tuple[float, float]] = {}
    for name in (model, *baselines):
        areas = [b[name] for b in sample]
        tp = sum(a.tp for a in areas)
        union = sum(a.union for a in areas)
        pooled[name] = tp, union
        scores[name] = tp / union if union else None

    model_tp, model_union = pooled[model]
    differences: dict[str, float | None] = {}
    for name in baselines:
        tp, union = pooled[name]
        # Form the difference before dividing, including exact decimal threshold cases.
        differences[name] = (
            (model_tp * union - tp * model_union) / (model_union * union)
            if model_union and union
            else None
        )
    if scores[model] is None or any(scores[name] is None for name in baselines):
        return Contrast(scores, differences, (), None)
    best = max(s for name, s in scores.items() if name != model and s is not None)
    leaders = tuple(name for name in baselines if scores[name] == best)
    return Contrast(scores, differences, leaders, differences[leaders[0]])


@dataclass(frozen=True)
class Interval:
    defined: int
    undefined: int
    bounds: tuple[float, float] | None


def percentile_interval(draws: Sequence[float | None], tail: float) -> Interval:
    if not draws or not 0 < tail < 0.5:
        raise ValueError("expected replicate outcomes and 0 < tail < 0.5")
    finite = [v for v in draws if v is not None]
    if not all(isfinite(v) for v in finite):
        raise ValueError("use None for undefined replicates")
    undefined = len(draws) - len(finite)
    bounds = None
    if finite and undefined * 100 <= len(draws):
        q = np.quantile(finite, [tail, 1 - tail], method="linear")
        bounds = float(q[0]), float(q[1])
    return Interval(len(finite), undefined, bounds)


@dataclass(frozen=True)
class Bootstrap:
    family: Literal["RAW", "MATCHED", "PAIR"]
    model: str
    baselines: tuple[str, ...]
    seed: int
    replicates: int
    tail: float
    blocks: int
    informative: int
    nominal: Contrast
    strongest: Interval
    per_baseline: dict[str, Interval]
    leader_counts: dict[tuple[str, ...], int]


def paired_bootstrap(
    blocks: Blocks,
    *,
    family: Literal["RAW", "MATCHED", "PAIR"],
    baselines: Sequence[str],
    primary_arms: Sequence[str],
    model: str = "FULL",
    replicates: int = REPLICATES,
    seed: int = SEED,
    tail: float = 0.025,
) -> Bootstrap:
    """Take one common spatial draw for every arm, including every registered dry block."""
    if not blocks or replicates < 1 or not primary_arms or not 0 < tail < 0.5:
        raise ValueError("expected primary arms, blocks, positive replicate count and valid tail")
    if family not in ("RAW", "MATCHED", "PAIR"):
        raise ValueError("unknown comparator family")
    rows = [blocks[k] for k in sorted(blocks)]
    required = set(primary_arms) | set(baselines) | {model}
    for row in rows:
        if not required.issubset(row):
            raise ValueError(f"missing registered arms: {sorted(required - row.keys())}")
        # Aggregates can check areas; cell-wise co-registration must be ensured upstream.
        reference = row[model]
        for name in required:
            a = row[name]
            if not (
                isclose(a.tp + a.fn, reference.tp + reference.fn, rel_tol=1e-12)
                and isclose(a.fp + a.tn, reference.fp + reference.tn, rel_tol=1e-12)
            ):
                raise ValueError("all arms must share observed flood and dry areas in each block")
    nominal = compare(rows, baselines, model)
    informative = sum(any(row[name].union > 0 for name in primary_arms) for row in rows)
    rng = Random(seed)
    draws = []
    pairs: dict[str, list[float | None]] = {b: [] for b in baselines}
    leaders: Counter[tuple[str, ...]] = Counter()
    for _ in range(replicates):
        result = compare(rng.choices(rows, k=len(rows)), baselines, model)
        draws.append(result.strongest_difference)
        if result.leaders:
            leaders[result.leaders] += 1
        for name in baselines:
            pairs[name].append(result.differences[name])
    return Bootstrap(
        family,
        model,
        tuple(baselines),
        seed,
        replicates,
        tail,
        len(rows),
        informative,
        nominal,
        percentile_interval(draws, tail),
        {b: percentile_interval(v, tail) for b, v in pairs.items()},
        dict(leaders),
    )


DrawGroup = Literal["general", "targeted"]


@dataclass(frozen=True)
class PhysicalDraw:
    """One planned non-nominal draw and one paired model-minus-strongest difference."""

    draw_id: str
    group: DrawGroup
    difference: float | None
    invalid_reason: str | None = None


@dataclass(frozen=True)
class ScenarioCounts:
    planned: int
    valid: int
    positive: int

    @property
    def positive_fraction(self) -> float | None:
        return self.positive / self.valid if self.valid else None


@dataclass(frozen=True)
class Robustness:
    total: ScenarioCounts
    by_group: dict[str, ScenarioCounts]
    failures: dict[str, str]


def scenario_robustness(draws: Iterable[PhysicalDraw]) -> Robustness:
    """Use all 48+16 planned IDs for missingness and valid paired draws for sign."""
    rows = list(draws)
    ids = [r.draw_id for r in rows]
    if len(ids) != len(set(ids)) or any(not k.strip() or k.lower() == "nominal" for k in ids):
        raise ValueError("expected unique non-nominal draw IDs")
    if Counter(r.group for r in rows) != {"general": 48, "targeted": 16}:
        raise ValueError("expected 48 general and 16 targeted physical draws")
    for r in rows:
        if r.difference is None and not (r.invalid_reason and r.invalid_reason.strip()):
            raise ValueError("each invalid paired draw needs its reason")
        if r.difference is not None and (
            not isfinite(r.difference) or r.invalid_reason is not None
        ):
            raise ValueError("a valid draw needs a finite difference and no failure reason")

    def counts(part: Sequence[PhysicalDraw]) -> ScenarioCounts:
        valid = [r.difference for r in part if r.difference is not None]
        return ScenarioCounts(len(part), len(valid), sum(v > 0 for v in valid))

    return Robustness(
        counts(rows),
        {g: counts([r for r in rows if r.group == g]) for g in ("general", "targeted")},
        {r.draw_id: r.invalid_reason for r in rows if r.invalid_reason is not None},
    )


@dataclass(frozen=True)
class DesignDecision:
    status: Literal["PASS", "FAIL", "INCONCLUSIVE"]
    reasons: tuple[str, ...]


def h1a_design(raw: Bootstrap, robustness: Robustness) -> DesignDecision:
    """Exercise draft H1a thresholds on an ESYN FULL-vs-RAW result."""
    if (raw.seed, raw.replicates, raw.tail, raw.model, raw.family) != (
        SEED,
        REPLICATES,
        0.025,
        "FULL",
        "RAW",
    ):
        raise ValueError("use the v3 primary bootstrap settings")
    issues: list[str] = []
    if raw.informative < 25:
        issues.append("fewer_than_25_informative_blocks")
    if raw.nominal.strongest_difference is None:
        issues.append("undefined_nominal_contrast")
    elif max(s for s in raw.nominal.csi.values() if s is not None) < 0.40:
        issues.append("maximum_csi_below_0.40")
    if raw.strongest.bounds is None:
        issues.append("undefined_replicates_above_1_percent")
    physical = robustness.total
    if (physical.planned - physical.valid) * 10 > physical.planned:
        issues.append("invalid_physical_draws_above_10_percent")
    if issues:
        return DesignDecision("INCONCLUSIVE", tuple(issues))
    assert raw.nominal.strongest_difference is not None and raw.strongest.bounds is not None
    if raw.nominal.strongest_difference < 0.10:
        issues.append("nominal_delta_below_0.10")
    if raw.strongest.bounds[0] <= 0:
        issues.append("nonpositive_lower_bound")
    if physical.positive * 5 < physical.valid * 4:
        issues.append("positive_physical_draws_below_80_percent")
    return DesignDecision("FAIL" if issues else "PASS", tuple(issues))


def secondary_percentiles(primary: DesignDecision) -> tuple[float, float] | None:
    """Two-sided Bonferroni intervals for three secondaries following H1a PASS."""
    return (1 / 120, 119 / 120) if primary.status == "PASS" else None
