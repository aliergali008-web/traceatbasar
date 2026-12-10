import hashlib
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from types import SimpleNamespace

import pyarrow.parquet as pq
import pytest
import yaml

from trace_atbasar.common import TraceError
from trace_atbasar.registry import (
    SCHEMAS,
    IntakeBatch,
    authorize_asset,
    authorize_evidence,
    check,
    ingest,
    load,
)

EXAMPLE = Path(__file__).resolve().parents[1] / "examples/registry-batch/batch.yaml"


@pytest.fixture
def paths(tmp_path):
    return SimpleNamespace(
        root=tmp_path, raw=tmp_path / "data/raw", registry=tmp_path / "data/registry"
    )


@pytest.fixture
def sample(paths):
    paths.raw.mkdir(parents=True)
    file = paths.raw / "example.txt"
    file.write_bytes(b"12 cm\n")
    checksum = hashlib.sha256(file.read_bytes()).hexdigest()
    data = yaml.safe_load(EXAMPLE.read_text())
    data["sources"] = [
        {
            "source_id": "s",
            "provider": "fixture",
            "archival_reference": "example file",
            "title": "example",
            "received_at_utc": "2020-01-01T00:00:00Z",
            "sha256": checksum,
            "access_class": "PUBLIC",
            "attribution": "fixture",
            "analysis_allowed": True,
            "licence_text_reference": "fixture licence",
        }
    ]
    data["assets"] = [
        {
            "asset_id": "a",
            "source_id": "s",
            "relative_path": "data/raw/example.txt",
            "sha256": checksum,
            "byte_count": 6,
            "asset_type": "synthetic",
            "event_ids": ["ESYN"],
            "units": "cm",
            "access_class": "PUBLIC",
            "status": "ACCEPTED",
            "source_locator": "row 1",
        }
    ]
    return data


def test_ingest_and_read(paths, sample):
    sample["assets"][0].update(asset_type="stage", event_ids=[])
    batch = IntakeBatch.model_validate(sample)
    assert ingest(paths, batch, True)["added"] == {"sources": 1, "assets": 1, "events": 1}
    assert not paths.registry.exists()
    first = ingest(paths, batch)
    assert ingest(paths, batch)["generation"] == first["generation"]
    assert check(paths)["counts"] == first["added"]
    for name, schema in SCHEMAS.items():
        file = paths.registry / "generations" / first["generation"] / f"{name}.parquet"
        assert pq.read_schema(file).equals(schema)
    assert authorize_asset(paths, "s", "row 1", "a", "cm").read_bytes() == b"12 cm\n"
    with pytest.raises(TraceError):
        authorize_asset(paths, "s", "row 1", "a", "m")
    assert authorize_evidence(paths, "s", "row 1") == batch.assets[0].sha256
    (paths.raw / "example.txt").write_bytes(b"99 cm\n")
    with pytest.raises(TraceError):
        ingest(paths, batch)
    with pytest.raises(TraceError):
        check(paths)


def test_versions(paths, sample):
    batch = IntakeBatch.model_validate(sample)
    first = ingest(paths, batch)
    event = batch.events[0].versioned()
    child = event.model_copy(
        update={
            "event_version_id": "revision-2",
            "parent_event_version_id": event.event_version_id,
            "datum_tie_id": "tie",
        }
    )

    def edit(record):
        return ingest(paths, IntakeBatch(batch_id="change", events=[record]))

    result = edit(child)
    assert first["generation"] != result["generation"]
    assert load(paths)[1]["events"][event.event_version_id].datum_tie_id is None
    assert load(paths)[1]["events"]["revision-2"].datum_tie_id == "tie"
    for bad in [
        child.model_copy(update={"datum_tie_id": "other"}),
        child.model_copy(update={"event_version_id": "fork"}),
    ]:
        with pytest.raises(TraceError):
            edit(bad)
    assert check(paths)["generation"] == result["generation"]


