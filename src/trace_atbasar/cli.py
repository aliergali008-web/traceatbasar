"""Public command tree. Exceptions are mapped to the TRACE exit contract at the entry point."""

import json
import sys
from datetime import UTC, datetime
from pathlib import Path
from typing import Annotated

import typer
from pydantic import BaseModel, ValidationError

from . import __version__
from .catalog_cli import app as catalog_app
from .common import Project, TraceError, read_model, resolve_paths, safe
from .grid_cli import app as grid_app
from .metrics_cli import app as metrics_app
from .readiness import doctor_report, gate_report
from .registry import Event, IntakeBatch
from .registry_cli import app as registry_app
from .registry_cli import validate_batch
from .solver_cli import app as verify_app
from .stage_cli import app as ingest_app

app = typer.Typer(
    no_args_is_help=True,
    pretty_exceptions_enable=False,
    help="TRACE ATBASAR — реестры и открытая синтетическая проверка.",
)
config_app = typer.Typer(no_args_is_help=True)
gate_app = typer.Typer(no_args_is_help=True)
for label, group in (
    ("config", config_app),
    ("gate", gate_app),
    ("catalog", catalog_app),
    ("registry", registry_app),
    ("ingest", ingest_app),
    ("grid", grid_app),
    ("metrics", metrics_app),
    ("verify", verify_app),
):
    app.add_typer(group, name=label)


def emit(data) -> None:
    typer.echo(json.dumps(data, ensure_ascii=False, indent=2, default=str, allow_nan=False))


@app.command()
def version() -> None:
    typer.echo(__version__)


@app.command()
def doctor(
    config: Path = Path("configs/project.yaml"),
    project_root: Path = Path("."),
    scope: str = "historical",
    ledger: Path = Path("configs/g1.yaml"),
) -> None:
    """Inspect readiness for the specified scope. ESYN and historical gates are distinct."""
    report, code = doctor_report(project_root.resolve(), config, scope, ledger)
    emit(report)
    raise typer.Exit(code)


@gate_app.command("check")
def gate_check(
    gate: str = "G1", project_root: Path = Path("."), ledger: Path = Path("configs/g1.yaml")
) -> None:
    if gate.upper() != "G1":
        raise TraceError("UNSUPPORTED_GATE", "This pre-G1 release supports G1 only", 3)
    report = gate_report(project_root.resolve(), ledger)
    emit(report)
    raise typer.Exit(0 if report["status"] == "READY_FOR_HUMAN_REVIEW" else 3)


@config_app.command("validate")
def validate(path: Path, kind: str = "project", project_root: Path = Path(".")) -> None:
    from .catalog import Query
    from .readiness import G1Ledger
    from .stage import StageBatch

    models: dict[str, type[BaseModel]] = {
        "project": Project,
        "event": Event,
        "query": Query,
        "batch": IntakeBatch,
        "stage": StageBatch,
        "g1": G1Ledger,
    }
    if kind not in models:
        raise TraceError("CONFIG_KIND", f"Supported: {', '.join(models)}")
    result = read_model(safe(project_root, path), models[kind])
    if isinstance(result, Project):
        resolve_paths(project_root, result.paths)
    emit({"status": "VALID_INTAKE", "kind": kind, "path": str(path)})


@ingest_app.command("validate")
def validate_intake(batch: Annotated[Path, typer.Option()], project_root: Path = Path(".")) -> None:
    emit(validate_batch(batch=batch, project_root=project_root))


@verify_app.command("forcing")
def check_forcing() -> None:
    """Run a shared level-profile and external water budget example (ESYN)."""
    from .forcing import synthetic_example

    emit(synthetic_example())


def main() -> None:
    try:
        app()
    except (TraceError, ValidationError, OSError, ValueError) as exc:
        if isinstance(exc, ValidationError):
            message = "; ".join(
                f"{'.'.join(map(str, e['loc']))}: {e['msg']}"
                for e in exc.errors(include_input=False)
            )
        else:
            message = str(exc)
        code = (
            exc.exit_code
            if isinstance(exc, TraceError)
            else 3
            if isinstance(exc, FileNotFoundError)
            else 2
        )
        sys.stderr.write(
            json.dumps(
                {
                    "time_utc": datetime.now(UTC).isoformat(),
                    "component": "cli",
                    "run_id": None,
                    "level": "ERROR",
                    "error_code": getattr(exc, "code", "CONFIG_OR_IO"),
                    "message": message,
                },
                ensure_ascii=False,
            )
            + "\n"
        )
        raise SystemExit(code) from exc


if __name__ == "__main__":
    main()
