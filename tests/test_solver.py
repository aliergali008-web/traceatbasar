"""Regression coverage for failure evidence and stale-output protection."""

import json
import shutil
import subprocess
import sys
from pathlib import Path

import numpy as np
import pytest

from trace_atbasar import solver
from trace_atbasar.common import TraceError


def project(root):
    (root / "configs").mkdir()
    shutil.copyfile(
        Path(__file__).parents[1] / "configs/project.yaml", root / "configs/project.yaml"
    )


def test_fresh_runs_and_failure_evidence(tmp_path, monkeypatch):
    project(tmp_path)

    def broken(argv, log, **kwargs):
        raise OSError("adapter unavailable")

    monkeypatch.setattr(solver, "run_command", broken)
    for _ in range(2):
        with pytest.raises(TraceError, match="adapter unavailable"):
            solver.verify(tmp_path, "core", Path("configs/project.yaml"))
    reports = list((tmp_path / "runs/ESYN").glob("*/report.json"))
    assert len(reports) == 2
    for report in reports:
        result = json.loads(report.read_bytes())
        assert result["status"] == "failed"
        assert result["manifest_sha256"] == solver.sha256(report.with_name("manifest.json"))


def test_preexisting_result_blocks_execution(tmp_path, monkeypatch):
    project(tmp_path)

    def injected(argv, log, env=None):
        if argv[0] == "uv":
            (Path(argv[-len(solver.CASES)]) / "sfincs_map.nc").touch()
        elif "--entrypoint" in argv:
            log.write_text(solver.BINARY_SHA + "  /usr/local/bin/sfincs\n")
        else:
            pytest.fail("Solver started with stale output")

    monkeypatch.setattr(solver, "run_command", injected)
    with pytest.raises(TraceError, match="Unexpected pre-run files"):
        solver.verify(tmp_path, "core", Path("configs/project.yaml"))


def test_solver_digest_mismatch_blocks_execution(tmp_path):
    project(tmp_path)
    config = tmp_path / "configs/project.yaml"
    config.write_text(config.read_text().replace(solver.DIGEST, "sha256:" + "0" * 64))
    with pytest.raises(TraceError, match="pinned Galibier"):
        solver.verify(tmp_path, "core", Path("configs/project.yaml"))
    assert not (tmp_path / "runs").exists()


def test_whole_ramp_rmse_scores_each_station_and_initial_sample():
    t = np.arange(0, 601, 5)
    levels = np.tile((0.50 + 0.002 * t)[:, None], (1, 5))
    levels[0, 4] += 0.22
    metrics = solver.linear_ramp_metrics(t, levels)
    assert metrics["west_y45_rmse_m"] == pytest.approx((0.02, 0.01))
    assert metrics["west_y5_rmse_m"] == (0, 0.01)
    with pytest.raises(AssertionError):
        solver.linear_ramp_metrics(t + 1, levels)


@pytest.mark.parametrize(
    ("tools", "expected"),
    [
        ({}, 3),
        ({"uv": "exit 1"}, 5),
        ({"uv": "exit 0", "docker": "echo " + solver.BINARY_SHA + "  /usr/local/bin/sfincs"}, 6),
    ],
)
def test_cli_failure_codes_and_reports(tmp_path, tools, expected):
    project(tmp_path)
    commands = tmp_path / "bin"
    commands.mkdir()
    for name, body in tools.items():
        command = commands / name
        command.write_text("#!/bin/sh\n" + body + "\n")
        command.chmod(0o755)
    import os
    import sysconfig

    process = subprocess.run(
        [
            sys.executable,
            str(Path(sysconfig.get_path("scripts")) / "trace"),
            "verify",
            "synthetic",
            "--project-root",
            str(tmp_path),
        ],
        check=False,
        env={**os.environ, "PATH": str(commands)},
        capture_output=True,
        text=True,
    )
    assert process.returncode == expected, process.stderr
    report = json.loads(next(tmp_path.glob("runs/ESYN/*/report.json")).read_text())
    assert report["status"] == "failed" and report["exit_code"] == expected
    assert report["error_code"] in process.stderr
