"""Read-only metadata clients. Every request, including pagination, is endpoint-locked."""

import hashlib
import json
import re
from datetime import UTC, datetime, timedelta
from itertools import pairwise
from pathlib import Path
from time import sleep
from typing import Literal
from urllib.parse import parse_qsl, urljoin, urlsplit

import httpx
import pyarrow as pa
import pyarrow.parquet as pq
from pydantic import AliasChoices, BaseModel, ConfigDict, Field, model_validator
from shapely import wkt
from shapely.errors import ShapelyError
from shapely.geometry import box, shape

from .common import canonical

ENDPOINT = {
    "asf": "https://api.daac.asf.alaska.edu/services/search/param",
    "cdse": "https://catalogue.dataspace.copernicus.eu/odata/v1/Products",
    "stac": "https://earth-search.aws.element84.com/v1/search",
}


def instant(value):
    result = datetime.fromisoformat(value)
    if result.utcoffset() != timedelta(0):
        raise ValueError("UTC timestamp required")
    return result


class Query(BaseModel):
    model_config = ConfigDict(extra="forbid")
    provider: Literal["asf", "cdse", "stac"]
    event: str = Field(validation_alias=AliasChoices("event_id", "event"))
    start: str = Field(validation_alias=AliasChoices("start_utc", "start"))
    end: str = Field(validation_alias=AliasChoices("end_utc", "end"))
    geometry: str = Field(validation_alias=AliasChoices("geometry_wkt", "geometry"))

    @model_validator(mode="before")
    @classmethod
    def parse_bbox(cls, data):
        if isinstance(data, dict) and "bbox_wgs84" in data:
            data = dict(data)
            bounds = data.pop("bbox_wgs84")
            if (
                not isinstance(bounds, (tuple, list))
                or len(bounds) != 4
                or not all(type(n) in (int, float) for n in bounds)
                or bounds[0] >= bounds[2]
                or bounds[1] >= bounds[3]
                or "geometry" in data
                or "geometry_wkt" in data
            ):
                raise ValueError("provide either one ordered WGS84 bbox or one WKT geometry")
            data["geometry"] = box(*bounds).wkt
        return data

    collection: str | None = None
    processing_level: str | None = None
    page_size: int = Field(default=100, strict=True, ge=1, le=1000)
    max_pages: int = Field(default=256, strict=True, ge=1, le=1000)

    @model_validator(mode="after")
    def check_request(self):
        if instant(self.end) <= instant(self.start):
            raise ValueError("end must follow start")
        try:
            g = wkt.loads(self.geometry)
        except Exception as exc:
            raise ValueError("invalid WKT") from exc
        if g.geom_type not in {"Point", "Polygon"} or g.is_empty or not g.is_valid:
            raise ValueError("valid Point or Polygon required")
        x, y, X, Y = g.bounds
        if not (-180 <= x <= X <= 180 and -90 <= y <= Y <= 90):
            raise ValueError("geometry outside WGS84 lon/lat bounds")
        if self.provider == "stac":
            if self.collection not in {"sentinel-2-l2a", "landsat-c2-l2"}:
                raise ValueError("choose a supported STAC collection")
            if self.processing_level is not None:
                raise ValueError("STAC processing level is defined by collection")
        elif self.collection is not None and self.collection.upper() != "SENTINEL-1":
            raise ValueError("ASF and CDSE queries require Sentinel-1")
        if self.processing_level is not None and (
            self.provider != "asf"
            or self.processing_level not in {"GRD_HD", "GRD_HS", "GRD_MD", "SLC"}
        ):
            raise ValueError("unsupported processing level")
        return self

    def parameters(self):
        if self.provider == "asf":
            return {
                "platform": "Sentinel-1",
                **({"processingLevel": self.processing_level} if self.processing_level else {}),
                "intersectsWith": self.geometry,
                "start": self.start,
                "end": self.end,
                "output": "geojson",
            }
        if self.provider == "cdse":
            return {
                "$filter": (
                    "Collection/Name eq 'SENTINEL-1' and "
                    f"ContentDate/Start ge {self.start} and ContentDate/Start lt {self.end} and "
                    f"OData.CSC.Intersects(area=geography'SRID=4326;{wkt.loads(self.geometry).wkt}')"
                ),
                "$count": "true",
                "$top": self.page_size,
                "$orderby": "ContentDate/Start asc,Id asc",
            }
        # STAC datetime intervals include both endpoints.
        last = (instant(self.end) - timedelta(microseconds=1)).isoformat().replace("+00:00", "Z")
        from shapely.geometry import mapping

        return {
            "intersects": json.dumps(mapping(wkt.loads(self.geometry)), separators=(",", ":")),
            "datetime": self.start + "/" + last,
            "collections": self.collection,
            "limit": self.page_size,
        }


