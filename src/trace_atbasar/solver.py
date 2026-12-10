"""Independently scored, fresh 40-cell SFINCS experiments on artificial data."""

import json
import os
import shutil
import subprocess
import tempfile
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import numpy as np
from netCDF4 import Dataset

from .common import Project, TraceError, atomic_write, project_paths, read_model, safe, sha256

DIGEST = "sha256:4301bffc74f3cb3f334be5d21aa75dfe5742a16c9838942cdfc2f870859fb404"
IMAGE = "deltares/sfincs-cpu@" + DIGEST
BINARY_SHA = "72b05c4922ef12c686ea6ea17654ccaf7dad292118d71126b22e5432d8c5cacf"
FIXTURES = Path(__file__).parent / "fixtures"
CASES = ("still", "withdrawal", "ridge", "linear_ramp")


def prepare(folder: Path) -> None:
    folder.mkdir()
    case = folder.name
    suffixes = ["inp", "dep", "msk", "obs"] + (
        ["bnd", "bzs"] if case in ("ridge", "linear_ramp") else []
    )
    for suffix in suffixes:
        name = f"sfincs.{suffix}"
        shutil.copyfile(FIXTURES / "solver" / name, folder / name)
    config = folder / "sfincs.inp"
    settings = config.read_text() + "epsg = 3857\n"
    if case in ("still", "withdrawal"):
        settings = (
            "\n".join(s for s in settings.splitlines() if not s.startswith(("bndfile", "bzsfile")))
            + "\n"
        )
        settings = settings.replace("zsini = 0\n", "zsini = 1\n")
        np.savetxt(folder / "sfincs.msk", np.ones((5, 8), dtype=int), fmt="%d")
    if case == "withdrawal":
        settings += "srcfile = sfincs.src\ndisfile = sfincs.dis\n"
        (folder / "sfincs.src").write_text("45 25\n")
        (folder / "sfincs.dis").write_text("0 -0.1\n600 -0.1\n")
    if case == "linear_ramp":
        settings = settings.replace("zsini = 0\n", "zsini = 0.5\n") + "dtmax = 0.5\n"
        np.savetxt(folder / "sfincs.dep", np.zeros((5, 8)), fmt="%d")
        (folder / "sfincs.bzs").write_text("0 0.50\n600 1.70\n")
        (folder / "sfincs.obs").write_text("".join(f"5 {y} 'west_{y}'\n" for y in range(5, 50, 10)))
    config.write_text(settings)


def numeric(variable):
    values = np.ma.asarray(variable[:], dtype=float).filled(np.nan)
    if not np.isfinite(values).all():
        raise ValueError(f"Invalid values in {variable.name}")
    return values


def timeline(ds, step):
    time = numeric(ds["time"])
    if ds["time"].units != "seconds since 2000-01-01 00:00:00":
        raise ValueError("Unexpected solver time reference")
    np.testing.assert_array_equal(time, np.arange(0, 601, step))
    return time


def linear_ramp_metrics(t, levels):
    """Score each boundary cell on the original history clock, including initialization."""
    np.testing.assert_array_equal(t, np.arange(0, 601, 5))
    if levels.shape != (121, 5) or not np.isfinite(levels).all():
        raise ValueError("Expected all 605 boundary observations")
    residual = levels - (0.50 + 0.002 * t[:, None])
    return {
        f"west_y{y}_rmse_m": (error, 0.01)
        for y, error in zip(range(5, 50, 10), np.sqrt(np.mean(residual**2, axis=0)), strict=True)
    }


