"""Extract and generalise public street and railway centre lines for the terrain preview.

Run: uv run --locked python scripts/prepare_atbasar_city.py atbasar.osm docs/city-data.js
"""

import argparse
import hashlib
import json
import xml.etree.ElementTree as ET
from pathlib import Path

from prepare_atbasar_context import API, record, tags
from pyproj import Transformer
from shapely.geometry import LineString, Point, box

MAJOR = {"trunk", "trunk_link", "primary", "secondary", "tertiary"}
STREETS = {"residential", "unclassified", "living_street"}
STREET_LABELS = {"30739512": "улица Нурсеитова", "179752759": "Казахстанская"}


def parts(geometry):
    if geometry.geom_type == "LineString":
        yield geometry
    elif hasattr(geometry, "geoms"):
        for member in geometry.geoms:
            yield from parts(member)


def build(xml, terrain):
    if terrain["crs"] != "EPSG:32642":
        raise ValueError("Expected terrain in EPSG:32642")
    west, north, step = terrain["west"], terrain["north"], terrain["step_m"]
    extent = box(west, north - (terrain["ny"] - 1) * step, west + (terrain["nx"] - 1) * step, north)
    to_utm = Transformer.from_crs(4326, 32642, always_xy=True)
    root = ET.fromstring(xml)
    nodes = {node.attrib["id"]: node for node in root.findall("node")}

    def xy(node):
        return to_utm.transform(float(node.attrib["lon"]), float(node.attrib["lat"]), errcheck=True)

    station = nodes["4020137344"]
    station_tags = tags(station)
    station_xy = xy(station)
    if not (
        station_tags.get("railway") == "station"
        and station_tags.get("train") == "yes"
        and station_tags.get("name") == "Атбасар-1"
        and not station_tags.get("disused")
        and extent.covers(Point(station_xy))
    ):
        raise ValueError("Expected named passenger station inside terrain extent")
    labels = [
        {
            "name": "Ст. Атбасар-1",
            "kind": "rail",
            "xy": [round(v) for v in station_xy],
            "object": record(station),
        }
    ]
    lines = []
    sources = []
    for way in root.findall("way"):
        t = tags(way)
        if t.get("access") in {"no", "private"} or t.get("area") == "yes":
            continue
        if t.get("highway") in MAJOR:
            kind = "major"
        elif t.get("highway") in STREETS:
            kind = "street"
        elif t.get("railway") == "rail" and not t.get("service"):
            kind = "rail"
        else:
            continue
        refs = way.findall("nd")
        if len(refs) < 2:
            continue
        line = LineString([xy(nodes[n.attrib["ref"]]) for n in refs])
        segments = list(parts(line.intersection(extent)))
        if not segments:
            continue
        sources.append([int(way.attrib["id"]), int(way.attrib["version"])])
        for seg in segments:
            pts = [[round(x), round(y)] for x, y in seg.simplify(3).coords]
            if len(set(map(tuple, pts))) >= 2:
                lines.append({"kind": kind, "xy": pts})
        if way.attrib["id"] in STREET_LABELS:
            name = STREET_LABELS[way.attrib["id"]]
            if name != t.get("name") or kind != "major":
                raise ValueError("Street label metadata changed")
            mid = max(segments, key=lambda s: s.length).interpolate(0.5, normalized=True)
            labels.append(
                {
                    "name": name,
                    "kind": kind,
                    "xy": [round(mid.x), round(mid.y)],
                    "object": record(way),
                }
            )
    if len(labels) != 3 or {line["kind"] for line in lines} != {"street", "major", "rail"}:
        raise ValueError("Missing expected street, major road, rail or label")
    return {
        "crs": terrain["crs"],
        "lines": lines,
        "labels": labels,
        "source": {
            "credit": "© OpenStreetMap contributors",
            "url": "https://www.openstreetmap.org/copyright",
            "license": "https://opendatacommons.org/licenses/odbl/1-0/",
            "xmlUrl": API,
            "xmlSha256": hashlib.sha256(xml).hexdigest(),
            "boundsUTM": list(extent.bounds),
            "simplifyToleranceMetres": 3,
            "coordinatePrecisionMetres": 1,
            "waysIdVersion": sources,
            "wayVersionUrl": "https://www.openstreetmap.org/way/{id}/history/{version}",
        },
    }


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("xml", type=Path)
    cli.add_argument("output", type=Path)
    cli.add_argument("--terrain", type=Path, default=Path("docs/terrain-data.js"))
    args = cli.parse_args()
    terrain_json = (
        args.terrain.read_text(encoding="utf-8").split("=", 1)[1].strip().removesuffix(";")
    )
    data = build(args.xml.read_bytes(), json.loads(terrain_json))
    args.output.write_text(
        "// © OpenStreetMap contributors, ODbL 1.0\nwindow.TRACE_CITY = "
        + json.dumps(data, ensure_ascii=False, separators=(",", ":"))
        + ";\n",
        encoding="utf-8",
    )
