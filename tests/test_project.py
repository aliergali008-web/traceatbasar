import json
import shutil
import subprocess
import sys
from pathlib import Path

import pytest
import yaml
from pydantic import ValidationError

from trace_atbasar.common import Project, TraceError, parse_model, project_paths, read_model
from trace_atbasar.readiness import doctor_report, gate_report

ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture
def root(tmp_path):
    for folder in ["configs", "evidence/open"]:
        shutil.copytree(ROOT / folder, tmp_path / folder)
    shutil.copy(ROOT / "uv.lock", tmp_path)
    return tmp_path


def test_competing_or_unsafe_yaml_is_rejected():
    for payload in (b"project_id: A\nproject_id: B", b"!!python/name:dummy.method"):
        with pytest.raises(TraceError):
            parse_model(payload, Project)
    valid = read_model(ROOT / "configs/project.yaml", Project).model_dump()
    for field in ("unexpected", "resolution_m"):
        with pytest.raises(ValidationError):
            Project.model_validate({**valid, "grid": {**valid["grid"], field: None}})


def test_doctor_distinguishes_synthetic_readiness_and_historical_evidence(root):
    config = Path("configs/project.yaml")
    ledger = Path("configs/g1.yaml")
    assert doctor_report(root, config, "synthetic", ledger)[1] == 0
    report, status = doctor_report(root, config, "historical", ledger)
    assert status == 3 and report["gate_review"]["status"] == "PENDING"
    assert report["gate_review"]["conditions"]["scene_metadata"]["verified_receipts"] >= 1


def test_corrupt_lock_receipt_is_reported_without_traceback(root):
    (root / "evidence/open/core-lock.json").write_text("{}")
    result = subprocess.run(
        [
            sys.executable,
            "-m",
            "trace_atbasar.cli",
            "doctor",
            "--scope",
            "synthetic",
            "--project-root",
            str(root),
        ],
        check=False,
        capture_output=True,
        text=True,
    )
    assert result.returncode == 2
    assert json.loads(result.stderr)["error_code"] == "CONFIG_OR_IO"


def test_receipt_tampering_does_not_advance_the_gate(root):
    (root / "evidence/open/asf-e2017-control.json").write_text("replaced")
    with pytest.raises(TraceError) as failure:
        gate_report(root, Path("configs/g1.yaml"))
    assert failure.value.exit_code == 6


def test_evidence_complete_means_review_only(root):
    p = root / "configs/g1.yaml"
    g = yaml.safe_load(p.read_text())
    for key in set(g) - {"gate"}:
        g[key] = g["scene_metadata"]
    p.write_text(yaml.safe_dump(g))
    result = gate_report(root, Path("configs/g1.yaml"))
    assert result["status"] == "READY_FOR_HUMAN_REVIEW"
    assert result["historical_run_authorized"] is False


@pytest.mark.parametrize("path", ["..", "src/package", "data/raw/derived", ".git/new", "/tmp/out"])
def test_scientific_roots_disjoint_and_bounded(root, path):
    p = root / "configs/project.yaml"
    data = yaml.safe_load(p.read_text())
    data["paths"]["derived_root"] = path
    p.write_text(yaml.safe_dump(data))
    with pytest.raises(TraceError):
        project_paths(root)
