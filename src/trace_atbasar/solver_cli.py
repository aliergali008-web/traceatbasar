from pathlib import Path

import typer

from .solver import verify

app = typer.Typer()


@app.command()
def synthetic(
    suite: str = "core", project_root: Path = Path("."), config: Path = Path("configs/project.yaml")
):
    """Run the fresh 40-cell ESYN miniature with the pinned adapter and solver."""
    typer.echo(verify(project_root, suite, config) / "report.json")