def score(folder: Path):
    metrics = {}
    diagnostic = {}
    with Dataset(folder / "sfincs_map.nc") as ds:
        t = timeline(ds, 10)
        if numeric(ds["status"]).tolist() != [0]:
            raise ValueError("SFINCS reported unsuccessful completion")
        if folder.name in ("still", "withdrawal"):
            h = numeric(ds["h"])
            if h.shape != (61, 5, 8):
                raise ValueError("Wrong depth map shape")
            bed = np.loadtxt(folder / "sfincs.dep")
            volume = h.sum(axis=(1, 2)) * 100.0
            expected = 100 * (1.0 - bed).sum()
            if folder.name == "still":
                metrics["max_stage_drift_m"] = (np.max(abs(h + bed - 1)), 1e-5)
                metrics["max_storage_error_m3"] = (np.max(abs(volume - expected)), 0.01)
            else:
                residual = volume - (expected - 0.1 * t)
                metrics["max_storage_error_m3"] = (np.max(abs(residual)), 0.25)
                metrics["final_storage_error_m3"] = (abs(residual[-1]), 0.10)
                metrics["storage_rmse_m3"] = (np.sqrt(np.mean(residual**2)), 0.25)
                diagnostic["final_signed_storage_residual_m3"] = float(residual[-1])
                diagnostic["net_storage_change_m3"] = float(volume[-1] - volume[0])
                diagnostic["prescribed_withdrawal_m3"] = -60.0
    with Dataset(folder / "sfincs_his.nc") as ds:
        t = timeline(ds, 5)
        if folder.name == "linear_ramp":
            np.testing.assert_array_equal(numeric(ds["point_x"]), np.full(5, 5))
            np.testing.assert_array_equal(numeric(ds["point_y"]), np.arange(5, 50, 10))
            variable = ds["point_zs"]
            levels = np.moveaxis(numeric(variable), variable.dimensions.index("time"), 0)
            metrics.update(linear_ramp_metrics(t, levels))
        if folder.name == "ridge":
            np.testing.assert_array_equal(numeric(ds["point_x"]), [5, 45])
            np.testing.assert_array_equal(numeric(ds["point_y"]), [25, 25])
            levels = numeric(ds["point_zs"])
            depths = numeric(ds["point_h"])
            axis = ds["point_zs"].dimensions.index("time")
            boundary = np.moveaxis(levels, axis, 0)[:, 0]
            plain = np.moveaxis(depths, ds["point_h"].dimensions.index("time"), 0)[:, 1]
            reference = np.loadtxt(FIXTURES / "solver" / "sfincs.bzs")
            residual = boundary - np.interp(t, *reference.T)
            metrics["boundary_max_abs_error_after_10s_m"] = (np.max(abs(residual[t >= 10])), 0.02)
            for start, end in [(10, 30), (120, 160), (300, 360)]:
                selected = residual[(t >= start) & (t <= end)]
                metrics[f"ramp_{start}_{end}_rmse_m"] = (np.sqrt(np.mean(selected**2)), 0.02)
            metrics["pre_crest_peak_depth_m"] = (plain[t <= 120].max(), 0.001)
            peak = plain[(t >= 160) & (t <= 300)].max()
            metrics["post_crest_shortfall_below_0.05m"] = (max(0.05 - peak, 0), 0)
    return {
        name: {"value": float(value), "maximum": limit, "passed": bool(value <= limit)}
        for name, (value, limit) in metrics.items()
    }, diagnostic


def snapshot(folder):
    return {p.name: sha256(p) for p in sorted(folder.iterdir()) if p.is_file()}


def run_command(argv, log, env=None, timeout=600):
    with log.open("xb") as stream:
        try:
            result = subprocess.run(
                argv, stdout=stream, stderr=subprocess.STDOUT, env=env, timeout=timeout, check=False
            )
        except FileNotFoundError as exc:
            raise TraceError("SYNTHETIC_PREREQUISITE", f"Missing executable {argv[0]}", 3) from exc
        except (OSError, subprocess.TimeoutExpired) as exc:
            raise TraceError(
                "SYNTHETIC_EXECUTION", f"{argv[0]} could not complete: {exc}", 5
            ) from exc
    if result.returncode:
        code, number = "SYNTHETIC_EXECUTION", 5
        if argv[0] == "docker" and result.returncode == 125:
            detail = log.read_text(errors="replace").lower()
            if any(
                text in detail
                for text in (
                    "cannot connect to the docker daemon",
                    "failed to connect to the docker api",
                    "no such image",
                )
            ):
                code, number = "SYNTHETIC_PREREQUISITE", 3
        if argv[0] == "uv" and result.returncode == 6:
            code, number = "SYNTHETIC_INTEGRITY", 6
        raise TraceError(code, f"{argv[0]} exited {result.returncode}. See {log}", number)