SCHEMA = pa.schema(
    [
        ("event", pa.string()),
        ("provider", pa.string()),
        ("scene_id", pa.string()),
        ("product_name", pa.string()),
        ("collection", pa.string()),
        ("acquisition_start_utc", pa.timestamp("us", tz="UTC")),
        ("footprint_wgs84", pa.string()),
        ("platform", pa.string()),
        ("scene_cloud_pct", pa.float64()),
        ("acquisition_end_utc", pa.timestamp("us", tz="UTC")),
        ("processing_baseline", pa.string()),
        ("orbit_direction", pa.string()),
        ("absolute_orbit", pa.int64()),
        ("relative_orbit", pa.int64()),
        ("polarizations", pa.list_(pa.string())),
        ("native_resolution_by_band", pa.map_(pa.string(), pa.float64())),
        ("product_level", pa.string()),
        ("aoi_coverage_fraction", pa.float64()),
        ("metadata_sha256", pa.string()),
        ("licence_reference", pa.string()),
        ("access_class", pa.string()),
        ("selection_status", pa.string()),
        ("raw_page", pa.string()),
    ]
)


class CatalogError(ValueError):
    def __init__(self, code, message):
        self.code = code
        super().__init__(message)


def guarded_url(base, url):
    parsed = urlsplit(url)
    if (parsed.scheme, parsed.netloc, parsed.path) != (
        "https",
        urlsplit(base).netloc,
        urlsplit(base).path,
    ) or parsed.fragment:
        raise CatalogError("UNSAFE_METADATA_LINK", "link leaves the catalog search endpoint")


def continuation(spec, url, method, body, params):
    """Reapply omitted search constraints and reject changes, including on redirects."""
    guarded_url(ENDPOINT[spec.provider], url)
    if method not in {"GET", "POST"} or (method == "POST" and spec.provider != "stac"):
        raise CatalogError("UNSAFE_METHOD", method)
    cursor_keys = {
        "stac": {"next", "token", "page"},
        "cdse": {"$skip", "$skiptoken"},
        "asf": set(),
    }[spec.provider]
    query = parse_qsl(urlsplit(url).query, keep_blank_values=True)
    if len(dict(query)) != len(query) or (body is not None and not isinstance(body, dict)):
        raise CatalogError("INVALID_CONTINUATION", "ambiguous continuation")
    expected = dict(params)
    sent = dict(query)
    if method == "POST":
        if set(sent).intersection(body or {}):
            raise CatalogError("INVALID_CONTINUATION", "repeated query and body parameters")
        expected.update(intersects=json.loads(params["intersects"]), collections=[spec.collection])
        sent.update(body or {})
    elif body is not None:
        raise CatalogError("INVALID_CONTINUATION", "unexpected GET body")
    for key, value in sent.items():
        if key in cursor_keys:
            continue
        if key not in expected or (
            value != expected[key] if method == "POST" else str(value) != str(expected[key])
        ):
            raise CatalogError(
                "INVALID_CONTINUATION", f"continuation changed search parameter {key}"
            )
    merged = {**expected, **sent}
    if method == "POST":
        return ENDPOINT[spec.provider], merged
    return str(httpx.URL(ENDPOINT[spec.provider], params=merged)), None


class Archive:
    def __init__(self, root: Path, client, spec):
        self.root, self.client, self.spec = root, client, spec
        self.endpoint = ENDPOINT[spec.provider]
        self.count = 0
        (root / "raw").mkdir()
        (root / "http.jsonl").touch()

    def fetch(self, method, url, body=None, *, params):
        if method not in {"GET", "POST"}:
            raise CatalogError("UNSAFE_METHOD", method)
        for attempt in range(3):
            guarded_url(self.endpoint, url)
            self.count += 1
            name = f"raw/{self.count:04d}.bin"
            log = {
                "method": method,
                "url": url,
                "body": body,
                "attempt": attempt + 1,
                "time_utc": datetime.now(UTC).isoformat(),
            }
            try:
                with self.client.stream(method, url, json=body, follow_redirects=False) as response:
                    log["status"] = response.status_code
                    data = bytearray()
                    for chunk in response.iter_bytes():
                        data.extend(chunk)
                        if len(data) > 24 * 1024 * 1024:
                            raise CatalogError("RESPONSE_LIMIT", "metadata response exceeds 24 MiB")
                    (self.root / name).write_bytes(data)
                    log["raw"] = name
                    if response.is_redirect:
                        url = urljoin(url, response.headers["location"])
                        guarded_url(self.endpoint, url)
                        if response.status_code == 303:
                            method, body = "GET", None
                        url, body = continuation(self.spec, url, method, body, params)
                        continue
                    if response.status_code in {429, 500, 502, 503, 504} and attempt < 2:
                        sleep(0.25 * (2**attempt))
                        continue
                    if not response.is_success:
                        raise CatalogError("PROVIDER_HTTP", f"HTTP {response.status_code}")
                    return bytes(data), name
            except httpx.TransportError as exc:
                log["transport_error"] = type(exc).__name__
                if attempt == 2:
                    raise CatalogError("PROVIDER_TRANSPORT", str(exc)) from exc
            finally:
                with (self.root / "http.jsonl").open("a") as file:
                    print(json.dumps(log), file=file)
        raise CatalogError("REDIRECT_LIMIT", "redirect limit exceeded")


