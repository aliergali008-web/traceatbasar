"""Registry commands. All record edits pass through the same transaction."""

import json
from pathlib import Path
from typing import Annotated

import typer

from .common import TraceError, project_paths, read_model, safe
from .registry import IntakeBatch, check, ingest, load

app = typer.Typer(no_args_is_help=True)


def validate_batch(batch: Path, project_root: Path = Path(".")):
    return ingest(
        project_paths(project_root),
        read_model(safe(project_root, batch), IntakeBatch),
        dry_run=True,
    )


@app.command("ingest")
def ingest_command(
    batch: Annotated[Path, typer.Option()], dry_run: bool = False, project_root: Path = Path(".")
):
    result = ingest(
        project_paths(project_root), read_model(safe(project_root, batch), IntakeBatch), dry_run
    )
    typer.echo(json.dumps(result))


@app.command("check")
def check_command(project_root: Path = Path(".")):
    typer.echo(json.dumps(check(project_paths(project_root))))


@app.command("event")
def event_command(event_id: str, version: str | None = None, project_root: Path = Path(".")):
    _, rows = load(project_paths(project_root))
    records = [
        e
        for e in rows["events"].values()
        if e.event_id == event_id and (version is None or e.event_version_id == version)
    ]
    if not records:
        raise TraceError("EVENT_MISSING", f"No matching revision for {event_id}")
    by_parent = {event.parent_event_version_id: event for event in records}
    ordered = []
    current = by_parent.get(None) if version is None else records[0]
    while current is not None:
        ordered.append(current.model_dump(mode="json"))
        current = by_parent.get(current.event_version_id)
    typer.echo(json.dumps(ordered))


@app.command("migrate")
def migrate_command(project_root: Path = Path("."), dry_run: bool = False):
    """Verify and import a legacy generation or flat Parquet registry."""
    typer.echo(
        json.dumps(ingest(project_paths(project_root), None, dry_run=dry_run, migrating=True))
    )