def verify(project_root: Path, suite: str, config: Path) -> Path:
    if suite != "core":
        raise TraceError("UNKNOWN_SUITE", f"Unknown synthetic suite {suite!r}")
    settings = read_model(safe(project_root, config), Project).runtime
    if settings.solver_image_digest != DIGEST or settings.omp_threads_per_worker != 1:
        raise TraceError(
            "SOLVER_PIN", "Core requires the pinned Galibier digest and one OMP thread"
        )
    parent = safe(project_paths(project_root, config).runs, "ESYN")
    parent.mkdir(parents=True, exist_ok=True)
    run = Path(tempfile.mkdtemp(prefix="core-", dir=parent))
    adapter = FIXTURES / "adapter"
    manifest: dict[str, Any] = {
        "event": "ESYN",
        "suite": suite,
        "run_id": run.name,
        "image": IMAGE,
        "solver_binary_sha256": BINARY_SHA,
        "omp_threads": 1,
        "hydromt_sfincs": "2.0.0",
        "hydromt": "1.4.1",
        "adapter_lock_sha256": sha256(adapter / "uv.lock"),
        "started_at": datetime.now(UTC).isoformat(),
        "adapter_script_sha256": sha256(adapter / "prepare.py"),
        "verification_script_sha256": sha256(Path(__file__)),
        "source_inputs": snapshot(FIXTURES / "solver"),
        "config_sha256": sha256(safe(project_root, config)),
        "inputs": {},
        "linear_ramp_design": {
            "interval_s": [0, 600],
            "history_interval_s": 5,
            "internal_dt_max_s": 0.5,
            "stage_start_m": 0.50,
            "stage_end_m": 1.70,
            "cells": 5,
            "samples_per_cell": 121,
            "per_cell_rmse_limit_m": 0.01,
        },
    }
    report: dict[str, Any] = {"status": "failed", "cases": {}, "event": "ESYN", "suite": suite}

    def write(name, payload):
        atomic_write(run / name, (json.dumps(payload, indent=2, allow_nan=False) + "\n").encode())

    write("manifest.json", manifest)
    try:
        phase = "prepare"
        folders = [run / case for case in CASES]
        for folder in folders:
            prepare(folder)
        prepared_files = {folder: set(snapshot(folder)) for folder in folders}
        run_command(
            [
                "uv",
                "run",
                "--isolated",
                "--locked",
                "--project",
                str(adapter),
                "python",
                str(adapter / "prepare.py"),
                *map(str, folders),
            ],
            run / "adapter.log",
        )
        docker = [
            "docker",
            "--host=unix:///var/run/docker.sock",
            "run",
            "--rm",
            "--platform",
            "linux/amd64",
            "--network",
            "none",
        ]
        env = os.environ.copy()
        for key in [
            "DOCKER_HOST",
            "DOCKER_CONTEXT",
            "DOCKER_TLS",
            "DOCKER_TLS_VERIFY",
            "DOCKER_CERT_PATH",
        ]:
            env.pop(key, None)
        checksum = run / "executable.log"
        run_command(
            [*docker, "--entrypoint", "sha256sum", IMAGE, "/usr/local/bin/sfincs"], checksum, env
        )
        phase = "verification"
        if checksum.read_text().splitlines()[-1].split() != [BINARY_SHA, "/usr/local/bin/sfincs"]:
            raise ValueError("Unexpected solver executable digest")
        for folder in folders:
            inputs = snapshot(folder)
            if set(inputs) != prepared_files[folder]:
                raise ValueError(f"Unexpected pre-run files for {folder.name}")
            manifest["inputs"][folder.name] = inputs
            write("manifest.json", manifest)
            run_command(
                [
                    *docker,
                    "--env",
                    "OMP_NUM_THREADS=1",
                    "--mount",
                    f"type=bind,src={folder},dst=/data",
                    "-w",
                    "/data",
                    IMAGE,
                ],
                run / f"{folder.name}.log",
                env,
            )
            if any(sha256(folder / name) != digest for name, digest in inputs.items()):
                raise ValueError(f"Solver modified {folder.name} inputs")
            log = (folder / "sfincs.log").read_text()
            if "v2.4.0 Galibier Release" not in log or "Simulation finished" not in log:
                raise ValueError("Missing pinned solver completion signature")
            metrics, diagnostics = score(folder)
            report["cases"][folder.name] = {
                "metrics": metrics,
                "diagnostics": diagnostics,
                "outputs": {
                    name: sha256(folder / name)
                    for name in ("sfincs_map.nc", "sfincs_his.nc", "sfincs.log")
                },
            }
            if not all(item["passed"] for item in metrics.values()):
                raise ValueError(f"{folder.name} exceeded tolerance")
        report["status"] = "passed"
        report["exit_code"] = 0
    except Exception as exc:
        if isinstance(exc, TraceError):
            code, number = exc.code, exc.exit_code
        elif phase == "verification":
            code, number = "SYNTHETIC_INTEGRITY", 6
        else:
            code, number = "SYNTHETIC_EXECUTION", 5
        report.update(error=str(exc), error_code=code, exit_code=number)
        raise TraceError(code, f"{exc}. Evidence: {run}", number) from exc
    finally:
        report["finished_at"] = datetime.now(UTC).isoformat()
        report["manifest_sha256"] = sha256(run / "manifest.json")
        write("report.json", report)
    return run