def scene(spec, item, page):
    props = item.get("properties", {})
    stop = None
    if spec.provider == "cdse":
        stop = item["ContentDate"].get("End")
        ident, name = item["Id"], item["Name"]
        time = item["ContentDate"]["Start"]
        footprint = item["GeoFootprint"]
        collection = (item.get("Collection") or {}).get("Name")
        platform_match = re.match(r"^S1([A-D])_", name)
        if not platform_match or (collection and collection.upper() != "SENTINEL-1"):
            raise CatalogError("SCENE_SCOPE", "CDSE product is outside Sentinel-1")
        collection, platform, cloud = "SENTINEL-1", f"Sentinel-1{platform_match[1]}", None
    else:
        props = item["properties"]
        footprint = item["geometry"]
        if spec.provider == "asf":
            stop = props.get("stopTime")
            ident, name, time = props["fileID"], props["sceneName"], props["startTime"]
            collection, platform, cloud = "SENTINEL-1", props["platform"], None
            if not re.fullmatch(r"Sentinel-1[A-D]?", platform, flags=re.IGNORECASE) or (
                spec.processing_level and props.get("processingLevel") != spec.processing_level
            ):
                raise CatalogError("SCENE_SCOPE", "ASF platform or level disagrees with query")
        else:
            stop = props.get("end_datetime")
            ident = name = item["id"]
            time = props.get("datetime") or props["start_datetime"]
            collection, platform, cloud = (
                item["collection"],
                props.get("platform"),
                props.get("eo:cloud_cover"),
            )
    if spec.provider == "stac" and collection != spec.collection:
        raise CatalogError("SCENE_SCOPE", "STAC collection disagrees with query")
    geometry = shape(footprint)
    bounds = geometry.bounds
    if (
        geometry.geom_type not in {"Polygon", "MultiPolygon"}
        or geometry.is_empty
        or not geometry.is_valid
        or not (-180 <= bounds[0] <= bounds[2] <= 180 and -90 <= bounds[1] <= bounds[3] <= 90)
    ):
        raise CatalogError("SCENE_GEOMETRY", "invalid WGS84 footprint")
    polygons = geometry.geoms if geometry.geom_type == "MultiPolygon" else (geometry,)
    if any(
        abs(a[0] - b[0]) > 180
        for polygon in polygons
        for ring in (polygon.exterior, *polygon.interiors)
        for a, b in pairwise(ring.coords)
    ):
        raise CatalogError(
            "SCENE_GEOMETRY", "uncut antimeridian footprint requires a split geometry"
        )
    if not geometry.intersects(wkt.loads(spec.geometry)):
        raise CatalogError("SCENE_SCOPE", "scene footprint misses the search geometry")
    if stop and instant(stop) < instant(time):
        raise CatalogError("SCENE_TIME", "acquisition ends before its start")
    if not isinstance(ident, str) or not ident:
        raise ValueError("missing scene ID")
    return {
        "event": spec.event,
        "provider": spec.provider,
        "scene_id": ident,
        "product_name": name,
        "acquisition_start_utc": instant(time),
        "collection": collection,
        "platform": platform,
        "acquisition_end_utc": instant(stop) if stop else None,
        "processing_baseline": props.get("s2:processing_baseline") or props.get("pgeVersion"),
        "orbit_direction": props.get("sat:orbit_state") or props.get("flightDirection"),
        "absolute_orbit": props.get("sat:absolute_orbit") or props.get("orbit"),
        "relative_orbit": props.get("sat:relative_orbit") or props.get("pathNumber"),
        "polarizations": props["polarization"].split("+")
        if props.get("polarization")
        else props.get("sar:polarizations"),
        "native_resolution_by_band": {
            key: asset["gsd"]
            for key, asset in item.get("assets", {}).items()
            if isinstance(asset.get("gsd"), (int, float))
        }
        or None,
        "product_level": props.get("processingLevel")
        or props.get("s2:product_type")
        or props.get("landsat:processing_level"),
        "aoi_coverage_fraction": None,
        "metadata_sha256": hashlib.sha256(canonical(item)).hexdigest(),
        "licence_reference": next(
            (link.get("href") for link in item.get("links", []) if link.get("rel") == "license"),
            None,
        ),
        "access_class": "public_metadata",
        "selection_status": "UNASSESSED",
        "scene_cloud_pct": cloud,
        "footprint_wgs84": geometry.wkt,
        "raw_page": page,
    }


