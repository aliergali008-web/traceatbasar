"""Stage ingestion and verified bundle reading."""

import hashlib
import json
import os
from importlib.metadata import version
from pathlib import Path
from typing import Annotated

import pyarrow as pa
import pyarrow.parquet as pq
import typer

from . import __version__
from .common import TraceError, canonical, parse_model, project_paths, safe, sha256
from .stage import StageBatch, normalize
from .stage_publish import DurabilityError, IntegrityError, publish, sync_directory, verify

STAGE_SCHEMA = pa.schema(
    [
        (name, dtype)
        for dtype, names in [
            (
                pa.string(),
                "station_id source_time source_timezone units quality_flag source_id source_locator asset_id reconstruction_id source_sha256 station_version_id zero_change_document benchmark_id datum_tie_id target_height_system observation_status",
            ),
            (pa.int64(), "fold source_row"),
            (pa.bool_(), "synthetic"),
            (pa.timestamp("us", tz="UTC"), "time_utc"),
            (
                pa.float64(),
                "value gauge_zero_m correction_m tie_standard_uncertainty_m reconstruction_standard_uncertainty_m stage_m absolute_stage_m stage_rel_m stage_abs_m",
            ),
        ]
        for name in names.split()
    ]
)

app = typer.Typer(help="Normalize and inspect stage observations.")


def destination(root, paths, output):
    root = root.resolve()
    target = root / output
    if ".." in target.parts or target.resolve() != target or target.suffix != ".parquet":
        raise TraceError("STAGE_PATH", "Use a logical .parquet path without traversal or symlinks")
    reserved = [
        paths.raw,
        paths.registry,
        root / "src",
        root / "tests",
        root / "configs",
        root / ".git",
    ]
    if (
        not paths.normalized.is_relative_to(root)
        or paths.normalized == root
        or not target.is_relative_to(paths.normalized)
        or any(target.is_relative_to(p.resolve()) for p in reserved)
        or any(p.endswith(".bundle") or p.startswith(".stage-") for p in target.parts)
    ):
        raise TraceError("STAGE_PATH", "Stage output must be under the configured normalized root")
    if os.path.lexists(target):
        raise TraceError("STAGE_OCCUPIED", f"Legacy flat output occupies {target}")
    return target


def ingest(batch_path, output, project_root, config=Path("configs/project.yaml"), dry_run=False):
    paths = project_paths(project_root, config)
    target = destination(project_root, paths, output)
    batch_path = safe(project_root, batch_path)
    payload = batch_path.read_bytes()
    batch = parse_model(payload, StageBatch)
    rows, evidence = normalize(batch, paths)
    manifest = {
        "schema_version": "3.0",
        "product": "stage",
        "logical_name": target.name,
        "synthetic": batch.synthetic,
        "batch": batch.model_dump(mode="json"),
        "batch_sha256": hashlib.sha256(payload).hexdigest(),
        "producer": {
            "trace_atbasar_version": __version__,
            "pyarrow_version": pa.__version__,
            "tzdata_version": version("tzdata"),
            "implementation_sha256": {
                name: sha256(Path(__file__).with_name(name))
                for name in (
                    "common.py",
                    "registry.py",
                    "stage.py",
                    "stage_cli.py",
                    "stage_publish.py",
                )
            },
        },
        "evidence_sha256": evidence,
        "row_count": len(rows),
    }
    if dry_run:
        return manifest
    target.parent.mkdir(parents=True, exist_ok=True)
    intended: dict[str, object] = {}

    def write_manifest(table, path):
        intended.update(manifest, table_sha256=sha256(table))
        path.write_bytes(canonical(intended))

    try:
        return publish(
            target,
            lambda p: pq.write_table(pa.Table.from_pylist(rows, schema=STAGE_SCHEMA), p),
            write_manifest,
        )
    except FileExistsError:
        existing = verified(target)
        if existing.manifest.read_bytes() != canonical(intended):
            raise TraceError(
                "STAGE_COLLISION", f"Different committed provenance at {existing.root}"
            )
        sync_directory(target.parent)
        return existing
    except DurabilityError as exc:
        raise TraceError("STAGE_DURABILITY", str(exc)) from exc


def verified(target):
    try:
        bundle = verify(target)
        metadata = json.loads(bundle.manifest.read_bytes())
        if (
            metadata["table_sha256"] != sha256(bundle.table)
            or metadata["logical_name"] != target.name
        ):
            raise IntegrityError("Stage manifest and table disagree")
        return bundle
    except (IntegrityError, ValueError, KeyError, TypeError, OSError) as exc:
        raise TraceError("STAGE_INTEGRITY", str(exc)) from exc


@app.command("stage")
def stage_command(
    batch: Annotated[Path, typer.Option()],
    output: Path = Path("data/normalized/stage.parquet"),
    project_root: Path = Path("."),
    config: Path = Path("configs/project.yaml"),
    dry_run: bool = False,
):
    result = ingest(batch, output, project_root, config, dry_run)
    typer.echo(
        json.dumps({"dry_run": True, "rows": result["row_count"]}) if dry_run else str(result.root)
    )


@app.command("inspect")
def inspect_command(
    output: Path = Path("data/normalized/stage.parquet"),
    project_root: Path = Path("."),
    config: Path = Path("configs/project.yaml"),
    rows: bool = False,
):
    target = destination(project_root, project_paths(project_root, config), output)
    bundle = verified(target)
    result = json.loads(bundle.manifest.read_bytes())
    if rows:
        result["rows"] = pq.read_table(bundle.table).to_pylist()
    typer.echo(json.dumps(result, default=str, sort_keys=True))
