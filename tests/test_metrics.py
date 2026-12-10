from dataclasses import replace
from random import Random

import pytest
import typer
from typer.testing import CliRunner

from trace_atbasar.metrics import (
    REPLICATES,
    SEED,
    Areas,
    PhysicalDraw,
    compare,
    h1a_design,
    paired_bootstrap,
    percentile_interval,
    protected_areas,
    protected_design,
    scenario_robustness,
    secondary_percentiles,
)
from trace_atbasar.metrics_cli import example_blocks, metrics

ARMS = ("FULL", "B2", "B3", "B4", "B5")


def bootstrap(blocks, **kwargs):
    return paired_bootstrap(
        blocks, family="RAW", baselines=("B2", "B3"), primary_arms=ARMS, **kwargs
    )


def scenarios(positive=64, invalid=0):
    return [
        PhysicalDraw(
            f"syn-{i}",
            "general" if i < 48 else "targeted",
            None if i >= 64 - invalid else 0.1 if i < positive else 0,
            "SYN missing paired arm" if i >= 64 - invalid else None,
        )
        for i in range(64)
    ]


def test_area_denominators_masks_and_exclusions():
    r = protected_areas(
        [["FLOOD", "FLOOD", "DRY", "DRY", "UNKNOWN", "PERMANENT_WATER", "FLOOD"]],
        [[True, False, True, False, True, True, False]],
        [[True, True, True, True, True, True, False]],
        cell_area_m2=900,
    )
    assert r.areas == Areas(900, 900, 900, 900)
    assert r.valid_coverage == 4 / 6 and r.valid_m2 == 3600 and r.protected_m2 == 5400
    assert r.unknown_m2 == r.permanent_water_m2 == r.missed_observed_water_m2 == 900
    assert r.observed_flood_m2 == r.observed_dry_m2 == 1800
    assert r.fpr_dry == 0.5 and r.a_false_m2 == 900
    assert r.areas.csi == 1 / 3


@pytest.mark.parametrize(
    "obs,pred,mask,area",
    [
        ([["DRY"]], [[1]], [[True]], 1),
        ([["OTHER"]], [[True]], [[True]], 1),
        ([["FLOOD"]], [[True, False]], [[True]], 1),
        ([["FLOOD"]], [[False]], [[False]], float("nan")),
    ],
)
def test_reject_invalid_inputs(obs, pred, mask, area):
    with pytest.raises(ValueError):
        protected_areas(obs, pred, mask, cell_area_m2=area)


def test_dry_empty_and_excluded_area():
    assert Areas(0, 0, 0, 9).csi is None
    assert Areas(0, 9, 0, 0).csi == 0
    for inside in (False, True):
        r = protected_areas([["UNKNOWN"]], [[True]], [[inside]], cell_area_m2=900)
        assert r.valid_m2 == 0 and r.fpr_dry is None and r.areas.csi is None
        assert r.valid_coverage == (0.0 if inside else None)


def test_protected_quality_thresholds_remain_descriptive():
    report = protected_areas(
        [["DRY"] * 100], [[True] + [False] * 99], [[True] * 100], cell_area_m2=900
    )
    assert protected_design(report, minimum_dry_m2=None).status == "NOT_TESTED"
    assert protected_design(report, minimum_dry_m2=90_001).status == "NOT_TESTED"
    result = protected_design(report, minimum_dry_m2=90_000)
    assert result.status == "DESCRIPTIVE" and result.fpr_at_most_one_percent is True
    low_coverage = protected_areas(
        [["DRY", "UNKNOWN"]], [[False, False]], [[True, True]], cell_area_m2=900
    )
    assert protected_design(low_coverage, minimum_dry_m2=900).status == "NOT_TESTED"


def test_aggregate_hand_example_dry_block_ties_and_missing_baseline():
    blocks = list(example_blocks().values())
    r = compare(blocks, ("B2", "B3"))
    assert r.strongest_difference == pytest.approx(1 / 6)
    assert r.csi == {"FULL": 16 / 24, "B2": 10 / 20, "B3": 10 / 21}
    assert r.differences == {
        "B2": pytest.approx(16 / 24 - 10 / 20),
        "B3": pytest.approx(16 / 24 - 10 / 21),
    }
    assert r.leaders == ("B2",)
    wet = compare(blocks[:2], ("B2", "B3"))
    assert wet.csi["FULL"] == 16 / 22 and wet.leaders == ("B2", "B3")
    dry = compare([blocks[2]], ("B2", "B3"))
    assert dry.strongest_difference is None and dry.leaders == ()
    assert dry.differences == {"B2": None, "B3": 0}
    model_empty = compare([{"FULL": Areas(0, 0, 0, 10), "B2": Areas(0, 1, 0, 9)}], ("B2",))
    assert model_empty.strongest_difference is None and model_empty.leaders == ()


