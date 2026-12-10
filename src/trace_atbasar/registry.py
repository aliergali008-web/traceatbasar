"""Immutable source, asset and event registries with a single atomic commit point."""

import hashlib
import json
import os
import tempfile
from pathlib import Path
from typing import Annotated, Literal, Self

import pyarrow as pa
import pyarrow.parquet as pq
from filelock import FileLock
from pydantic import Field, StrictBool, StringConstraints, model_validator

from .common import Base, Hash, Paths, TraceError, Utc, atomic_write, canonical, safe, sha256

Id = Annotated[str, StringConstraints(min_length=1, max_length=256)]
Access = Literal["PUBLIC", "RESTRICTED", "HOLDOUT"]


def fail(code: str, message: str):
    raise TraceError(code, message, 4 if code in {"RIGHTS_DENIED", "HOLDOUT_DENIED"} else 2)


class Interval(Base):
    start_utc: Utc | None = None
    end_utc: Utc | None = None

    @model_validator(mode="after")
    def ordered(self) -> Self:
        if self.start_utc and self.end_utc and self.start_utc > self.end_utc:
            raise ValueError("start_utc must precede end_utc")
        return self


class Source(Base):
    schema_version: Literal["3.0"] = "3.0"
    source_id: Id
    provider: Id
    title: str = Field(min_length=1)
    original_url: str | None = None
    archival_reference: str | None = None
    received_at_utc: Utc
    observed_at: Utc | None = None
    validity: Interval | None = None
    licence_text_reference: str | None = None
    analysis_allowed: StrictBool | None = None
    derivative_release_allowed: StrictBool | None = None
    raw_release_allowed: StrictBool | None = None
    attribution: str
    access_class: Access
    sha256: Hash
    supersedes_id: Id | None = None

    @model_validator(mode="after")
    def has_origin(self) -> Self:
        if not self.original_url and not self.archival_reference:
            raise ValueError("A source needs an original URL or archival reference")
        return self


class Asset(Base):
    schema_version: Literal["3.0"] = "3.0"
    asset_id: Id
    source_id: Id
    relative_path: str
    sha256: Hash
    byte_count: int = Field(ge=0)
    asset_type: Literal["metadata", "engineering", "stage", "eo_pixels", "synthetic"]
    event_ids: list[Id] = Field(default_factory=list)
    access_class: Access
    status: Literal["REGISTERED", "ACCEPTED"]
    units: str | None = None
    height_system: str | None = None
    source_locator: Id

    @property
    def raw_path(self) -> str:
        return self.relative_path


class Observation(Base):
    primary_sensor: str | None = None
    selected_scene_id: Id | None = None
    acquisition_time_rule: str | None = None
    protocol_id: Id | None = None
    quality_status: Literal["PENDING", "PASS", "FAIL"]
    reference_pixels_access: Literal["OPEN_DEVELOPMENT", "SEALED", "RELEASED"]


class Calibration(Base):
    source_event: Literal["E2017"]
    fit_gauge_offset: Literal[False]
    fit_arm_specific_profile: Literal[False]
    fit_lateral_volume_to_holdout: Literal[False]


class Event(Base):
    schema_version: Literal["3.0", "3.1"] = "3.0"
    event_id: Id
    event_version_id: Id | None = None
    parent_event_version_id: Id | None = None
    role: Id
    station_version_id: Id | None = None
    datum_tie_id: Id | None = None
    stage_artifact_id: Id | None = None
    geometry_artifact_id: Id | None = None
    controls_artifact_id: Id | None = None
    boundary_artifact_id: Id | None = None
    lateral_package_id: Id | None = None
    lateral_regime: Id
    initial_state_artifact_id: Id | None = None
    simulation: Interval
    observation: Observation
    calibration: Calibration

    @model_validator(mode="after")
    def verify_role(self) -> Self:
        roles = {"E2017": "development", "E2024": "primary_confirmatory", "E2025": "secondary"}
        if self.event_id in roles and self.role != roles[self.event_id]:
            raise ValueError("Historical event role conflicts with the protocol")
        if (
            self.event_id in {"E2024", "E2025"}
            and self.observation.reference_pixels_access == "OPEN_DEVELOPMENT"
        ):
            raise ValueError("Holdout observations cannot have development access")
        return self

    def versioned(self) -> Self:
        if self.event_version_id:
            return self
        digest = hashlib.sha256(canonical(self.model_dump(mode="json"))).hexdigest()
        return self.model_copy(update={"event_version_id": f"ev-{digest}"})


