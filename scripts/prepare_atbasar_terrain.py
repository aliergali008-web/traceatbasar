"""Generate the offline Atbasar surface preview from a pinned Copernicus GLO-30 COG.

Download SOURCE_URL below, then run:
    uv run python scripts/prepare_atbasar_terrain.py tile.tif docs/terrain-data.js
"""

import argparse
import hashlib
import json
from pathlib import Path

import numpy as np
import rasterio
from pyproj import Transformer

TILE = "Copernicus_DSM_COG_10_N51_00_E068_00_DEM"
TILE_ROOT = f"https://copernicus-dem-30m.s3.amazonaws.com/{TILE}"
SOURCE_URL = f"{TILE_ROOT}/{TILE}.tif"
SOURCE_SHA = "285f6f28bb5854daf19cf9135669817324c88af8924c19cd787b077c9655eede"

# UTM coordinates are sample centres. Rows run north to south.
WEST, NORTH = 449640, 5745720
STEP, NX, NY = 120, 94, 85


def render(source: Path) -> str:
    with source.open("rb") as stream:
        if hashlib.file_digest(stream, "sha256").hexdigest() != SOURCE_SHA:
            raise ValueError(f"Unexpected Copernicus tile. Expected SHA-256 {SOURCE_SHA}")

    eastings, northings = np.meshgrid(WEST + np.arange(NX) * STEP, NORTH - np.arange(NY) * STEP)
    to_geographic = Transformer.from_crs("EPSG:32642", "EPSG:4326", always_xy=True)
    lon, lat = to_geographic.transform(eastings, northings)
    with rasterio.open(source) as ds:
        if ds.crs != rasterio.crs.CRS.from_epsg(4326) or ds.count != 1:
            raise ValueError("Expected a single-band WGS 84 tile")
        rows, cols = rasterio.transform.rowcol(ds.transform, lon.ravel(), lat.ravel())
        if min(rows) < 0 or min(cols) < 0 or max(rows) >= ds.height or max(cols) >= ds.width:
            raise ValueError("Grid extends beyond the tile")
        window = rasterio.windows.Window.from_slices(
            (min(rows), max(rows) + 1), (min(cols), max(cols) + 1)
        )
        band = ds.read(1, window=window, masked=True)
        samples = band[rows - min(rows), cols - min(cols)]
        if np.ma.getmaskarray(samples).any() or not np.isfinite(samples.data).all():
            raise ValueError("Missing surface height in the preview grid")
    data = {
        "nx": NX,
        "ny": NY,
        "west": WEST,
        "north": NORTH,
        "step_m": STEP,
        "crs": "EPSG:32642",
        "heights": np.round(samples.data.astype(float), 1).tolist(),
        "source": {
            "name": "Copernicus DEM GLO-30 Public",
            "type": "Digital Surface Model",
            "vertical_datum": "EGM2008",
            "method": "Nearest source pixel centre, sampled every 120 m; heights rounded to 0.1 m.",
            "url": SOURCE_URL,
            "sha256": SOURCE_SHA,
            "metadata_url": f"{TILE_ROOT}/Copernicus_DSM_10_N51_00_E068_00.xml",
            "tile_version": "01",
            "license_url": f"{TILE_ROOT}/INFO/eula_F.pdf",
            "attribution": "produced using Copernicus WorldDEM-30 © DLR e.V. 2010-2014 and "
            "© Airbus Defence and Space GmbH 2014-2018 provided under COPERNICUS by the European "
            "Union and ESA; all rights reserved",
            "liability": "The organisations in charge of the Copernicus programme by law or by "
            "delegation do not incur any liability for any use of the Copernicus WorldDEM-30",
        },
    }
    return (
        "window.TRACE_TERRAIN = "
        + json.dumps(data, ensure_ascii=False, allow_nan=False, separators=(",", ":"))
        + ";\n"
    )


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, epilog=f"Source tile: {SOURCE_URL}")
    parser.add_argument("tile", type=Path)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    if args.tile.resolve() == args.output.resolve():
        parser.error("Use different paths for the source tile and output")
    try:
        args.output.write_bytes(render(args.tile).encode("utf-8"))
    except (OSError, ValueError) as exc:
        parser.exit(1, f"Terrain generation failed: {exc}\n")


if __name__ == "__main__":
    main()
