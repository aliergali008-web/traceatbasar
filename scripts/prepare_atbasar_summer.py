"""Export a north-up true-colour crop and its Sentinel-2 quality/provenance record."""

import argparse
import hashlib
import json
import urllib.request
from pathlib import Path

import numpy as np
import rasterio
from rasterio.enums import Resampling
from rasterio.io import MemoryFile
from rasterio.windows import from_bounds

ITEM = "S2A_42UVC_20220724_0_L2A"
STAC = f"https://earth-search.aws.element84.com/v1/collections/sentinel-2-l2a/items/{ITEM}"
BOUNDS = (449640, 5735640, 460800, 5745720)
WIDTH, HEIGHT = 744, 672


def crop(path, *, rgb):
    with rasterio.open(path) as ds:
        if ds.crs.to_epsg() != 32642 or ds.count != (3 if rgb else 1):
            raise ValueError("Unexpected asset CRS or bands")
        window = from_bounds(*BOUNDS, transform=ds.transform)
        if rgb:
            return ds.read(
                window=window, out_shape=(3, HEIGHT, WIDTH), resampling=Resampling.bilinear
            )
        return ds.read(1, window=window, resampling=Resampling.nearest)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output_dir", type=Path)
    parser.add_argument(
        "--asset-root", help="Optional local/HTTP mirror holding TCI.tif and SCL.tif"
    )
    args = parser.parse_args()
    with urllib.request.urlopen(STAC, timeout=40) as response:
        item = json.load(response)
    if item["id"] != ITEM:
        raise ValueError("Unexpected STAC item")
    assets = {k: item["assets"][k]["href"] for k in ("visual", "scl")}

    def path(key):
        return (
            assets[key]
            if not args.asset_root
            else args.asset_root.rstrip("/") + "/" + assets[key].rsplit("/", 1)[1]
        )

    with rasterio.Env(GDAL_DISABLE_READDIR_ON_OPEN="EMPTY_DIR", GDAL_HTTP_TIMEOUT="40"):
        rgb = crop(path("visual"), rgb=True)
        scl = crop(path("scl"), rgb=False)
    if scl.shape != (504, 558) or np.any(scl == 0):
        raise ValueError("Unexpected SCL crop or incomplete coverage")
    counts = {str(int(v)): int(n) for v, n in zip(*np.unique(scl, return_counts=True), strict=True)}
    with MemoryFile() as mem:
        with mem.open(
            driver="JPEG", width=WIDTH, height=HEIGHT, count=3, dtype="uint8", quality=92
        ) as dst:
            dst.write(rgb)
        jpeg = mem.read()
    meta = {
        "crs": "EPSG:32642",
        "bounds": BOUNDS,
        "boundsConvention": "outer pixel edges: west,south,east,north",
        "width": WIDTH,
        "height": HEIGHT,
        "affine": [15, 0, BOUNDS[0], 0, -15, BOUNDS[3]],
        "pixelSizeMetres": 15,
        "source": {
            "id": ITEM,
            "datetime": item["properties"]["datetime"],
            "url": STAC,
            "product": item["properties"]["s2:product_uri"],
            "credit": "Contains modified Copernicus Sentinel data 2022",
            "license": "https://sentinels.copernicus.eu/documents/247904/690755/Sentinel_Data_Legal_Notice",
            "catalogLicense": next(
                link["href"] for link in item["links"] if link["rel"] == "license"
            ),
            "terms": "https://dataspace.copernicus.eu/terms-and-conditions",
            "assets": assets,
            "bands": ["B04", "B03", "B02"],
            "processing": "L2A true-colour image (TCI) at 10 m, bilinear resampling to 15 m, JPEG quality 92",
        },
        "quality": {
            "sceneCloudPercent": item["properties"]["eo:cloud_cover"],
            "sclResolutionMetres": 20,
            "sclCounts": counts,
            "cloudCirrusPercent": 100 * float(np.isin(scl, [8, 9, 10]).mean()),
            "cloudShadowPercent": 100 * float((scl == 3).mean()),
            "nodataPercent": 0,
        },
        "jpegSha256": hashlib.sha256(jpeg).hexdigest(),
    }
    args.output_dir.mkdir(exist_ok=True, parents=True)
    (args.output_dir / "atbasar-summer.jpg").write_bytes(jpeg)
    (args.output_dir / "atbasar-summer.json").write_text(json.dumps(meta, indent=2) + "\n")


if __name__ == "__main__":
    main()