@pytest.mark.parametrize("change", ["rights", "holdout", "unknown", "conflict", "path"])
def test_guards(paths, sample, change, monkeypatch):
    if change == "rights":
        sample["sources"][0]["analysis_allowed"] = None
    if change == "holdout":
        sample["assets"][0]["access_class"] = "HOLDOUT"
    if change == "unknown":
        sample["assets"][0]["event_ids"] = ["MISSING"]
    if change == "conflict":
        sample["assets"].append(dict(sample["assets"][0], units="hours"))
    if change == "path":
        sample["assets"][0]["relative_path"] = "../outside"
    monkeypatch.setattr(
        "trace_atbasar.registry.sha256", lambda _: pytest.fail("read raw bytes before guard")
    )
    with pytest.raises(TraceError):
        ingest(paths, IntakeBatch.model_validate(sample))
    assert not (paths.registry / "CURRENT").exists()


def test_concurrent_retries(paths, sample):
    batch = IntakeBatch.model_validate(sample)
    with ThreadPoolExecutor(max_workers=4) as pool:
        results = list(pool.map(lambda _: ingest(paths, batch), range(4)))
    assert len({r["generation"] for r in results}) == 1
    assert sum(r["added"]["assets"] for r in results) == 1


def test_interrupted_commit_preserves_head_and_retries(paths, sample, monkeypatch):
    from trace_atbasar import registry

    initial = IntakeBatch.model_validate(sample)
    head = ingest(paths, initial)["generation"]
    original = initial.events[0].versioned()
    child = original.model_copy(
        update={"event_version_id": "v2", "parent_event_version_id": original.event_version_id}
    )
    update = IntakeBatch(batch_id="revise", events=[child])

    def fail_commit(*args):
        raise OSError("simulated writer interruption")

    with monkeypatch.context() as m:
        m.setattr(registry, "atomic_write", fail_commit)
        with pytest.raises(OSError, match="interruption"):
            ingest(paths, update)
    assert check(paths)["generation"] == head
    assert ingest(paths, update)["generation"] != head
    assert len(load(paths)[1]["events"]) == 2


def test_migrate_flat_tables_and_legacy_pointer(tmp_path, paths, sample):
    from shutil import copyfile

    import pyarrow as pa

    from trace_atbasar.registry_cli import migrate_command

    root = EXAMPLE.parents[2]
    (tmp_path / "configs").mkdir()
    copyfile(root / "configs/project.yaml", tmp_path / "configs/project.yaml")
    registry = tmp_path / "registry"
    registry.mkdir()
    paths.registry = registry
    batch = IntakeBatch.model_validate(sample)
    for name in SCHEMAS:
        rows = [
            r.model_dump(exclude={"event_version_id", "parent_event_version_id"})
            for r in getattr(batch, name)
        ]
        pq.write_table(pa.Table.from_pylist(rows), registry / f"{name}.parquet")
    with pytest.raises(TraceError, match="legacy tables"):
        check(paths)
    migrate_command(project_root=tmp_path)
    assert check(paths)["counts"] == {"sources": 1, "assets": 1, "events": 1}
    assert next(iter(load(paths)[1]["events"].values())).event_version_id


def test_registration_preserves_unknown_rights(paths, sample):
    sample["sources"][0]["analysis_allowed"] = None
    sample["assets"][0]["status"] = "REGISTERED"
    assert ingest(paths, IntakeBatch.model_validate(sample))["added"]["assets"] == 1
    with pytest.raises(TraceError):
        authorize_asset(paths, "s", "row 1", "a", "cm")


