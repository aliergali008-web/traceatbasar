"""Synthetic planar 20 m to 30 m flood-observation aggregation."""

from dataclasses import dataclass
from math import ceil, floor, isfinite

import numpy as np

from .grid import GridSpec

CLASSES = ("dry", "flood", "permanent_water", "unknown", "nodata")


@dataclass(frozen=True)
class Aggregation:
    area_m2: dict[str, np.ndarray]
    valid_fraction: np.ndarray
    wet_fraction: np.ndarray
    labels: np.ndarray


def aggregate_20_to_30(source, west, north, target: GridSpec, domain_bounds=None) -> Aggregation:
    """Aggregate cell intersections in EPSG:32642, optionally clipping to a rectangle."""
    source = np.asarray(source)
    if source.ndim != 2 or not source.size or not np.isin(source, CLASSES).all():
        raise ValueError("expected a nonempty rectangular array of supported class names")
    if target.resolution != 30 or not all(map(isfinite, (west, north))):
        raise ValueError("expected a finite 20 m source origin and a 30 m target")
    left, bottom, right, top = target.bounds if domain_bounds is None else domain_bounds
    if not all(map(isfinite, (left, bottom, right, top))) or left >= right or bottom >= top:
        raise ValueError("domain bounds must be finite and ordered")

    dims = (target.height, target.width)
    areas = {label: np.zeros(dims) for label in (*CLASSES, "outside_domain", "uncovered")}
    for row, col in np.ndindex(dims):
        x = target.west + col * 30
        y = target.north - row * 30
        x0, x1 = max(x, left), min(x + 30, right)
        y0, y1 = max(y - 30, bottom), min(y, top)
        inside = max(0, x1 - x0) * max(0, y1 - y0)
        areas["outside_domain"][row, col] = 900 - inside
        if not inside:
            continue
        covered = 0.0
        for i in range(
            max(0, floor((north - y1) / 20)), min(source.shape[0], ceil((north - y0) / 20))
        ):
            sy = north - 20 * i
            height = min(y1, sy) - max(y0, sy - 20)
            for j in range(
                max(0, floor((x0 - west) / 20)), min(source.shape[1], ceil((x1 - west) / 20))
            ):
                sx = west + 20 * j
                overlap = max(0, min(x1, sx + 20) - max(x0, sx)) * max(0, height)
                areas[source[i, j]][row, col] += overlap
                covered += overlap
        areas["uncovered"][row, col] = max(0.0, inside - covered)

    valid = areas["flood"] + areas["dry"]
    wet = np.divide(areas["flood"], valid, out=np.full(dims, np.nan), where=valid > 0)
    eligible = valid >= 0.8 * 900
    labels = np.full(dims, "unknown", dtype="<U15")
    labels[areas["permanent_water"] == 900] = "permanent_water"
    labels[areas["outside_domain"] + areas["uncovered"] + areas["nodata"] == 900] = "nodata"
    labels[eligible & (wet >= 0.8)] = "flood"
    labels[eligible & (wet <= 0.2)] = "dry"
    return Aggregation(areas, valid / 900, wet, labels)


def verify_fixture():
    from .grid import aligned_grid

    grid = aligned_grid((0, 0, 60, 60), 30)
    source = [["flood", "dry", "dry"]] * 3
    result = aggregate_20_to_30(source, 0, 60, grid)
    total = float(result.area_m2["flood"].sum())
    if total != 1200 or not np.all(sum(result.area_m2.values()) == 900):
        raise ValueError("synthetic overlap area invariant failed")
    return {
        "test": "T-EO-03",
        "synthetic": True,
        "flood_area_m2": total,
        "target_area_m2": grid.area_m2,
        "labels": result.labels.tolist(),
    }
