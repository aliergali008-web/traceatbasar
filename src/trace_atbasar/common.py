"""Shared configuration, provenance and filesystem contracts for the local Linux workspace."""

from __future__ import annotations

import hashlib
import json
import os
import tempfile
from dataclasses import dataclass
from datetime import UTC
from pathlib import Path
from typing import Annotated, Any, Literal

import yaml
from pydantic import (
    AfterValidator,
    AwareDatetime,
    BaseModel,
    ConfigDict,
    Field,
    StrictBool,
    model_validator,
)

Utc = Annotated[AwareDatetime, AfterValidator(lambda value: value.astimezone(UTC))]
Hash = Annotated[str, Field(pattern=r"^[0-9a-f]{64}$")]


class TraceError(Exception):
    def __init__(self, code: str, message: str, exit_code: int = 2) -> None:
        super().__init__(message)
        self.code = code
        self.exit_code = exit_code


class Base(BaseModel):
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False, str_min_length=1)


class UniqueLoader(yaml.SafeLoader):
    """Do not silently overwrite a previous scientific setting."""


def _mapping(loader: UniqueLoader, node: yaml.MappingNode, deep: bool = False) -> dict[str, Any]:
    result = {}
    for key_node, value_node in node.value:
        key = loader.construct_object(key_node, deep=deep)
        if not isinstance(key, str) or key in result:
            raise TraceError("AMBIGUOUS_KEY", f"Line {key_node.start_mark.line + 1}: {key!r}")
        result[key] = loader.construct_object(value_node, deep=deep)
    return result


UniqueLoader.add_constructor(yaml.resolver.BaseResolver.DEFAULT_MAPPING_TAG, _mapping)


def parse_model[M: BaseModel](payload: bytes, model: type[M]) -> M:
    try:
        data = yaml.load(payload.decode("utf-8"), Loader=UniqueLoader)
    except yaml.YAMLError as exc:
        raise TraceError("INVALID_YAML", str(exc)) from exc
    return model.model_validate(data)


def read_model[M: BaseModel](path: Path, model: type[M]) -> M:
    return parse_model(path.read_bytes(), model)


def canonical(value: Any) -> bytes:
    return json.dumps(
        value, sort_keys=True, ensure_ascii=False, separators=(",", ":"), allow_nan=False
    ).encode("utf-8")


def sha256(path: Path) -> str:
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def safe(root: Path, relative: str | Path) -> Path:
    """Resolve a project-relative path without allowing parent or symlink escapes."""
    path = Path(relative)
    if path.is_absolute() or ".." in path.parts:
        raise TraceError("PATH_ESCAPE", f"Expected relative path within root: {relative}")
    root = root.resolve()
    resolved = (root / path).resolve()
    if not resolved.is_relative_to(root):
        raise TraceError("PATH_ESCAPE", f"Path leaves its root: {relative}")
    return resolved


def atomic_write(path: Path, payload: bytes) -> None:
    """Atomically replace one file and sync parent on local Linux."""
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=".pending-")
    try:
        with os.fdopen(fd, "wb") as stream:
            stream.write(payload)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(tmp, path)
        parent = os.open(path.parent, os.O_RDONLY)
        try:
            os.fsync(parent)
        finally:
            os.close(parent)
    finally:
        Path(tmp).unlink(missing_ok=True)


class GridConfig(Base):
    horizontal_crs: Literal["EPSG:32642"]
    vertical_crs: Literal["EPSG:3855"]
    resolution_m: Annotated[float, Field(strict=True, ge=30, le=30)]
    sensitivity_resolution_m: Annotated[float, Field(strict=True, ge=60, le=60)]
    pixel_convention: Literal["PixelIsArea"]
    domain_artifact_id: str | None
    origin_xy_m: tuple[float, float] | None
    geoid_artifact_id: str | None


class Roles(Base):
    programmer_id: str
    data_lead_id: str
    reviewer_id: str | None


class Runtime(Base):
    python_version: str | None
    model_lock_sha256: Hash | None
    solver_image_tag: str
    solver_image_digest: Annotated[str, Field(pattern=r"^sha256:[0-9a-f]{64}$")] | None
    hydromt_sfincs_version: Literal["2.0.0"]
    max_workers: Annotated[int, Field(strict=True, ge=1)]
    omp_threads_per_worker: Annotated[int, Field(strict=True, ge=1)]
    measured_peak_rss_gb: Annotated[float, Field(gt=0)] | None


class PathSettings(Base):
    raw_root: str
    normalized_root: str = "data/normalized"
    derived_root: str
    registry_root: str
    model_runs_root: str
    validation_vault: str | None


class ReleasePolicy(Base):
    licence_audit_required: StrictBool
    restricted_raw_allowed_public: StrictBool
    holdout_access_before_freeze: Literal["custodian_only"]

    @model_validator(mode="after")
    def fixed_policy(self):
        if not self.licence_audit_required or self.restricted_raw_allowed_public:
            raise ValueError("Release requires licence audit and excludes restricted raw")
        return self


class Project(Base):
    schema_version: Literal["3.0"]
    project_id: Literal["TRACE_ATBASAR"]
    spec_id: Literal["TRACE_TS_003"]
    mode: Literal["development", "preregistered", "exploratory"]
    grid: GridConfig
    roles: Roles
    runtime: Runtime
    paths: PathSettings
    release: ReleasePolicy


@dataclass(frozen=True)
class Paths:
    root: Path
    raw: Path
    registry: Path
    normalized: Path
    derived: Path
    runs: Path


def resolve_paths(project_root: Path, settings: PathSettings) -> Paths:
    root = project_root.resolve()
    values = (
        settings.raw_root,
        settings.registry_root,
        settings.normalized_root,
        settings.derived_root,
        settings.model_runs_root,
    )
    paths = [safe(root, value) for value in values]
    protected = {
        "src",
        "configs",
        "schemas",
        "scripts",
        "tests",
        "docs",
        "examples",
        "containers",
        "validation-vault",
        "evidence",
    }
    for value, path in zip(values, paths, strict=True):
        parts = path.relative_to(root).parts
        if not parts or parts[0] in protected or any(part.startswith(".") for part in parts):
            raise TraceError("RESERVED_ROOT", f"Data root conflicts with project files: {value}")
        if path != root / value or (path.exists() and not path.is_dir()):
            raise TraceError("INVALID_ROOT", f"Expected a directory without symlinks: {value}")
    for i, path in enumerate(paths):
        if any(
            path.is_relative_to(other) or other.is_relative_to(path) for other in paths[i + 1 :]
        ):
            raise TraceError(
                "ROOT_OVERLAP", "Raw, normalized, derived, registry and runs must be disjoint"
            )
    if settings.validation_vault is not None:
        # Only check lexical location. Never enumerate or open restricted paths.
        vault = Path(settings.validation_vault)
        if (
            not vault.is_absolute()
            or ".." in vault.parts
            or vault.is_relative_to(root)
            or root.is_relative_to(vault)
        ):
            raise TraceError("VAULT_SEPARATION", "Vault must be outside the model workspace", 4)
    return Paths(root, *paths)


def project_paths(project_root: Path, config: Path = Path("configs/project.yaml")) -> Paths:
    return resolve_paths(project_root, read_model(safe(project_root, config), Project).paths)
