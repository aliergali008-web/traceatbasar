"""Build a small, GitHub-viewable WGS 84 map from the three published UTM layers."""

import json
from pathlib import Path

from pyproj import Transformer

DOCS = Path(__file__).resolve().parents[1] / "docs"


def read_layer(path: Path) -> dict:
    text = path.read_text(encoding="utf-8")
    return json.loads(text[text.index("{") : text.rindex("}") + 1])


def feature(kind: str, coords: list, title: str, **properties) -> dict:
    return {
        "type": "Feature",
        "geometry": {"type": kind, "coordinates": coords},
        "properties": {"title": title, **properties},
    }


def build() -> dict:
    grid, river, city = [
        read_layer(DOCS / f"{name}-data.js") for name in ("terrain", "overlay", "city")
    ]
    if not grid["crs"] == river["crs"] == city["crs"] == "EPSG:32642":
        raise ValueError("The three inputs must use EPSG:32642")
    transform = Transformer.from_crs(grid["crs"], 4326, always_xy=True)

    def lonlat(east, north):
        lon, lat = transform.transform(east, north, errcheck=True)
        return [round(lon, 6), round(lat, 6)]

    town = next(f for f in river["features"] if f["name"] == "Атбасар" and f["type"] == "point")
    channel = next(f for f in river["features"] if f["name"] == "Жабай" and f["type"] == "line")
    station = next(marker for marker in city["labels"] if marker["kind"] == "rail")
    west, north, step, nx = (grid[k] for k in ("west", "north", "step_m", "nx"))
    row = round((north - town["coordinates"][1]) / step)
    northing = north - row * step
    profile = grid["heights"][row * nx : (row + 1) * nx]
    features = [
        feature(
            "LineString",
            [lonlat(*xy) for xy in channel["coordinates"]],
            "Река Жабай",
            описание="Современная ось русла по OpenStreetMap.",
            stroke="#126998",
            **{"stroke-width": 4},
        ),
        feature(
            "LineString",
            [lonlat(west, northing), lonlat(west + (nx - 1) * step, northing)],
            "Линия разреза А–Б",
            описание="С запада на восток, 11,16 км между крайними узлами.",
            stroke="#903d23",
            **{"stroke-width": 3},
        ),
        feature(
            "Point",
            lonlat(*station["xy"]),
            station["name"],
            описание="Железнодорожная станция.",
            источник=station["object"]["url"],
            **{"marker-color": "#344944", "marker-symbol": "rail"},
        ),
    ]
    columns = (25, profile.index(min(profile)), 85)
    for number, col in enumerate(columns, start=1):
        features.append(
            feature(
                "Point",
                lonlat(west + col * step, northing),
                f"Точка {number} на разрезе А–Б",
                **{
                    "marker-symbol": str(number),
                    "marker-color": "#903d23",
                    "Расстояние от А, км": round(col * step / 1000, 2),
                    "Высота поверхности, м EGM2008": profile[col],
                    "Источник": "Copernicus DEM GLO-30",
                },
            )
        )
    return {
        "type": "FeatureCollection",
        "name": "Атбасар · разрез долины Жабая",
        "credits": [
            river["credit"],
            river["license"],
            grid["source"]["attribution"],
            grid["source"]["liability"],
        ],
        "features": features,
    }


if __name__ == "__main__":
    (DOCS / "atbasar.geojson").write_text(
        json.dumps(build(), ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
