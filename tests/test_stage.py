import json
from pathlib import Path
from types import SimpleNamespace

import pyarrow.parquet as pq
import pytest
import yaml
from pydantic import ValidationError

from trace_atbasar.common import TraceError
from trace_atbasar.stage import StageBatch, _utc, normalize
from trace_atbasar.stage_cli import destination, ingest, verified

EXAMPLE = Path(__file__).resolve().parents[1] / "examples/synthetic_stage.yaml"


@pytest.fixture
def sample():
    return yaml.safe_load(EXAMPLE.read_text())


@pytest.fixture
def paths(tmp_path):
    return SimpleNamespace(
        normalized=tmp_path / "data/normalized",
        raw=tmp_path / "data/raw",
        registry=tmp_path / "data/registry",
    )


def test_b1_and_retry(tmp_path, sample, paths, monkeypatch):
    monkeypatch.setattr("trace_atbasar.stage_cli.project_paths", lambda *args: paths)
    batch = tmp_path / "batch.yaml"
    batch.write_text(yaml.safe_dump(sample))
    target = paths.normalized / "stages.parquet"
    bundle = ingest(batch.name, target, tmp_path)
    assert verified(target) == bundle
    assert pq.read_table(bundle.table)["absolute_stage_m"].to_pylist() == [101.2, 101.7, 102.2]
    assert json.loads(bundle.manifest.read_text())["synthetic"]
    assert ingest(batch.name, target, tmp_path) == bundle
    sample["rows"][0]["value"] = 1
    batch.write_text(yaml.safe_dump(sample))
    with pytest.raises(TraceError):
        ingest(batch.name, target, tmp_path)
    assert pq.read_table(bundle.table)["absolute_stage_m"][0].as_py() == 101.2


@pytest.mark.parametrize(
    "mutate",
    [
        lambda b: b["ties"].clear(),
        lambda b: b["ties"][0].pop("correction_m"),
        lambda b: b["ties"][0].update(method="EPSG transform"),
        lambda b: b["ties"][0].update(source_height_system="OTHER"),
        lambda b: b["stations"][0].update(zero_change_document="missing"),
        lambda b: b["stations"][0].update(valid_to="2000-02-01T00:00:00Z"),
        lambda b: b["ties"][0].update(valid_to="2000-02-01T00:00:00Z"),
        lambda b: b["stations"].append(dict(b["stations"][0], station_version_id="overlap")),
        lambda b: b["rows"][0].update(quality_flag="reconstructed"),
        lambda b: b.update(synthetic=False),
    ],
)
def test_block_incomplete(sample, mutate, paths):
    mutate(sample)
    with pytest.raises((TraceError, ValidationError)):
        normalize(StageBatch.model_validate(sample), paths)


def test_fold_and_explicit_2024_offset(sample):
    row = StageBatch.model_validate(sample).rows[0]
    values = {"source_time": "2024-02-29T23:30:00", "source_timezone": "Asia/Almaty"}
    with pytest.raises(TraceError):
        _utc(row.model_copy(update=values))
    first, second = [_utc(row.model_copy(update=dict(values, fold=i))) for i in (0, 1)]
    assert (second - first).total_seconds() == 3600
    assert (
        _utc(row.model_copy(update=dict(values, source_time=values["source_time"] + "+05:00")))
        == second
    )


def test_reconstruction_uncertainty(sample, paths):
    sample["rows"][0].update(reconstruction_id="r", quality_flag="reconstructed")
    sample["reconstructions"] = [
        {
            "reconstruction_id": "r",
            "method": "synthetic interpolation",
            "evidence_ids": ["SYNTHETIC_ZERO"],
            "standard_uncertainty_m": 0.37,
        }
    ]
    rows, _ = normalize(StageBatch.model_validate(sample), paths)
    assert rows[0]["reconstruction_standard_uncertainty_m"] == 0.37


def test_escape_paths(tmp_path, paths):
    paths.normalized.mkdir(parents=True)
    paths.raw.mkdir()
    (paths.normalized / "link").symlink_to(paths.raw, target_is_directory=True)
    for out in [
        paths.raw / "x.parquet",
        paths.registry / "x.parquet",
        tmp_path / "src/x.parquet",
        paths.normalized / "link/x.parquet",
        paths.normalized / "a.bundle/x.parquet",
        paths.normalized / "../raw/x.parquet",
    ]:
        with pytest.raises(TraceError):
            destination(tmp_path, paths, out)


