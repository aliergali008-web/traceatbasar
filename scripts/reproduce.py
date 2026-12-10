"""Run the pre-G1 acceptance example through the installed CLI in a clean data root."""

import argparse
import json
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import Any


def miniature(source: Path, workspace: Path, *, solver: bool) -> dict[str, Any]:
    for directory in ("configs", "examples", "evidence/open"):
        shutil.copytree(source / directory, workspace / directory)
    shutil.copy2(source / "uv.lock", workspace)

    def run(*args: str, status: int = 0) -> str:
        proc = subprocess.run(
            [sys.executable, "-m", "trace_atbasar.cli", *args],
            cwd=workspace,
            capture_output=True,
            text=True,
            check=False,
            timeout=600,
        )
        if proc.returncode != status:
            raise RuntimeError(f"trace {' '.join(args)}: {proc.returncode}\n{proc.stderr}")
        return proc.stdout.strip()

    synthetic = json.loads(run("doctor", "--scope", "synthetic"))
    gate = json.loads(run("gate", "check", "--gate", "G1", status=3))
    run("registry", "ingest", "--batch", "examples/registry-batch/batch.yaml")
    run("registry", "check")
    args = ("ingest", "stage", "--batch", "examples/synthetic_stage.yaml")
    bundle = run(*args)
    repeated = run(*args)
    rows = json.loads(run("ingest", "inspect", "--rows"))["rows"]
    actual = [row["stage_abs_m"] for row in rows]
    grid = json.loads(Path(run("grid", "build", "--event", "ESYN")).read_bytes())
    eo = run("grid", "verify-aggregation")
    stats = json.loads(run("metrics", "syn"))
    forcing = json.loads(run("verify", "forcing"))
    if (
        not synthetic["synthetic_python_ready"]
        or gate["status"] != "PENDING"
        or bundle != repeated
        or actual != [101.2, 101.7, 102.2]
        or not all(row["synthetic"] for row in rows)
        or grid["event"] != "ESYN"
        or stats["formal_score"] is not False
        or forcing["balance"]["absolute_residual_m3"] != 0
    ):
        raise RuntimeError("Reference example did not match its scientific contract")
    result = {
        "version": run("version"),
        "clean_workspace": True,
        "event": "ESYN",
        "stage_abs_m": actual,
        "stage_retry_identical_bundle": bundle == repeated,
        "grid_cell_areas_m2": [g["resolution"] ** 2 for g in grid["grids"]],
        "eo_aggregation": json.loads(eo),
        "forcing_balance": forcing["balance"],
        "metrics_example_outcome": stats["h1a_design_check"]["status"],
        "g1": gate["status"],
        "solver": "not_requested",
    }
    if solver:
        report = json.loads(Path(run("verify", "synthetic", "--suite", "core")).read_text())
        if report["status"] != "passed" or report["event"] != "ESYN":
            raise RuntimeError("Unexpected ESYN solver report")
        result["solver"] = report
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--solver", action="store_true", help="also execute the pinned CPU image")
    args = parser.parse_args()
    with tempfile.TemporaryDirectory(prefix="trace-reproduce-") as temp:
        print(
            json.dumps(
                miniature(Path(__file__).resolve().parents[1], Path(temp), solver=args.solver),
                indent=2,
                ensure_ascii=False,
            )
        )


if __name__ == "__main__":
    main()