def collect(spec, root, client):
    endpoint = ENDPOINT[spec.provider]
    archive = Archive(root, client, spec)
    params = spec.parameters()
    url: str | None = str(httpx.URL(endpoint, params=params))
    method, body = "GET", None
    visited: set[tuple[str, str, str]] = set()
    scenes, ids, matched = [], set(), None
    try:
        if spec.provider == "asf":
            data, _ = archive.fetch(
                "GET",
                str(httpx.URL(endpoint, params={**params, "output": "count"})),
                params={**params, "output": "count"},
            )
            matched = int(data.strip())
        while url:
            token = (method, url, json.dumps(body, sort_keys=True))
            if token in visited or len(visited) >= spec.max_pages:
                raise CatalogError("PAGINATION_LIMIT", "cycle or page limit reached")
            visited.add(token)
            data, page = archive.fetch(method, url, body, params=params)
            obj = json.loads(data)
            if spec.provider == "cdse":
                rows = obj["value"]
                count = obj.get("@odata.count")
                nxt = obj.get("@odata.nextLink")
                method, body = "GET", None
            else:
                if obj["type"] != "FeatureCollection":
                    raise ValueError("expected FeatureCollection")
                rows = obj["features"]
                count = obj.get("numberMatched", obj.get("context", {}).get("matched"))
                returned = obj.get("numberReturned", obj.get("context", {}).get("returned"))
                if returned is not None and (type(returned) is not int or returned != len(rows)):
                    raise CatalogError("COUNT_MISMATCH", "page returned count disagrees with rows")
                links = [link for link in obj.get("links", []) if link.get("rel") == "next"]
                if len(links) > 1:
                    raise ValueError("ambiguous pagination")
                nxt = links[0]["href"] if links else None
                if links:
                    link = links[0]
                    method = link.get("method", "GET").upper()
                    body = link.get("body")
                    if link.get("merge"):
                        # STAC merge applies the next-link fields to the original search.
                        original = {
                            "intersects": json.loads(params["intersects"]),
                            "collections": [spec.collection],
                            "datetime": params["datetime"],
                            "limit": spec.page_size,
                        }
                        body = {**original, **(body or {})}
                    if method == "GET" and body is not None:
                        raise CatalogError(
                            "INVALID_CONTINUATION", "GET continuation includes a body"
                        )
            if count is not None:
                if (
                    type(count) is not int
                    or count < 0
                    or (matched is not None and count != matched)
                ):
                    raise CatalogError("COUNT_MISMATCH", "invalid or inconsistent matched count")
                matched = count
            if not isinstance(rows, list):
                raise TypeError("metadata rows must be an array")
            for item in rows:
                row = scene(spec, item, page)
                if row["scene_id"] in ids:
                    raise CatalogError("DUPLICATE_ID", "duplicate scene in search result")
                ids.add(row["scene_id"])
                started = row["acquisition_start_utc"]
                if instant(spec.start) <= started < instant(spec.end):
                    scenes.append(row)
                elif spec.provider == "cdse" or (
                    started != instant(spec.end)
                    and not (
                        started < instant(spec.start) <= (row["acquisition_end_utc"] or started)
                    )
                ):
                    raise CatalogError("SCENE_SCOPE", "scene falls outside the requested interval")
            if nxt:
                url, body = continuation(spec, urljoin(url, nxt), method, body, params)
            else:
                url = None
        if matched is None or matched != len(ids):
            raise CatalogError(
                "COUNT_MISMATCH", f"provider matched {matched}, traversed {len(ids)}"
            )
        table = pa.Table.from_pylist(
            sorted(scenes, key=lambda r: (r["acquisition_start_utc"], r["scene_id"])), schema=SCHEMA
        )
        pq.write_table(table, root / "scenes.parquet")
    except CatalogError:
        raise
    except (ValueError, KeyError, TypeError, AttributeError, OverflowError, ShapelyError) as exc:
        raise CatalogError("MALFORMED_METADATA", str(exc)) from exc
    (root / "counts.json").write_bytes(
        canonical(
            {
                "provider_matched_count": matched,
                "traversed_count": len(ids),
                "returned_count": len(scenes),
                "excluded_by_start_window": len(ids) - len(scenes),
            }
        )
    )
    return len(scenes)