def test_every_resample_reselects_strongest_in_its_family_on_the_same_blocks():
    seed = 13
    repetitions = 500
    blocks = dict(example_blocks())
    blocks["s4"] = blocks["s2"]
    r = bootstrap(blocks, seed=seed, replicates=repetitions)
    m = paired_bootstrap(
        blocks,
        family="MATCHED",
        baselines=("B4", "B5"),
        primary_arms=ARMS,
        seed=seed,
        replicates=repetitions,
    )
    rng = Random(seed)
    raw = []
    matched = []
    raw_leaders = {}
    first_baseline = []
    for _ in range(repetitions):
        draw = rng.choices(range(4), k=4)
        x, y, z = draw.count(0), draw.count(1) + draw.count(3), draw.count(2)
        if x + y == 0:
            raw.append(None)
            matched.append(None)
            first_baseline.append(None)
            continue
        full = 8 * (x + y) / (11 * (x + y) + 2 * z)
        a, b = (9 * x + y) / (10 * (x + y)), (2 * x + 8 * y) / (10 * (x + y) + z)
        c, d = (8 * x + y) / (11 * x + 10 * y + z), (2 * x + 8 * y) / (10 * (x + y))
        raw.append(full - max(a, b))
        first_baseline.append(full - a)
        matched.append(full - max(c, d))
        names = tuple(name for name, score in (("B2", a), ("B3", b)) if score == max(a, b))
        raw_leaders[names] = raw_leaders.get(names, 0) + 1
    assert len(raw_leaders) >= 2
    assert r.leader_counts == raw_leaders
    for interval, manual in [
        (r.strongest, raw),
        (r.per_baseline["B2"], first_baseline),
        (m.strongest, matched),
    ]:
        assert interval.bounds is not None
        assert interval.undefined == manual.count(None)
        assert interval.bounds == pytest.approx(percentile_interval(manual, 0.025).bounds)


def test_interval_boundary_and_linear_quantiles():
    r = percentile_interval([None, *range(99)], 0.025)
    assert r.defined == 99 and r.undefined == 1
    assert r.bounds == pytest.approx((2.45, 95.55))
    assert percentile_interval([None, *range(98)], 0.025).bounds is None


def test_registered_arms_informative_union_all_blocks_and_common_area():
    blocks = {k: dict(v) for k, v in example_blocks().items()}
    blocks["dry"] = dict.fromkeys(ARMS, Areas(0, 0, 0, 10))
    blocks["matched_only"] = {**blocks["dry"], "B4": Areas(0, 1, 0, 9)}
    r = bootstrap(blocks, replicates=20)
    assert (r.blocks, r.informative) == (5, 4)
    del blocks["dry"]["B3"]
    with pytest.raises(ValueError, match="missing registered arms"):
        bootstrap(blocks)
    blocks["dry"]["B3"] = Areas(0, 0, 0, 9)
    with pytest.raises(ValueError, match="share observed"):
        bootstrap(blocks)


@pytest.fixture(scope="module")
def near_threshold():
    block = {"FULL": Areas(6, 0, 4, 10), "B2": Areas(5, 0, 5, 10), "B3": Areas(5, 0, 5, 10)}
    return paired_bootstrap(
        {f"b-{i:02}": block for i in range(25)},
        family="RAW",
        baselines=("B2", "B3"),
        primary_arms=tuple(block),
    )


def test_primary_design_protocol_and_secondary_access(near_threshold):
    r = near_threshold
    s = scenario_robustness(scenarios(positive=48, invalid=4))  # exactly 80% of valid
    assert (r.seed, r.replicates, r.informative) == (SEED, REPLICATES, 25)
    assert r.nominal.strongest_difference == 0.10
    assert r.strongest.bounds == (0.10, 0.10)
    passed = h1a_design(r, s)
    assert passed.status == "PASS" and secondary_percentiles(passed) == (1 / 120, 119 / 120)
    assert s.by_group["general"].valid == 48 and s.by_group["targeted"].valid == 12
    assert s.total.positive_fraction == 0.8 and len(s.failures) == 4
    failed = h1a_design(r, scenario_robustness(scenarios(positive=47, invalid=4)))
    assert failed.status == "FAIL" and secondary_percentiles(failed) is None
    low_ci = replace(r, strongest=replace(r.strongest, bounds=(0.0, 0.2)))
    assert h1a_design(low_ci, s).status == "FAIL"
    assert h1a_design(replace(r, informative=24), s).status == "INCONCLUSIVE"
    assert h1a_design(r, scenario_robustness(scenarios(invalid=6))).status == "PASS"
    assert h1a_design(r, scenario_robustness(scenarios(invalid=7))).status == "INCONCLUSIVE"
    low_csi = replace(r, nominal=replace(r.nominal, csi={"FULL": 0.39, "B2": 0.3, "B3": 0.29}))
    assert h1a_design(low_csi, s).status == "INCONCLUSIVE"
    with pytest.raises(ValueError, match="primary bootstrap settings"):
        h1a_design(replace(r, family="MATCHED"), s)


def test_reject_incomplete_or_nominal_physical_plan():
    rows = scenarios()
    for bad in (
        rows[:-1],
        [*rows[:-1], rows[0]],
        [replace(rows[0], draw_id="nominal"), *rows[1:]],
        [replace(rows[0], difference=None), *rows[1:]],
    ):
        with pytest.raises(ValueError):
            scenario_robustness(bad)


def test_synthetic_command_rejects_historical_event():
    app = typer.Typer()
    app.add_typer(metrics, name="metrics")
    result = CliRunner().invoke(app, ["metrics", "syn", "--event", "E2025"])
    assert result.exit_code == 2
    assert "accepts ESYN only" in result.output
