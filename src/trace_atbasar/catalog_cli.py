"""Publish metadata search attempts as closed, immutable directories."""

import json
from datetime import UTC, datetime
from pathlib import Path
from shutil import rmtree
from tempfile import mkdtemp
from typing import Annotated
from uuid import uuid4

import httpx
import typer
from filelock import FileLock

from .catalog import ENDPOINT, CatalogError, Query, collect
from .common import TraceError, canonical, project_paths, read_model, safe, sha256

app = typer.Typer(help="Query EO metadata and archive complete search evidence.")
DEFAULT = {"E2017": "E2017_asf", "E2024": "E2024_stac"}


def destination(root, raw, requested):
    raw = Path(raw)
    base = raw / "catalog"
    path = root / requested if requested else base / uuid4().hex
    if (
        ".." in path.parts
        or path.resolve() != path
        or not path.is_relative_to(base)
        or path == base
        or not raw.is_relative_to(root)
        or raw == root
    ):
        raise TraceError("CATALOG_OUTPUT_PATH", f"Use a new directory below {base}")
    return path


@app.command("query")
def query_command(
    event: Annotated[str, typer.Option()],
    metadata_only: Annotated[bool, typer.Option()] = False,
    query: Annotated[Path | None, typer.Option()] = None,
    dry_run: Annotated[bool, typer.Option()] = False,
    output: Annotated[Path | None, typer.Option()] = None,
    project_root: Annotated[Path, typer.Option()] = Path("."),
):
    if not metadata_only:
        raise TraceError("METADATA_ONLY_REQUIRED", "Pass --metadata-only", exit_code=4)
    root = project_root.resolve()
    if query is None and event not in DEFAULT:
        raise TraceError("UNKNOWN_EVENT", "Provide an explicit query for this event")
    path = safe(root, query or Path("configs/catalogs") / f"{DEFAULT[event]}.yaml")
    spec = read_model(path, Query)
    if spec.event != event:
        raise TraceError("QUERY_EVENT", "CLI event disagrees with query specification")
    request = {
        "spec": spec.model_dump(),
        "endpoint": ENDPOINT[spec.provider],
        "params": spec.parameters(),
        "pixels_fetched": False,
    }
    if dry_run:
        typer.echo(json.dumps(request, sort_keys=True))
        return
    raw = project_paths(root).raw
    dest = destination(root, raw, output)
    raw.mkdir(parents=True, exist_ok=True)
    # A single catalog lock also serializes nested output reservations.
    with FileLock(str(raw / ".catalog.lock")):
        if dest.exists() or any(
            (p / "manifest.json").exists() for p in dest.parents if p.is_relative_to(root)
        ):
            raise TraceError("CLOSED_OUTPUT", "Choose a new catalog evidence directory")
        dest.parent.mkdir(parents=True, exist_ok=True)
        stage = Path(mkdtemp(dir=dest.parent, prefix=".catalog-"))
        error = None
        count = None
        try:
            (stage / "request.json").write_bytes(canonical(request))
            try:
                with httpx.Client(timeout=35) as client:
                    count = collect(spec, stage, client)
            except CatalogError as exc:
                error = exc
                (stage / "scenes.parquet").unlink(missing_ok=True)
            manifest = {
                "schema_version": "3.0",
                "event": event,
                "provider": spec.provider,
                "status": "FAILED" if error is not None else "COMPLETE_METADATA_ONLY",
                "error_code": error.code if error is not None else None,
                "error": str(error) if error is not None else None,
                "returned_count": count,
                "provider_matched_count": (
                    json.loads((stage / "counts.json").read_bytes())["provider_matched_count"]
                    if error is None
                    else None
                ),
                "pixels_fetched": False,
                "closed_utc": datetime.now(UTC).isoformat(),
                "sha256": {
                    p.relative_to(stage).as_posix(): sha256(p)
                    for p in sorted(stage.rglob("*"))
                    if p.is_file()
                },
            }
            (stage / "manifest.json").write_bytes(canonical(manifest))
            stage.rename(dest)
        finally:
            if stage.exists():
                rmtree(stage)
    typer.echo(str(dest / "manifest.json"))
    if error is not None:
        raise TraceError(error.code, str(error), exit_code=3)
