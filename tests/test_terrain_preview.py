import json
import math
import runpy
from pathlib import Path
from zipfile import ZipFile


def test_offline_surface_grid() -> None:
    path = Path(__file__).resolve().parents[1] / "docs" / "terrain-data.js"
    script = path.read_text(encoding="utf-8")
    assert script.startswith("window.TRACE_TERRAIN = ") and script.endswith(";\n")
    data = json.loads(script.removeprefix("window.TRACE_TERRAIN = ").removesuffix(";\n"))
    assert data["crs"] == "EPSG:32642"
    assert (data["nx"], data["ny"], data["step_m"]) == (94, 85, 120)
    assert (data["west"], data["north"]) == (449640, 5745720)
    heights = data["heights"]
    assert len(heights) == data["nx"] * data["ny"] and all(map(math.isfinite, heights))
    assert (min(heights), max(heights)) == (271.0, 324.2)
    assert data["source"]["vertical_datum"] == "EGM2008"
    assert data["source"]["license_url"].endswith("/INFO/eula_F.pdf")


def test_distributed_viewer_matches_source_assets() -> None:
    root = Path(__file__).resolve().parents[1]
    pack = runpy.run_path(str(root / "scripts" / "pack_terrain_view.py"))["pack"]
    html = (root / "docs/atbasar-3d.html").read_bytes()
    assert pack(root / "docs/index.html").encode("utf-8") == html
    with ZipFile(root / "docs/atlas-offline.zip") as archive:
        assert archive.namelist() == ["ATBASAR.html"]
        assert archive.read("ATBASAR.html") == html


def test_meeting_markers_match_the_published_transect() -> None:
    root = Path(__file__).resolve().parents[1]
    geojson = json.loads((root / "docs/atbasar.geojson").read_text(encoding="utf-8"))
    source = runpy.run_path(str(root / "scripts/meeting_geojson.py"))
    assert source["build"]() == geojson
    markers = [
        item
        for item in geojson["features"]
        if "Высота поверхности, м EGM2008" in item["properties"]
    ]
    assert [
        (p["Расстояние от А, км"], p["Высота поверхности, м EGM2008"])
        for p in (item["properties"] for item in markers)
    ] == [(3.0, 310.6), (7.44, 273.7), (10.2, 288.2)]
    for item in markers:
        lon, lat = item["geometry"]["coordinates"]
        assert 68.26 < lon < 68.44 and 51.76 < lat < 51.87