class IntakeBatch(Base):
    schema_version: Literal["3.0", "3.1"] = "3.0"
    batch_id: Id
    sources: list[Source] = Field(default_factory=list)
    assets: list[Asset] = Field(default_factory=list)
    events: list[Event] = Field(default_factory=list)


MODELS: dict[str, type[Base]] = {"sources": Source, "assets": Asset, "events": Event}
KEYS = {"sources": "source_id", "assets": "asset_id", "events": "event_version_id"}


def arrow_contract(model):
    """Translate the closed JSON model contract to native Arrow column types."""
    spec = model.model_json_schema()

    def field(name, node, required):
        if "anyOf" in node:
            choices = [item for item in node["anyOf"] if item.get("type") != "null"]
            return field(name, choices[0], False)
        if "$ref" in node:
            node = spec["$defs"][node["$ref"].rsplit("/", 1)[-1]]
        kind = node.get("type")
        if kind == "object":
            dtype = pa.struct(
                [field(k, v, k in node.get("required", ())) for k, v in node["properties"].items()]
            )
        elif kind == "array":
            dtype = pa.list_(field("element", node["items"], True))
        else:
            dtype = {"boolean": pa.bool_(), "integer": pa.int64(), "string": pa.string()}[kind]
            if node.get("format") == "date-time":
                dtype = pa.timestamp("us", tz="UTC")
        return pa.field(name, dtype, nullable=not required)

    return pa.schema(
        [field(k, v, k in spec.get("required", ())) for k, v in spec["properties"].items()]
    )


SCHEMAS = {name: arrow_contract(model) for name, model in MODELS.items()}


def digest(data):
    return hashlib.sha256(canonical(data)).hexdigest()


def load(paths):
    registry = paths.registry
    pointer = registry / "CURRENT"
    rows: dict[str, dict[str, Base]] = {name: {} for name in MODELS}
    if not pointer.exists():
        if (registry / "current.json").exists():
            fail(
                "REGISTRY_MIGRATION",
                "Import the legacy current.json generation with registry migrate first.",
            )
        if any((registry / f"{name}.parquet").exists() for name in MODELS):
            fail("REGISTRY_MIGRATION", "Import legacy tables with registry migrate first")
        return None, rows
    if pointer.is_symlink():
        fail("REGISTRY_CORRUPT", "Generation pointer must be a regular file")
    version = pointer.read_text().strip()
    if len(version) != 64 or any(c not in "0123456789abcdef" for c in version):
        fail("REGISTRY_CORRUPT", "Invalid generation pointer")
    base = safe(registry, f"generations/{version}")
    manifest = json.loads(safe(base, "manifest.json").read_bytes())
    if digest(manifest) != version:
        fail("REGISTRY_CORRUPT", "Manifest checksum mismatch")
    if (
        not isinstance(manifest, dict)
        or manifest.get("format") != 1
        or not isinstance(manifest.get("tables"), dict)
        or set(manifest["tables"]) != set(MODELS)
    ):
        fail("REGISTRY_CORRUPT", "Unsupported or incomplete registry manifest")
    for name, model in MODELS.items():
        file = safe(base, f"{name}.parquet")
        if sha256(file) != manifest["tables"][name]:
            fail("REGISTRY_CORRUPT", f"{name} table checksum mismatch")
        table = pq.read_table(file)
        if not table.schema.equals(SCHEMAS[name]):
            fail("REGISTRY_CORRUPT", f"{name} Arrow schema mismatch")
        for row in table.to_pylist():
            record = model.model_validate(row)
            key = getattr(record, KEYS[name])
            if not key or key in rows[name]:
                fail("REGISTRY_CORRUPT", f"Invalid key in {name}")
            rows[name][key] = record
    return version, rows


