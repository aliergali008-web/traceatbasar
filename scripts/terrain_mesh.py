"""Build the GitHub 3D terrain preview. See docs/terrain.md for source and licence."""

import argparse
import json
import math
import re
import struct
from collections.abc import Iterator
from pathlib import Path

Vertex = tuple[float, float, float]
Facet = tuple[Vertex, Vertex, Vertex]
ROOT = Path(__file__).resolve().parents[1]


def terrain_facets(grid: dict, exaggeration: float) -> Iterator[Facet]:
    nx, ny = grid["nx"], grid["ny"]
    heights = grid["heights"]
    step = grid["step_m"]
    if grid["crs"] != "EPSG:32642" or min(nx, ny) < 2 or len(heights) != nx * ny:
        raise ValueError("Expected a rectangular UTM 42N elevation grid")
    if not all(math.isfinite(v) for v in heights) or not all(
        math.isfinite(v) and v > 0 for v in (step, exaggeration)
    ):
        raise ValueError("Expected finite elevations, positive spacing and exaggeration")
    low = min(heights)
    top = [
        ((i % nx) * step, (ny - 1 - i // nx) * step, (h - low) * exaggeration)
        for i, h in enumerate(heights)
    ]
    for row in range(ny - 1):
        for col in range(nx - 1):
            i = row * nx + col
            nw, ne, sw, se = top[i], top[i + 1], top[i + nx], top[i + nx + 1]
            yield nw, sw, se
            yield nw, se, ne

    # Clockwise around the top, viewed from above. Keep each boundary sample
    # on the base rim too, so no side wall terminates mid-edge on another face.
    rim = top[:nx] + top[2 * nx - 1 :: nx] + top[-2 : -nx - 1 : -1] + top[(ny - 2) * nx : 0 : -nx]
    base_z = -step
    center = ((nx - 1) * step / 2, (ny - 1) * step / 2, base_z)
    for i, a in enumerate(rim):
        b = rim[(i + 1) % len(rim)]
        foot_a = (a[0], a[1], base_z)
        foot_b = (b[0], b[1], base_z)
        yield a, b, foot_b
        yield a, foot_b, foot_a
        yield center, foot_a, foot_b


def facet_record(facet: Facet) -> bytes:
    a, b, c = facet
    u = [bi - ai for ai, bi in zip(a, b)]
    v = [ci - ai for ai, ci in zip(a, c)]
    normal = (
        u[1] * v[2] - u[2] * v[1],
        u[2] * v[0] - u[0] * v[2],
        u[0] * v[1] - u[1] * v[0],
    )
    size = math.hypot(*normal)
    return struct.pack("<12fH", *(n / size for n in normal), *a, *b, *c, 0)


def build(source: Path, destination: Path, exaggeration: float) -> None:
    match = re.fullmatch(
        r"\s*window\.TRACE_TERRAIN\s*=\s*(\{.*\})\s*;?\s*", source.read_text(), flags=re.DOTALL
    )
    if not match:
        raise ValueError("Expected window.TRACE_TERRAIN with JSON data")
    grid = json.loads(match.group(1))
    records = bytearray()
    for facet in terrain_facets(grid, exaggeration):
        records.extend(facet_record(facet))
    header = b"TRACE Atbasar terrain | source and licence: docs/terrain.md"
    destination.write_bytes(struct.pack("<80sI", header, len(records) // 50) + records)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--input", type=Path, default=ROOT / "docs/terrain-data.js")
    parser.add_argument("--output", type=Path, default=ROOT / "docs/atbasar-terrain.stl")
    parser.add_argument("--exaggeration", type=float, default=10.0)
    args = parser.parse_args()
    build(args.input, args.output, args.exaggeration)
