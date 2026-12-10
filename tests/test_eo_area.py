import numpy as np
import pytest
import typer
from typer.testing import CliRunner

from trace_atbasar.eo_area import aggregate_20_to_30
from trace_atbasar.grid import aligned_grid
from trace_atbasar.grid_cli import app

GRID = aligned_grid((0, 0, 60, 60), 30)


def test_shifted_footprint_domain_partition():
    result = aggregate_20_to_30(
        [["flood", "dry"], ["unknown", "permanent_water"]], 15, 65, GRID, (10, 5, 50, 55)
    )
    areas = result.area_m2
    assert {name: raster.sum() for name, raster in areas.items()} == {
        "flood": 200,
        "dry": 150,
        "unknown": 400,
        "permanent_water": 300,
        "nodata": 0,
        "outside_domain": 1600,
        "uncovered": 950,
    }
    np.testing.assert_allclose(sum(areas.values()), 900)
    assert np.all(result.labels == "unknown")


@pytest.mark.parametrize(
    "first,second,expected",
    [
        ("flood", "dry", "flood"),
        ("dry", "flood", "dry"),
        ("flood", "permanent_water", "flood"),
        ("dry", "unknown", "dry"),
    ],
)
def test_inclusive_thresholds(first, second, expected):
    result = aggregate_20_to_30([[first, first, second]] * 3, -16, 60, GRID)
    assert result.labels[0, 0] == expected
    assert result.valid_fraction[0, 0] == (1 if second in ("dry", "flood") else 0.8)


@pytest.mark.parametrize("label", ["unknown", "nodata", "permanent_water"])
def test_no_valid_area(label):
    result = aggregate_20_to_30([[label] * 3] * 3, 0, 60, GRID)
    assert np.all(np.isnan(result.wet_fraction))
    assert np.all(result.labels == label)


def test_insufficient_coverage_and_mixed_wet():
    source = [["flood", "unknown", "dry"]] * 3
    result = aggregate_20_to_30(source, 0, 60, GRID)
    assert np.all(result.labels == "unknown")
    result = aggregate_20_to_30([["flood", "dry", "dry"]] * 3, 0, 60, GRID)
    assert list(result.labels[0]) == ["unknown", "dry"]


def test_cli_aggregation():
    cli = typer.Typer()
    cli.add_typer(app, name="grid")
    result = CliRunner().invoke(cli, ["grid", "verify-aggregation"])
    assert result.exit_code == 0
    assert '"flood_area_m2":1200.0' in result.stdout
