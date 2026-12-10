"""Projected, north-up pixel areas on a common 60 metre lattice."""

from math import ceil, floor, isfinite
from typing import Literal

import numpy as np
from affine import Affine
from pydantic import model_validator
from pyproj import Transformer
from rasterio.features import geometry_mask
from rasterio.warp import Resampling, reproject
from shapely.geometry import shape

from .common import Base


class GridSpec(Base):
    crs: Literal["EPSG:32642"] = "EPSG:32642"
    registration: Literal["PixelIsArea"] = "PixelIsArea"
    resolution: Literal[30, 60]
    west: int
    north: int
    width: int
    height: int

    @model_validator(mode="after")
    def validate_geometry(self):
        if self.width <= 0 or self.height <= 0:
            raise ValueError("grid dimensions must be positive")
        if any(v % 60 for v in self.bounds):
            raise ValueError("outer edges must lie on the common 60 m lattice")
        return self

    @property
    def bounds(self):
        return (
            self.west,
            self.north - self.height * self.resolution,
            self.west + self.width * self.resolution,
            self.north,
        )

    @property
    def transform(self):
        return Affine(self.resolution, 0, self.west, 0, -self.resolution, self.north)

    @property
    def area_m2(self):
        return self.width * self.height * self.resolution**2

    def center(self, row, col):
        if not (0 <= row < self.height and 0 <= col < self.width):
            raise ValueError("pixel outside grid")
        return self.transform @ (col + 0.5, row + 0.5)

    def index(self, x, y):
        if not all(map(isfinite, (x, y))):
            raise ValueError("coordinates must be finite")
        col, row = ~self.transform @ (x, y)
        return floor(row), floor(col)


def aligned_grid(bounds, resolution):
    west, south, east, north = bounds
    if not all(map(isfinite, bounds)) or not (west < east and south < north):
        raise ValueError("bounds must be finite and ordered")
    if resolution not in (30, 60):
        raise ValueError("resolution must be 30 or 60")
    west, south = floor(west / 60) * 60, floor(south / 60) * 60
    east, north = ceil(east / 60) * 60, ceil(north / 60) * 60
    return GridSpec(
        west=west,
        north=north,
        width=(east - west) // resolution,
        height=(north - south) // resolution,
        resolution=resolution,
    )


def project_lonlat(lon, lat):
    if not (66 <= lon <= 72 and 0 <= lat <= 84):
        raise ValueError("expected longitude, latitude in northern UTM zone 42")
    return Transformer.from_crs(4326, 32642, always_xy=True).transform(lon, lat, errcheck=True)


def domain_mask(grid, geometry):
    polygon = shape(geometry)
    if (
        polygon.geom_type not in ("Polygon", "MultiPolygon")
        or polygon.is_empty
        or not polygon.is_valid
    ):
        raise ValueError("expected a valid nonempty polygon")
    return geometry_mask(
        [geometry], (grid.height, grid.width), grid.transform, all_touched=False, invert=True
    )


def warp_array(source, source_transform, source_crs, grid, *, categorical, nodata):
    source = np.asarray(source)
    if source.ndim != 2 or not source.size:
        raise ValueError("expected a nonempty two-dimensional raster")
    destination = np.full(
        (grid.height, grid.width), nodata, dtype=source.dtype if categorical else np.float64
    )
    reproject(
        source,
        destination,
        src_transform=source_transform,
        src_crs=source_crs,
        dst_transform=grid.transform,
        dst_crs=grid.crs,
        src_nodata=nodata,
        dst_nodata=nodata,
        resampling=Resampling.nearest if categorical else Resampling.bilinear,
    )
    return destination