def test_legacy_flat_collision(tmp_path, paths):
    paths.normalized.mkdir(parents=True)
    flat = paths.normalized / "old.parquet"
    flat.write_bytes(b"legacy")
    with pytest.raises(TraceError):
        destination(tmp_path, paths, flat)
    assert flat.read_bytes() == b"legacy"


def test_missing_record(sample, paths):
    sample["rows"][0].update(quality_flag="missing", value=None)
    rows, _ = normalize(StageBatch.model_validate(sample), paths)
    assert rows[0]["observation_status"] == "missing"
    assert rows[0]["absolute_stage_m"] is None


@pytest.mark.parametrize("synthetic_original", [None, "stage", "zero"])
def test_real_contract_uses_accepted_asset_and_evidence(sample, tmp_path, synthetic_original):
    from trace_atbasar.common import Paths, sha256
    from trace_atbasar.registry import IntakeBatch
    from trace_atbasar.registry import ingest as register

    paths = Paths(
        tmp_path,
        tmp_path / "raw",
        tmp_path / "registry",
        tmp_path / "norm",
        tmp_path / "derived",
        tmp_path / "runs",
    )
    paths.raw.mkdir()
    sources, assets = [], []
    for key, text, locator, kind, units in [
        ("zero", "Test-only documentary fixture", "page-1", "engineering", None),
        ("stage", "100\n150\n200\n", "sheet-1", "stage", "cm"),
    ]:
        path = paths.raw / key
        path.write_text(text)
        common = {"source_id": key, "access_class": "PUBLIC", "sha256": sha256(path)}
        sources.append(
            {
                **common,
                "provider": "test",
                "title": "test fixture",
                "archival_reference": "test-only",
                "attribution": "test",
                "received_at_utc": "2000-01-01T00:00:00Z",
                "licence_text_reference": "test-only",
                "analysis_allowed": True,
            }
        )
        assets.append(
            {
                **common,
                "asset_id": key,
                "asset_type": "synthetic" if key == synthetic_original else kind,
                "status": "ACCEPTED",
                "units": units,
                "relative_path": "raw/" + key,
                "byte_count": path.stat().st_size,
                "source_locator": locator,
            }
        )
    register(
        paths,
        IntakeBatch.model_validate({"batch_id": "test-only", "sources": sources, "assets": assets}),
    )
    sample["synthetic"] = False
    sample["ties"][0]["target_height_system"] = "EPSG:3855"
    sample["evidence"][0].update(source_id="zero", source_locator="page-1")
    for i, row in enumerate(sample["rows"], 1):
        row.update(
            quality_flag="observed",
            source_id="stage",
            source_locator="sheet-1",
            source_row=i,
            asset_id="stage",
        )
    if synthetic_original:
        with pytest.raises(TraceError, match="ineligible"):
            normalize(StageBatch.model_validate(sample), paths)
        return
    rows, proofs = normalize(StageBatch.model_validate(sample), paths)
    assert proofs == {"SYNTHETIC_ZERO": sha256(paths.raw / "zero")}
    assert rows[0]["source_sha256"] == sha256(paths.raw / "stage")
    sample["stations"][0].update(passport_evidence_id="SYNTHETIC_ZERO", zero_change_document=None)
    assert normalize(StageBatch.model_validate(sample), paths)[0][0]["stage_abs_m"] == 101.2
    sample["rows"][0]["source_id"] = "unknown"
    with pytest.raises(TraceError, match="mismatch"):
        normalize(StageBatch.model_validate(sample), paths)


def test_normal_command(tmp_path):
    import shutil
    import subprocess
    import sys

    (tmp_path / "configs").mkdir()
    shutil.copy(EXAMPLE.parents[1] / "configs/project.yaml", tmp_path / "configs/project.yaml")
    shutil.copy(EXAMPLE, tmp_path / "fixture.yaml")
    cli = Path(sys.executable).with_name("trace")
    base = [str(cli), "ingest"]
    args = ["stage", "--batch", "fixture.yaml", "--project-root", str(tmp_path)]
    run = subprocess.run([*base, *args, "--dry-run"], check=False, capture_output=True, text=True)
    assert run.returncode == 0, run.stderr
    assert not (tmp_path / "data").exists()
    run = subprocess.run([*base, *args], check=False, capture_output=True, text=True)
    assert run.returncode == 0, run.stderr
    run = subprocess.run(
        [*base, "inspect", "--project-root", str(tmp_path), "--rows"],
        check=False,
        capture_output=True,
        text=True,
    )
    assert run.returncode == 0, run.stderr
    assert [r["absolute_stage_m"] for r in json.loads(run.stdout)["rows"]] == [101.2, 101.7, 102.2]
    run = subprocess.run(
        [*base, *args, "--output", "data/raw/error.parquet"],
        check=False,
        capture_output=True,
        text=True,
    )
    assert run.returncode != 0
    assert not (tmp_path / "data/raw").exists()


