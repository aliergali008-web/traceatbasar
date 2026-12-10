"""Normalize station stages using dated, measured vertical ties."""

import itertools
import math
import re
from datetime import UTC, datetime
from functools import lru_cache
from importlib.resources import files
from typing import Literal
from zoneinfo import ZoneInfo

from pydantic import Field, FiniteFloat, StrictBool, model_validator

from .common import Base, Hash, TraceError, Utc, sha256


class Period(Base):
    valid_from: Utc
    valid_to: Utc | None = None

    @model_validator(mode="after")
    def increasing(self):
        if self.valid_to is not None and self.valid_to <= self.valid_from:
            raise ValueError("valid_to must follow valid_from")
        return self

    def active(self, when):
        return self.valid_from <= when and (self.valid_to is None or when < self.valid_to)


class Station(Period):
    station_id: str = Field(min_length=1)
    station_version_id: str = Field(min_length=1)
    name: str = Field(min_length=1)
    longitude: FiniteFloat = Field(ge=-180, le=180)
    latitude: FiniteFloat = Field(ge=-90, le=90)
    coordinate_accuracy_m: FiniteFloat | None = Field(ge=0)
    gauge_zero_m: FiniteFloat
    height_system: str = Field(min_length=1)
    benchmark_id: str = Field(min_length=1)
    zero_change_document: str | None = None
    passport_evidence_id: str | None = None
    datum_tie_id: str = Field(min_length=1)


class Tie(Period):
    datum_tie_id: str = Field(min_length=1)
    station_version_id: str = Field(min_length=1)
    source_height_system: str = Field(min_length=1)
    target_height_system: str = Field(min_length=1)
    correction_m: FiniteFloat
    standard_uncertainty_m: FiniteFloat = Field(ge=0)
    evidence_ids: list[str] = Field(min_length=1)
    method: Literal[
        "measured_offset", "documented_levelling", "survey_documented_offset", "synthetic"
    ]
    reviewed_by: str = Field(min_length=1)


class Evidence(Base):
    evidence_id: str = Field(min_length=1)
    source_id: str = Field(min_length=1)
    source_locator: str = Field(min_length=1)


class Reconstruction(Base):
    reconstruction_id: str = Field(min_length=1)
    method: str = Field(min_length=1)
    standard_uncertainty_m: FiniteFloat = Field(gt=0)
    evidence_ids: list[str] = Field(min_length=1)


class Row(Base):
    station_id: str = Field(min_length=1)
    source_time: str
    source_timezone: str
    fold: Literal[0, 1] | None = None
    value: FiniteFloat | None
    units: Literal["m", "cm", "mm"]
    quality_flag: Literal[
        "observed", "suspect", "missing", "reconstructed", "interpolated", "synthetic_control"
    ]
    source_id: str = Field(min_length=1)
    source_locator: str = Field(min_length=1)
    source_row: int | None = Field(default=None, ge=1, le=2**63 - 1, strict=True)
    asset_id: str | None = None
    source_sha256: Hash | None = None
    reconstruction_id: str | None = None


class StageBatch(Base):
    schema_version: Literal["3.0"]
    synthetic: StrictBool
    stations: list[Station] = Field(min_length=1)
    ties: list[Tie] = Field(min_length=1)
    rows: list[Row] = Field(min_length=1)
    evidence: list[Evidence] = Field(default_factory=list)
    reconstructions: list[Reconstruction] = Field(default_factory=list)


def _error(message):
    return TraceError("STAGE_INVALID", message)


@lru_cache(maxsize=128)
def _zone(name):
    if not re.fullmatch(r"[A-Za-z0-9_+.-]+(?:/[A-Za-z0-9_+.-]+)*", name) or any(
        x in (".", "..") for x in name.split("/")
    ):
        raise ValueError("Invalid IANA zone")
    with files("tzdata.zoneinfo").joinpath(*name.split("/")).open("rb") as source:
        return ZoneInfo.from_file(source, key=name)


def _utc(row):
    try:
        if not re.match(r"^\d{4}-\d{2}-\d{2}[T ]\d{2}:\d{2}", row.source_time):
            raise ValueError("Timestamp needs date and time")
        source = datetime.fromisoformat(row.source_time)
        zone = _zone(row.source_timezone)
    except (ValueError, OSError) as exc:
        raise _error(f"Invalid source timestamp or timezone: {exc}") from exc
    wall = source.replace(tzinfo=None)
    choices = []
    for fold in (0, 1):
        local = wall.replace(tzinfo=zone, fold=fold)
        utc = local.astimezone(UTC)
        back = utc.astimezone(zone)
        if back.replace(tzinfo=None) != wall or back.fold != fold:
            continue
        if source.utcoffset() is not None and local.utcoffset() != source.utcoffset():
            continue
        if row.fold is None or row.fold == fold:
            choices.append(utc)
    if len(choices) != 1:
        raise _error("Local timestamp is ambiguous, nonexistent, or conflicts with its offset/fold")
    return choices[0]


def _unique(items, field):
    result = {getattr(item, field): item for item in items}
    if len(result) != len(items):
        raise _error(f"Duplicate {field}")
    return result


