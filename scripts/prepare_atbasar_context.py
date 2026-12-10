"""Build the ODbL Atbasar map overlay from an official OSM bbox XML response."""

import argparse
import hashlib
import json
import xml.etree.ElementTree as ET
from pathlib import Path

from pyproj import Transformer
from shapely.geometry import LineString, Point, box
from shapely.ops import linemerge

BBOX = (68.27, 51.77, 68.43, 51.86)
API = "https://api.openstreetmap.org/api/0.6/map?bbox=68.27,51.77,68.43,51.86"


def tags(element):
    return {tag.attrib["k"]: tag.attrib["v"] for tag in element.findall("tag")}


def record(element):
    kind = element.tag
    object_id, version = element.attrib["id"], element.attrib["version"]
    return {
        "type": kind,
        "id": int(object_id),
        "version": int(version),
        "timestamp": element.attrib["timestamp"],
        "url": f"https://www.openstreetmap.org/{kind}/{object_id}/history/{version}",
    }


def build(xml):
    root = ET.fromstring(xml)
    nodes = {n.attrib["id"]: n for n in root.findall("node")}
    city = nodes["303913171"]
    river = root.find("./relation[@id='5341558']")
    if tags(city).get("place") != "city" or tags(city).get("name") != "Атбасар":
        raise ValueError("City name or place type changed")
    if (
        river is None
        or tags(river).get("name") != "Жабай"
        or tags(river).get("waterway") != "river"
    ):
        raise ValueError("River relation name or waterway type changed")

    def lonlat(node):
        return float(node.attrib["lon"]), float(node.attrib["lat"])

    main_ids = {
        m.attrib["ref"]
        for m in river.findall("member")
        if m.attrib["type"] == "way" and m.attrib["role"] == "main_stream"
    }
    domain = box(*BBOX)
    projection = Transformer.from_crs(4326, 32642, always_xy=True)

    def project(point):
        return [round(value, 2) for value in projection.transform(*point, errcheck=True)]

    if not domain.covers(Point(lonlat(city))):
        raise ValueError("City lies outside the map")
    features = [{"type": "point", "name": "Атбасар", "coordinates": project(lonlat(city))}]
    segments = []
    sources = [record(city), record(river)]
    for way in root.findall("way"):
        if way.attrib["id"] not in main_ids:
            continue
        if tags(way).get("name") != "Жабай" or tags(way).get("waterway") != "river":
            raise ValueError("Unexpected main stream tags")
        line = LineString([lonlat(nodes[nd.attrib["ref"]]) for nd in way.findall("nd")])
        clipped = line.intersection(domain)
        if clipped.is_empty:
            continue
        sources.append(record(way))
        segments.extend([clipped] if clipped.geom_type == "LineString" else clipped.geoms)
    if not segments:
        raise ValueError("Missing river geometry")
    merged = linemerge(segments)
    for line in [merged] if merged.geom_type == "LineString" else merged.geoms:
        coords = [project(xy) for xy in line.coords]
        features.append({"type": "line", "name": "Жабай", "coordinates": coords})

    return {
        "crs": "EPSG:32642",
        "features": features,
        "credit": "© OpenStreetMap contributors · ODbL 1.0",
        "url": "https://www.openstreetmap.org/copyright",
        "license": "https://opendatacommons.org/licenses/odbl/1-0/",
        "source": API,
        "sourceSha256": hashlib.sha256(xml).hexdigest(),
        "sourceBoundsLonLat": list(BBOX),
        "objects": sources,
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__, epilog=f"XML source: {API}")
    parser.add_argument("xml", type=Path)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    overlay = build(args.xml.read_bytes())
    args.output.write_text(
        "// Geometry © OpenStreetMap contributors, ODbL 1.0. See license below.\n"
        + "window.TRACE_OVERLAY="
        + json.dumps(overlay, ensure_ascii=False, separators=(",", ":"))
        + ";\n",
        encoding="utf-8",
    )
