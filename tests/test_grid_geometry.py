import math

import numpy as np
import pytest
from affine import Affine
from shapely.geometry import box, mapping

from trace_atbasar.grid import aligned_grid, domain_mask, project_lonlat, warp_array


def test_geo_01_axis_order_area_and_registration():
    assert project_lonlat(69, 0) == pytest.approx((500000, 0), abs=1e-6)
    with pytest.raises(ValueError):
        project_lonlat(0, 69)
    fine, coarse = [aligned_grid((1, 1, 119, 119), r) for r in (30, 60)]
    assert fine.bounds == coarse.bounds == (0, 0, 120, 120)
    assert fine.area_m2 == coarse.area_m2 == 14400
    for grid in (fine, coarse):
        assert grid.index(*grid.center(1, 1)) == (1, 1)
        assert grid.transform @ (0, 0) == (0, 120)
        mask = domain_mask(grid, mapping(box(0, 0, 60, 120)))
        assert mask.sum() * grid.resolution**2 == 7200
    with pytest.raises(ValueError):
        aligned_grid((math.nan, 0, 1, 1), 30)


def test_geo_02_data_types_and_nodata():
    grid = aligned_grid((0, 0, 120, 120), 30)
    source = np.array([[1, 3], [5, -9999]], dtype=np.int16)
    args = source, Affine(60, 0, 0, 0, -60, 120), grid.crs, grid
    labels = warp_array(*args, categorical=True, nodata=-9999)
    assert np.array_equal(labels, source.repeat(2, axis=0).repeat(2, axis=1))
    continuous = warp_array(*args, categorical=False, nodata=-9999)
    assert 1 < continuous[1, 1] < 3
    assert continuous[-1, -1] == -9999


def test_reprojects_geographic_raster():
    from rasterio.transform import from_bounds

    x, y = project_lonlat(69.0, 1.0)
    grid = aligned_grid((x - 60, y - 60, x + 60, y + 60), 30)
    source = np.full((4, 4), 17, dtype=np.int16)
    source_transform = from_bounds(68.998, 0.998, 69.002, 1.002, 4, 4)
    result = warp_array(source, source_transform, "EPSG:4326", grid, categorical=True, nodata=-1)
    assert np.all(result == 17)


def test_cli_reproducible_grid(tmp_path):
    import hashlib
    import json
    from pathlib import Path
    from shutil import copyfile

    import typer
    from typer.testing import CliRunner

    from trace_atbasar.grid_cli import app

    project = Path(__file__).resolve().parents[1]
    for rel in ("configs/project.yaml", "examples/synthetic_grid.yaml"):
        target = tmp_path / rel
        target.parent.mkdir()
        copyfile(project / rel, target)
    cli = typer.Typer()
    cli.add_typer(app, name="grid")
    runner = CliRunner()
    arguments = ["grid", "build", "--project-root", str(tmp_path), "--event", "ESYN"]
    first = runner.invoke(cli, arguments)
    assert first.exit_code == 0, first.exception
    output = Path(first.stdout.strip())
    payload = output.read_bytes()
    assert output.parent.name == hashlib.sha256(payload).hexdigest()
    assert [g["resolution"] for g in json.loads(payload)["grids"]] == [30, 60]
    assert runner.invoke(cli, arguments).stdout == first.stdout
    assert output.read_bytes() == payload
