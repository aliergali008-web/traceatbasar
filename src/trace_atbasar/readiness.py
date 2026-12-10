"""Environment checks and evidence needed to convene the G1 review."""

import os
import platform
import shutil
import tomllib
from importlib import metadata
from pathlib import Path
from typing import Literal

from pydantic import Field, model_validator

from .common import Base, Hash, Project, TraceError, Utc, read_model, resolve_paths, safe, sha256


class CoreLock(Base):
    uv_lock_sha256: Hash


class Receipt(Base):
    """An open, vetted extract or custodian receipt. Never point at a held-out product."""

    path: str
    sha256: Hash
    holder: str
    issued_at_utc: Utc


class IntakeCondition(Base):
    state: Literal["PENDING", "DOCUMENTED", "BLOCKED"]
    receipts: list[Receipt] = Field(default_factory=list)
    note: str

    @model_validator(mode="after")
    def requires_document(self):
        if self.state == "DOCUMENTED" and not self.receipts:
            raise ValueError("DOCUMENTED requires at least one verifiable receipt")
        return self


class G1Ledger(Base):
    gate: Literal["G1"]
    prior_knowledge_and_roles: IntakeCondition
    scene_metadata: IntakeCondition
    independent_qa_route: IntakeCondition
    station_zero_series_reply: IntakeCondition
    historical_controls_inventory: IntakeCondition
    rights_and_delivery: IntakeCondition


def gate_report(root: Path, ledger_path: Path) -> dict:
    ledger = read_model(safe(root, ledger_path), G1Ledger)
    conditions = {}
    for name in type(ledger).model_fields:
        if name == "gate":
            continue
        entry = getattr(ledger, name)
        for item in entry.receipts:
            # Only non-spatial open receipts are checked. The vault is never inspected.
            path = safe(root, item.path)
            if not path.is_relative_to(root.resolve() / "evidence/open"):
                raise TraceError("RECEIPT_PATH", "Use a vetted receipt under evidence/open", 4)
            if not path.is_file() or sha256(path) != item.sha256:
                raise TraceError("EVIDENCE_INTEGRITY", f"Missing or altered receipt for {name}", 6)
        conditions[name] = {
            "state": entry.state,
            "note": entry.note,
            "verified_receipts": len(entry.receipts),
        }
    states = {item["state"] for item in conditions.values()}
    status = (
        "BLOCKED"
        if "BLOCKED" in states
        else ("PENDING" if "PENDING" in states else "READY_FOR_HUMAN_REVIEW")
    )
    return {
        "gate": "G1",
        "status": status,
        "conditions": conditions,
        "historical_run_authorized": False,
    }


def doctor_report(root: Path, config: Path, scope: str, ledger: Path) -> tuple[dict, int]:
    project = read_model(safe(root, config), Project)
    paths = resolve_paths(root, project.paths)
    if scope not in {"synthetic", "historical"}:
        raise TraceError("DOCTOR_SCOPE", "Use --scope synthetic or historical")
    checks = {}
    for name in ("raw", "normalized", "derived", "registry", "runs"):
        path = getattr(paths, name)
        while not path.exists():
            path = path.parent
        checks[f"{name}_accessible"] = os.access(path, os.R_OK | os.W_OK | os.X_OK)
    versions: dict[str, str | None] = {}
    for package in (
        "pyarrow",
        "pydantic",
        "PyYAML",
        "tzdata",
        "numpy",
        "rasterio",
        "pyproj",
        "netCDF4",
        "typer",
        "httpx",
        "filelock",
        "shapely",
    ):
        try:
            versions[package] = metadata.version(package)
        except metadata.PackageNotFoundError:
            versions[package] = None
    checks["python_3_12"] = platform.python_version_tuple()[:2] == ("3", "12")
    checks["core_packages_installed"] = all(versions.values())
    lock = safe(root, "uv.lock")
    lock_hash = sha256(lock) if lock.is_file() else None
    checks["core_lock_present"] = bool(lock_hash)
    receipt_path = safe(root, "evidence/open/core-lock.json")
    expected = read_model(receipt_path, CoreLock).uv_lock_sha256 if receipt_path.is_file() else None
    checks["core_lock_matches_release"] = bool(expected and expected == lock_hash)
    if lock_hash:
        with lock.open("rb") as handle:
            packages = tomllib.load(handle).get("package", [])
        locked = {(str(pkg["name"]).lower(), pkg["version"]) for pkg in packages}
        checks["core_versions_match_lock"] = all(
            (name.lower(), ver) in locked for name, ver in versions.items()
        )
    ready = all(checks.values())
    report = {
        "scope": scope,
        "synthetic_python_ready": ready,
        "checks": checks,
        "python": platform.python_version(),
        "package_versions": versions,
        "lock_sha256": lock_hash,
        "disk_free_bytes": shutil.disk_usage(root).free,
        "docker_cli_found": bool(shutil.which("docker")),
        "solver_image_digest_configured": project.runtime.solver_image_digest,
        "solver_execution": "USE_VERIFY_SYNTHETIC",
        "geoid_and_datum": "NOT_VERIFIED",
        "holdout_os_separation": "NOT_VERIFIED",
        "historical_run_authorized": False,
    }
    if scope == "historical":
        report["gate_review"] = gate_report(root, ledger)
    return report, (3 if not ready or scope == "historical" else 0)