@pytest.mark.parametrize(
    "mutation",
    [
        lambda b: b["rows"][0].update(source_time="2000-02-01"),
        lambda b: b["rows"].reverse(),
        lambda b: b["rows"][0].update(source_id="ARCHIVAL"),
        lambda b: b["rows"][0].update(quality_flag="arbitrary"),
    ],
)
def test_invalid_batch_content(sample, paths, mutation):
    mutation(sample)
    with pytest.raises((TraceError, ValidationError)):
        normalize(StageBatch.model_validate(sample), paths)


def test_changed_zero_needs_document(sample, paths):
    first = sample["stations"][0]
    second = dict(
        first,
        station_version_id="new",
        valid_from=first["valid_to"],
        valid_to=None,
        gauge_zero_m=105,
        zero_change_document=None,
    )
    sample["stations"].append(second)
    with pytest.raises(TraceError, match="changed gauge zero"):
        normalize(StageBatch.model_validate(sample), paths)


def test_suspect_status(sample, paths):
    sample["rows"][0]["quality_flag"] = "suspect"
    rows, _ = normalize(StageBatch.model_validate(sample), paths)
    assert rows[0]["observation_status"] == "suspect"


def test_legacy_b1_without_registered_documents(sample, paths):
    sample["stations"][0].update(coordinate_accuracy_m=None, zero_change_document=None)
    sample["ties"][0]["method"] = "synthetic"
    sample.pop("evidence")
    for row in sample["rows"]:
        row.pop("source_row")
        row["quality_flag"] = "observed"
    rows, proofs = normalize(StageBatch.model_validate(sample), paths)
    assert [r["stage_abs_m"] for r in rows] == [101.2, 101.7, 102.2]
    assert proofs == {}


@pytest.mark.parametrize("dry_run", [False, True])
@pytest.mark.parametrize("overflow", ["source_row", "absolute_stage"])
def test_reject_overflow_before_publish(sample, paths, tmp_path, monkeypatch, dry_run, overflow):
    if overflow == "source_row":
        sample["rows"][0]["source_row"] = 2**63
    else:
        sample["ties"][0]["correction_m"] = 1e308
        sample["stations"][0]["gauge_zero_m"] = 1e308
    monkeypatch.setattr("trace_atbasar.stage_cli.project_paths", lambda *args: paths)
    (tmp_path / "fixture.yaml").write_text(yaml.safe_dump(sample))
    with pytest.raises((TraceError, ValidationError)):
        ingest("fixture.yaml", paths.normalized / "o.parquet", tmp_path, dry_run=dry_run)
    assert not paths.normalized.exists()


def test_manifest_uses_parsed_snapshot(sample, paths, tmp_path, monkeypatch):
    import hashlib

    monkeypatch.setattr("trace_atbasar.stage_cli.project_paths", lambda *args: paths)
    batch_path = tmp_path / "batch.yaml"
    payload = yaml.safe_dump(sample).encode()
    batch_path.write_bytes(payload)

    def replace_input_after_parse(batch, settings):
        batch_path.write_text("updated by another writer")
        return normalize(batch, settings)

    monkeypatch.setattr("trace_atbasar.stage_cli.normalize", replace_input_after_parse)
    bundle = ingest(batch_path.name, paths.normalized / "snapshot.parquet", tmp_path)
    manifest = json.loads(bundle.manifest.read_bytes())
    assert manifest["batch_sha256"] == hashlib.sha256(payload).hexdigest()
    assert manifest["batch"]["rows"][0]["source_time"] == sample["rows"][0]["source_time"]
    producer = manifest["producer"]
    assert (
        producer["pyarrow_version"]
        and producer["tzdata_version"]
        and producer["trace_atbasar_version"]
    )
    assert len(producer["implementation_sha256"]["stage.py"]) == 64