def _periods(items, key):
    groups: dict[str, list[Station]] = {}
    for item in items:
        groups.setdefault(getattr(item, key), []).append(item)
    for group in groups.values():
        ordered = sorted(group, key=lambda x: x.valid_from)
        for a, b in itertools.pairwise(ordered):
            if a.gauge_zero_m != b.gauge_zero_m and not b.zero_change_document:
                raise _error("A changed gauge zero requires a dated change document")
            if a.valid_to is None or a.valid_to > b.valid_from:
                raise _error(f"Overlapping periods for {getattr(a, key)}")


def normalize(batch, paths):
    from .registry import authorize_asset, authorize_evidence

    stations = _unique(batch.stations, "station_version_id")
    _periods(batch.stations, "station_id")
    ties = _unique(batch.ties, "datum_tie_id")
    reconstructions = _unique(batch.reconstructions, "reconstruction_id")
    proofs = _unique(batch.evidence, "evidence_id")
    evidence_hashes = {}
    if batch.synthetic:
        references = [*batch.rows, *batch.evidence]
        if any(not item.source_id.upper().startswith("SYN") for item in references) or any(
            row.asset_id or row.source_sha256 for row in batch.rows
        ):
            raise _error(
                "Synthetic sources must use synthetic identifiers without registered file references"
            )
    for identifier, evidence in proofs.items():
        if not batch.synthetic:
            evidence_hashes[identifier] = authorize_evidence(
                paths, evidence.source_id, evidence.source_locator
            )
    required = {
        doc
        for st in stations.values()
        for doc in (st.zero_change_document, st.passport_evidence_id)
        if doc
    }
    if not batch.synthetic and any(
        not (st.zero_change_document or st.passport_evidence_id) for st in stations.values()
    ):
        raise _error("Historical station zero requires a registered passport or change document")
    for tie in ties.values():
        if not (batch.synthetic and tie.method == "synthetic" and not proofs):
            required.update(tie.evidence_ids)
    for reconstruction in reconstructions.values():
        required.update(reconstruction.evidence_ids)
    if required - proofs.keys():
        raise _error(f"Missing documentary evidence: {sorted(required - proofs.keys())}")
    for st in stations.values():
        tie = ties.get(st.datum_tie_id)
        if (
            tie is None
            or tie.station_version_id != st.station_version_id
            or tie.source_height_system != st.height_system
            or (
                not batch.synthetic
                and (tie.target_height_system != "EPSG:3855" or tie.method == "synthetic")
            )
        ):
            raise _error(f"Datum tie is missing or inconsistent for {st.station_version_id}")
    output = []
    previous: dict[str, datetime] = {}
    for row in batch.rows:
        when = _utc(row)
        versions = [s for s in batch.stations if s.station_id == row.station_id and s.active(when)]
        if len(versions) != 1:
            raise _error(f"No unique station version for {row.station_id} at {when}")
        st = versions[0]
        tie = ties[st.datum_tie_id]
        if not tie.active(when):
            raise _error(f"Datum tie outside documented period at {when}")
        if row.station_id in previous and previous[row.station_id] >= when:
            raise _error(f"Station observations must be strictly increasing at {when}")
        previous[row.station_id] = when
        reconstruction = reconstructions.get(row.reconstruction_id)
        if row.reconstruction_id is not None and reconstruction is None:
            raise _error("Unknown reconstruction_id")
        if (row.quality_flag in {"reconstructed", "interpolated"}) != bool(reconstruction):
            raise _error("Reconstructed observation requires a documented reconstruction")
        digest = None
        if not batch.synthetic:
            if row.quality_flag == "synthetic_control":
                raise _error("Synthetic controls cannot be historical observations")
            if not row.source_row:
                raise _error("Real observation requires a 1-based source_row")
            if not row.asset_id:
                raise _error("Real observation requires a registered asset_id")
            asset = authorize_asset(
                paths, row.source_id, row.source_locator, row.asset_id, row.units, row.source_sha256
            )
            digest = sha256(asset)
        missing = row.quality_flag.lower() == "missing"
        if (row.value is None) != missing or (missing and reconstruction):
            raise _error("Missing rows require a null value and no reconstruction")
        height = None if missing else row.value / {"m": 1, "cm": 100, "mm": 1000}[row.units]
        absolute = None if height is None else st.gauge_zero_m + tie.correction_m + height
        if absolute is not None and not math.isfinite(absolute):
            raise _error("Absolute stage exceeds the finite float64 range")
        output.append(
            dict(
                **row.model_dump(exclude={"source_sha256"}),
                source_sha256=digest,
                synthetic=batch.synthetic,
                time_utc=when,
                station_version_id=st.station_version_id,
                gauge_zero_m=st.gauge_zero_m,
                zero_change_document=st.zero_change_document,
                benchmark_id=st.benchmark_id,
                datum_tie_id=tie.datum_tie_id,
                correction_m=tie.correction_m,
                target_height_system=tie.target_height_system,
                tie_standard_uncertainty_m=tie.standard_uncertainty_m,
                reconstruction_standard_uncertainty_m=reconstruction.standard_uncertainty_m
                if reconstruction
                else None,
                observation_status="missing"
                if missing
                else (
                    "reconstructed"
                    if reconstruction
                    else ("suspect" if row.quality_flag == "suspect" else "observed")
                ),
                stage_rel_m=height,
                stage_abs_m=absolute,
                stage_m=height,
                absolute_stage_m=absolute,
            )
        )
    return output, evidence_hashes