def make_v3(paths, sample, defect=None):
    import pyarrow as pa

    from trace_atbasar.common import canonical, sha256
    from trace_atbasar.registry import digest

    batch = IntakeBatch.model_validate(sample)
    rows = {
        name: [
            r.model_dump(exclude={"event_version_id", "parent_event_version_id"})
            for r in getattr(batch, name)
        ]
        for name in SCHEMAS
    }
    logical = {
        name: [
            r.model_dump(mode="json", exclude={"event_version_id", "parent_event_version_id"})
            for r in getattr(batch, name)
        ]
        for name in SCHEMAS
    }
    generation = "f" * 64 if defect == "logical" else digest(logical)
    directory = paths.registry / "generations" / generation
    directory.mkdir(parents=True)
    table_hashes = {}
    for name, records in rows.items():
        file = directory / f"{name}.parquet"
        if defect == "duplicate" and name == "events":
            records.extend(list(records))
        pq.write_table(pa.Table.from_pylist(records), file)
        table_hashes[name] = sha256(file)
    manifest = directory / "manifest.json"
    manifest.write_bytes(
        canonical({"schema_version": "3.0", "generation": generation, "tables": table_hashes})
    )
    (paths.registry / "current.json").write_bytes(
        canonical({"generation": generation, "manifest_sha256": sha256(manifest)})
    )
    if defect == "table":
        with (directory / "assets.parquet").open("ab") as out:
            out.write(b"tamper")
    if defect == "manifest":
        with manifest.open("ab") as out:
            out.write(b" ")
    return generation


def test_verified_v3_migration(paths, sample):
    from trace_atbasar.common import sha256

    old = make_v3(paths, sample)
    original = {p: sha256(p) for p in paths.registry.rglob("*") if p.is_file()}
    dry = ingest(paths, None, dry_run=True, migrating=True)
    assert dry["added"] == {"sources": 1, "assets": 1, "events": 1}
    assert not (paths.registry / "CURRENT").exists()
    actual = ingest(paths, None, migrating=True)
    assert actual["generation"] != old
    assert check(paths)["counts"] == dry["added"]
    assert all(sha256(file) == expected for file, expected in original.items())
    for dry_run in [True, False]:
        with pytest.raises(TraceError, match="already has"):
            ingest(paths, None, dry_run=dry_run, migrating=True)
    assert check(paths)["generation"] == actual["generation"]


@pytest.mark.parametrize("defect", ["manifest", "table", "logical", "duplicate", "raw", "source"])
def test_reject_v3_damage_before_commit(paths, sample, defect):
    if defect == "source":
        sample["sources"][0]["sha256"] = "0" * 64
    make_v3(paths, sample, defect)
    if defect == "raw":
        (paths.raw / "example.txt").write_bytes(b"drift\n")
    with pytest.raises(TraceError):
        ingest(paths, None, migrating=True)
    assert not (paths.registry / "CURRENT").exists()


@pytest.mark.parametrize("kind", ["synthetic", "metadata", "eo_pixels", "engineering"])
def test_historical_roles_require_eligible_assets(paths, sample, kind):
    sample["assets"][0].update(asset_type=kind, event_ids=[])
    if kind == "eo_pixels":
        sample["events"][0].update(event_id="E2017", role="development")
        sample["assets"][0]["event_ids"] = ["E2017"]
    ingest(paths, IntakeBatch.model_validate(sample))
    with pytest.raises(TraceError, match="ineligible"):
        authorize_asset(paths, "s", "row 1", "a", "cm")
    if kind == "engineering":
        assert authorize_evidence(paths, "s", "row 1") == sample["sources"][0]["sha256"]
    else:
        with pytest.raises(TraceError, match="ineligible"):
            authorize_evidence(paths, "s", "row 1")


def test_historical_use_rejects_relabelled_synthetic_bytes(paths, sample):
    sample["assets"].append(
        dict(
            sample["assets"][0],
            asset_type="stage",
            event_ids=[],
            asset_id="relabeled",
            source_locator="sheet",
        )
    )
    ingest(paths, IntakeBatch.model_validate(sample))
    with pytest.raises(TraceError, match="Synthetic originals"):
        authorize_asset(paths, "s", "sheet", "relabeled", "cm")
    with pytest.raises(TraceError, match="Synthetic originals"):
        authorize_evidence(paths, "s", "sheet")
