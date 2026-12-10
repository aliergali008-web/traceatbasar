"""Build deterministic synthetic grid descriptions."""

from hashlib import sha256
from pathlib import Path
from typing import Literal

import typer
import yaml

from .common import Base, UniqueLoader, atomic_write, canonical, project_paths, safe
from .grid import aligned_grid

app = typer.Typer()


class SyntheticGridInput(Base):
    event: Literal["ESYN"]
    bounds_m: tuple[float, float, float, float]


@app.command()
def build(
    event: str = typer.Option(...),
    project_root: Path = Path("."),
    spec: Path = Path("examples/synthetic_grid.yaml"),
    config: Path = Path("configs/project.yaml"),
):
    """Build nested 30 m and 60 m synthetic grids."""
    if event != "ESYN":
        raise typer.BadParameter("the synthetic grid fixture uses event ESYN")
    try:
        source = safe(project_root, spec).read_bytes()
        request = SyntheticGridInput.model_validate(yaml.load(source, Loader=UniqueLoader))
        grids = [aligned_grid(request.bounds_m, spacing) for spacing in (30, 60)]
        payload = canonical(
            {
                "schema_version": 1,
                "event": request.event,
                "synthetic": True,
                "source_sha256": sha256(source).hexdigest(),
                "grids": [
                    {
                        **grid.model_dump(),
                        "bounds_m": grid.bounds,
                        "affine": tuple(grid.transform)[:6],
                        "area_m2": grid.area_m2,
                    }
                    for grid in grids
                ],
            }
        )
        digest = sha256(payload).hexdigest()
        root = project_paths(project_root, config).derived
        output = safe(root, Path("grid") / event / digest / "grid.json")
        atomic_write(output, payload)
    except (OSError, ValueError, yaml.YAMLError) as error:
        raise typer.BadParameter(str(error)) from error
    typer.echo(str(output))


@app.command()
def verify_aggregation():
    """Verify a synthetic 20 m to 30 m intersection fixture."""
    from .eo_area import verify_fixture

    typer.echo(canonical(verify_fixture()).decode("utf-8"))