def admit(source, asset):
    if (
        source.access_class == "HOLDOUT"
        or asset.access_class == "HOLDOUT"
        or (asset.asset_type == "eo_pixels" and any(e != "E2017" for e in asset.event_ids))
    ):
        fail("HOLDOUT_DENIED", f"Sealed asset {asset.asset_id}")
    if asset.asset_type == "eo_pixels" and not asset.event_ids:
        fail("HOLDOUT_DENIED", "EO pixels need an explicit development event")
    if asset.status == "ACCEPTED" and (
        source.analysis_allowed is not True or not source.licence_text_reference
    ):
        fail("RIGHTS_DENIED", f"Analysis permission missing for {source.source_id}")
    if source.access_class == "RESTRICTED" and asset.access_class == "PUBLIC":
        fail("RIGHTS_DENIED", "Asset downgrades source access")


def raw_file(paths, asset):
    root = paths.raw
    rel = Path(asset.relative_path)
    if rel.is_absolute() or ".." in rel.parts:
        fail("RAW_PATH", "Raw path must be project relative")
    project = paths.root
    target = safe(project, str(rel))
    if target != project / rel or not target.is_relative_to(root.resolve()):
        fail("RAW_PATH", f"{asset.asset_id} is outside raw_root")
    return target


def verify(paths, asset):
    path = raw_file(paths, asset)
    if (
        not path.is_file()
        or path.stat().st_size != asset.byte_count
        or sha256(path) != asset.sha256
    ):
        fail("ASSET_HASH", f"Size or digest mismatch for {asset.asset_id}")
    return path


def merge(rows, batch):
    pending = []
    for name in MODELS:
        for incoming in getattr(batch, name):
            record = incoming.versioned() if name == "events" else incoming
            key = getattr(record, KEYS[name])
            previous = rows[name].get(key)
            if previous and previous != record:
                fail("IMMUTABLE_CONFLICT", f"{name} key {key} already has different content")
            rows[name][key] = record
            if name == "assets":
                pending.append(record)
    for source in rows["sources"].values():
        seen = {source.source_id}
        parent = source.supersedes_id
        while parent:
            if parent in seen or parent not in rows["sources"]:
                fail("SOURCE_LINEAGE", f"Invalid source lineage for {source.source_id}")
            seen.add(parent)
            parent = rows["sources"][parent].supersedes_id
    children = set()
    for event in rows["events"].values():
        link = (event.event_id, event.parent_event_version_id)
        if link in children:
            fail("EVENT_LINEAGE", f"Competing revisions for {event.event_id}")
        children.add(link)
        seen = {event.event_version_id}
        parent = event.parent_event_version_id
        while parent:
            ancestor = rows["events"].get(parent)
            if not ancestor or ancestor.event_id != event.event_id or parent in seen:
                fail("EVENT_LINEAGE", f"Invalid parent of {event.event_version_id}")
            seen.add(parent)
            parent = ancestor.parent_event_version_id
    event_ids = {e.event_id for e in rows["events"].values()}
    file_identities: dict[Path, tuple[str, int]] = {}
    source_digests: dict[str, set[str]] = {}
    for asset in rows["assets"].values():
        identity = (asset.sha256, asset.byte_count)
        path = Path(asset.relative_path)
        if file_identities.setdefault(path, identity) != identity:
            fail("IMMUTABLE_CONFLICT", f"Raw path has conflicting byte identity: {path}")
        source = rows["sources"].get(asset.source_id)
        if not source or set(asset.event_ids) - event_ids:
            fail("REFERENCE", f"Unknown source or event for {asset.asset_id}")
        admit(source, asset)
        source_digests.setdefault(source.source_id, set()).add(asset.sha256)
    for source_id, hashes in source_digests.items():
        if rows["sources"][source_id].sha256 not in hashes:
            fail("SOURCE_HASH", f"Provide a registered original asset matching source {source_id}")
    return pending


