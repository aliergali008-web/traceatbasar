import json
import math
import runpy
from pathlib import Path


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
    assert pack(root / "docs/index.html") == (root / "docs/atbasar-3d.html").read_text(
        encoding="utf-8"
    )
