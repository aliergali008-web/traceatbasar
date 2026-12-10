"""Run only inside the independently locked HydroMT environment."""

import sys
from importlib.metadata import version
from pathlib import Path

import numpy as np
from hydromt_sfincs import SfincsModel


def prepare(folder: Path) -> None:
    model = SfincsModel(root=str(folder), mode="r+", write_gis=False)
    model.config.read()
    if (model.config.get("mmax"), model.config.get("nmax")) != (8, 5):
        raise ValueError("Expected the miniature 8 by 5 regular grid")
    if folder.name in ("ridge", "linear_ramp"):
        stage = folder / "sfincs.bzs"
        points = folder / "sfincs.bnd"
        expected = np.loadtxt(stage)
        expected_points = np.loadtxt(points)
        model.water_level.read()
        model.water_level.write()
        np.testing.assert_array_equal(np.loadtxt(stage), expected)
        np.testing.assert_array_equal(np.loadtxt(points), expected_points)
    model.config.write(explicit_only=True)


if __name__ == "__main__":
    try:
        if version("hydromt-sfincs") != "2.0.0" or version("hydromt") != "1.4.1":
            raise ValueError("Unexpected adapter version")
        for argument in sys.argv[1:]:
            prepare(Path(argument))
    except (ValueError, AssertionError) as exc:
        print(f"Invalid miniature adapter data: {exc}", file=sys.stderr)
        raise SystemExit(6) from exc