def sync_dir(path):
    fd = os.open(path, os.O_RDONLY | os.O_DIRECTORY)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


def publish(registry, parent, rows):
    generations = registry / "generations"
    generations.mkdir(exist_ok=True)
    with tempfile.TemporaryDirectory(dir=generations) as tmp:
        stage = Path(tmp) / "stage"
        stage.mkdir()
        tables = {}
        for name, records in rows.items():
            file = stage / f"{name}.parquet"
            data = [records[key].model_dump() for key in sorted(records)]
            pq.write_table(pa.Table.from_pylist(data, schema=SCHEMAS[name]), file)
            tables[name] = sha256(file)
        manifest = {"format": 1, "parent": parent, "tables": tables}
        version = digest(manifest)
        (stage / "manifest.json").write_bytes(canonical(manifest))
        for file in stage.iterdir():
            with file.open("rb") as stream:
                os.fsync(stream.fileno())
        sync_dir(stage)
        dest = generations / version
        if dest.exists():
            if any(sha256(f) != sha256(dest / f.name) for f in stage.iterdir()):
                fail("REGISTRY_CORRUPT", "Existing generation is damaged")
        else:
            os.rename(stage, dest)
        sync_dir(generations)
        atomic_write(registry / "CURRENT", (version + "\n").encode())
    return version


class LegacyPointer(Base):
    generation: Hash
    manifest_sha256: Hash


class LegacyManifest(Base):
    schema_version: Literal["3.0"]
    generation: Hash
    tables: dict[str, Hash]


def legacy_table_file(registry, relative):
    file = safe(registry, relative)
    if file != registry / relative or not file.is_file():
        fail("REGISTRY_MIGRATION", f"Expected a regular legacy file: {relative}")
    return file


def read_legacy(paths):
    registry = paths.registry
    versioned = (registry / "current.json").exists()
    tables = {}
    if versioned:
        file = legacy_table_file(registry, "current.json")

        def unique_fields(pairs):
            data = dict(pairs)
            if len(data) != len(pairs):
                fail("REGISTRY_MIGRATION", "Duplicate legacy pointer field")
            return data

        pointer = LegacyPointer.model_validate(
            json.loads(file.read_bytes(), object_pairs_hook=unique_fields)
        )
        prefix = Path("generations") / pointer.generation
        file = legacy_table_file(registry, prefix / "manifest.json")
        blob = file.read_bytes()
        if hashlib.sha256(blob).hexdigest() != pointer.manifest_sha256:
            fail("REGISTRY_MIGRATION", "Legacy manifest checksum mismatch")
        manifest = LegacyManifest.model_validate_json(blob)
        if (
            manifest.generation != pointer.generation
            or set(manifest.tables) != set(MODELS)
            or canonical(manifest.model_dump()) != blob
        ):
            fail("REGISTRY_MIGRATION", "Legacy manifest does not describe the selected generation")
    else:
        prefix = Path()
    for name in MODELS:
        relative = prefix / f"{name}.parquet"
        if not versioned and not (registry / relative).exists():
            continue
        file = legacy_table_file(registry, relative)
        if versioned and sha256(file) != manifest.tables[name]:
            fail("REGISTRY_MIGRATION", f"Legacy {name} checksum mismatch")
        tables[name] = pq.read_table(file).to_pylist()
    if not tables:
        fail("REGISTRY_MIGRATION", "No legacy registry tables found")
    if any(
        {"event_version_id", "parent_event_version_id"} & row.keys()
        for row in tables.get("events", [])
    ):
        fail("REGISTRY_MIGRATION", "Legacy events must be unversioned")
    batch = IntakeBatch.model_validate({"batch_id": "legacy-import", **tables})
    logical_rows = {}
    for name in MODELS:
        key = "event_id" if name == "events" else KEYS[name]
        records = sorted(getattr(batch, name), key=lambda record: getattr(record, key))
        if len({getattr(r, key) for r in records}) != len(records):
            fail("REGISTRY_MIGRATION", f"Duplicate legacy {key}")
        logical_rows[name] = [
            r.model_dump(mode="json", exclude={"event_version_id", "parent_event_version_id"})
            for r in records
        ]
    if versioned and digest(logical_rows) != pointer.generation:
        fail("REGISTRY_MIGRATION", "Legacy logical generation checksum mismatch")
    return batch


def ingest(paths, batch, dry_run=False, migrating=False):
    def transaction():
        if migrating and (paths.registry / "CURRENT").exists():
            fail("REGISTRY_MIGRATION", "Registry already has a current generation")
        incoming = read_legacy(paths) if migrating else batch
        version, rows = (None, {n: {} for n in MODELS}) if migrating else load(paths)
        before = {name: len(records) for name, records in rows.items()}
        pending = merge(rows, incoming)
        for asset in pending:
            raw_file(paths, asset)
        for asset in pending:
            verify(paths, asset)
        counts = {name: len(records) - before[name] for name, records in rows.items()}
        if not dry_run and (any(counts.values()) or migrating):
            version = publish(paths.registry, version, rows)
        return {"generation": version, "added": counts, "dry_run": dry_run}

    if dry_run:
        return transaction()
    paths.registry.mkdir(parents=True, exist_ok=True)
    with FileLock(str(paths.registry / ".lock")):
        return transaction()


def historical_asset(rows, source_id, locator, asset_id, units, allowed_types):
    asset = rows["assets"].get(asset_id)
    if not asset or asset.source_id != source_id or asset.source_locator != locator:
        fail("SOURCE_PROOF", "Asset, source or locator mismatch")
    source = rows["sources"][source_id]
    admit(source, asset)
    if asset.status != "ACCEPTED" or (units is not None and asset.units != units):
        fail("SOURCE_PROOF", "Asset acceptance or units mismatch")
    if asset.asset_type not in allowed_types:
        fail("SOURCE_PROOF", "Asset type is ineligible for this historical use")
    # A second asset ID or type label cannot convert a known synthetic original
    # into historical evidence, including when source and asset hashes differ.
    for record in rows["assets"].values():
        if record.sha256 in {asset.sha256, source.sha256} and (
            record.asset_type == "synthetic" or "ESYN" in record.event_ids
        ):
            fail("SOURCE_PROOF", "Synthetic originals are ineligible for historical use")
    return asset


def lookup_asset(paths, source_id, locator, asset_id, units=None):
    _, rows = load(paths)
    return historical_asset(rows, source_id, locator, asset_id, units, {"stage"})


def authorize_asset(
    paths: Paths,
    source_id: str,
    locator: str,
    asset_id: str,
    units: str | None,
    expected_sha256: str | None = None,
) -> Path:
    asset = lookup_asset(paths, source_id, locator, asset_id, units)
    if expected_sha256 is not None and asset.sha256 != expected_sha256:
        fail("SOURCE_PROOF", "Declared digest differs from registry")
    return verify(paths, asset)


def authorize_evidence(paths, source_id, locator):
    _, rows = load(paths)
    matches = [
        a
        for a in rows["assets"].values()
        if (a.source_id, a.source_locator) == (source_id, locator)
    ]
    if len(matches) != 1:
        fail("SOURCE_PROOF", "Evidence must resolve to one registered asset")
    asset = historical_asset(
        rows, source_id, locator, matches[0].asset_id, None, {"engineering", "stage"}
    )
    verify(paths, asset)
    return asset.sha256


def check(paths):
    version, rows = load(paths)
    merge(rows, IntakeBatch(batch_id="check"))
    for asset in rows["assets"].values():
        verify(paths, asset)
    return {"generation": version, "counts": {k: len(v) for k, v in rows.items()}}
