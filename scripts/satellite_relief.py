"""Drape the georeferenced summer Sentinel-2 image over the public Atbasar surface."""

import argparse
import hashlib
import json
from pathlib import Path

import numpy as np
from city_relief import AZ, INK, MUTED, PAPER, VER, project
from matplotlib.backends.backend_agg import FigureCanvasAgg
from matplotlib.figure import Figure
from matplotlib.lines import Line2D
from PIL import Image
from terrain_poster import read_layer

ROOT = Path(__file__).resolve().parents[1] / "docs"


def textured_surface(x, y, z, image, west, south, bounds):
    """Rasterize surface triangles, interpolating source coordinates per output pixel."""
    uv = project(x, y, z)
    unit = 7.5  # metres in projected picture space per render pixel
    left, bottom = np.floor(uv.min(axis=(0, 1)) / unit) * unit
    right, top = np.ceil(uv.max(axis=(0, 1)) / unit) * unit
    pixel = (uv - [left, top]) / [unit, -unit]
    raster = np.zeros(
        (round((top - bottom) / unit), round((right - left) / unit), 4), dtype=np.uint8
    )
    cells = np.arange(z.size).reshape(z.shape)[:-1, :-1].ravel()
    nx = z.shape[1]
    triangles = np.vstack(
        (
            np.column_stack((cells, cells + nx, cells + 1)),
            np.column_stack((cells + 1, cells + nx, cells + nx + 1)),
        )
    )
    depth = (x * np.sin(AZ) + y * np.cos(AZ)).ravel()
    ih, iw = image.shape[:2]
    xmin, ymin, xmax, ymax = bounds
    texture = np.column_stack(
        (
            ((x + west - xmin) * iw / (xmax - xmin) - 0.5).ravel(),
            ((ymax - y - south) * ih / (ymax - ymin) - 0.5).ravel(),
        )
    )
    vertices = pixel.reshape(-1, 2)
    for indices in triangles[np.argsort(-depth[triangles].mean(axis=1), kind="stable")]:
        tri = vertices[indices]
        lo = np.maximum(0, np.floor(tri.min(axis=0)).astype(int))
        hi = np.minimum(raster.shape[1::-1], np.ceil(tri.max(axis=0)).astype(int))
        sx, sy = lo
        ex, ey = hi
        if sx >= ex or sy >= ey:
            continue
        yy, xx = np.ogrid[sy:ey, sx:ex]
        px, py = xx + 0.5 - tri[0, 0], yy + 0.5 - tri[0, 1]
        a, b = tri[1] - tri[0]
        c, d = tri[2] - tri[0]
        det = a * d - b * c
        if abs(det) < 1e-9:
            continue
        u, v = (d * px - c * py) / det, (-b * px + a * py) / det
        inside = (u >= -1e-8) & (v >= -1e-8) & (u + v <= 1 + 1e-8)
        p, q, r = texture[indices]
        coords = p + u[inside, None] * (q - p) + v[inside, None] * (r - p)
        coords = np.clip(coords, [0, 0], [iw - 1, ih - 1])
        ix, iy = coords.astype(int).T
        fx, fy = (coords - np.column_stack((ix, iy))).T
        jx, jy = np.minimum(ix + 1, iw - 1), np.minimum(iy + 1, ih - 1)
        colors = (1 - fy[:, None]) * (
            (1 - fx[:, None]) * image[iy, ix] + fx[:, None] * image[iy, jx]
        ) + fy[:, None] * ((1 - fx[:, None]) * image[jy, ix] + fx[:, None] * image[jy, jx])
        patch = raster[sy:ey, sx:ex]
        patch[inside, :3] = np.rint(colors).astype(np.uint8)
        patch[inside, 3] = 255
    return raster, (left, right, bottom, top)


def render(output):
    grid = read_layer("terrain-data.js")
    city = read_layer("city-data.js")
    overlay = read_layer("overlay-data.js")
    meta = json.loads((ROOT / "atbasar-summer.json").read_text())
    source = meta["source"]
    day = source["datetime"][:10]
    if not ("2015-01-01" < day < "2024-01-01" and day[5:7] in ("06", "07", "08")):
        raise ValueError("Expected a pre-2024 summer acquisition")
    assert meta["crs"] == grid["crs"] == city["crs"] == overlay["crs"] == "EPSG:32642"
    texture = ROOT / "atbasar-summer.jpg"
    if hashlib.sha256(texture.read_bytes()).hexdigest() != meta["jpegSha256"]:
        raise ValueError("Satellite image checksum differs from its sidecar")
    rgb = np.asarray(Image.open(texture).convert("RGB"))
    if rgb.shape[:2] != (meta["height"], meta["width"]):
        raise ValueError("Satellite metadata and image dimensions differ")
    z = np.asarray(grid["heights"]).reshape(grid["ny"], grid["nx"])
    ny, nx = z.shape
    step = grid["step_m"]
    west, north = grid["west"], grid["north"]
    south = north - (ny - 1) * step
    east = west + (nx - 1) * step
    if not np.allclose(meta["bounds"], [west, south, east, north], rtol=0, atol=0.01):
        raise ValueError("Satellite pixel bounds do not match the surface")
    x, y = np.meshgrid(np.arange(nx) * step, (ny - 1 - np.arange(ny)) * step)
    uv = project(x, y, z)
    surface, extent = textured_surface(x, y, z, rgb, west, south, meta["bounds"])
    base = project(x, y, 253)
    fig = Figure(figsize=(15, 9), facecolor=PAPER)
    FigureCanvasAgg(fig)

    def text(x, y, s, size, **kwargs):
        fig.text(x, y, s, fontsize=size, color=kwargs.pop("color", INK), **kwargs)

    format_day = ".".join(reversed(day.split("-")))
    text(0.046, 0.951, "TRACE ATBASAR    /    КАЗАХСТАН", 10, weight="bold", color=MUTED)
    text(0.044, 0.875, "Атбасар со спутника", 38, family="DejaVu Serif")
    text(0.046, 0.826, f"Снимок Sentinel-2 от {format_day} на трёхмерной модели долины Жабая", 15)
    ax = fig.add_axes([0.026, 0.207, 0.738, 0.605], aspect="equal")
    ax.axis("off")
    for edge, color in [(np.s_[-1, :], "#9e9a83"), (np.s_[:, 0], "#878b78")]:
        ax.fill(*np.vstack((uv[edge], base[edge][::-1])).T, color=color, ec="#7e8274", lw=0.5)
    ax.imshow(surface, extent=extent, origin="upper", interpolation="antialiased", zorder=2)
    marker = next(f for f in overlay["features"] if f["type"] == "point" and f["name"] == "Атбасар")
    row = round((north - marker["coordinates"][1]) / step)
    transect = z[row]
    ax.plot(*uv[row].T, color="#282e23", lw=1.65, zorder=3)
    ax.plot(*uv[row].T, color="#fff1c4", dashes=(5, 4), lw=1.15, zorder=4)
    for end, letter, offset in [(0, "А", -7), (-1, "Б", 8)]:
        ax.annotate(
            letter,
            uv[row, end],
            xytext=(offset, 6),
            textcoords="offset points",
            color=INK,
            weight="bold",
            ha="center",
            zorder=5,
            bbox={"boxstyle": "round,pad=.17", "fc": PAPER, "ec": "none"},
        )

    def label(e, n, title, offset):
        i, j = (e - west) / step, (north - n) / step
        a, b = int(i), int(j)
        u, v = i - a, j - b
        h = (
            (1 - u) * (1 - v) * z[b, a]
            + u * (1 - v) * z[b, a + 1]
            + (1 - u) * v * z[b + 1, a]
            + u * v * z[b + 1, a + 1]
        )
        xy = project(e - west, n - south, h)
        ax.scatter(*xy, s=19, c="#e6ae4b", ec="#292b23", lw=1, zorder=6)
        ax.annotate(
            title,
            xy,
            xytext=offset,
            textcoords="offset points",
            weight="bold",
            ha="center",
            fontsize=11,
            color=INK,
            zorder=7,
            bbox={"boxstyle": "round,pad=.27", "fc": PAPER, "ec": "none", "alpha": 0.98},
            arrowprops={"arrowstyle": "-", "color": "#eadcbf", "lw": 1.4},
        )

    station = next(p for p in city["labels"] if p["kind"] == "rail")
    e, n = station["xy"]
    label(e, n, station["name"], (-82, -22))
    river = next(f for f in overlay["features"] if f["type"] == "line")
    coords = river["coordinates"]
    label(*coords[len(coords) // 4], "Жабай", (40, 22))
    ax.set_xlim(uv[..., 0].min() - 420, uv[..., 0].max() + 200)
    ax.set_ylim(base[..., 1].min() - 350, uv[..., 1].max() + 250)
    origin = np.array([ax.get_xlim()[0] + 700, ax.get_ylim()[0] + 750])
    for letter, dx, dy in [("С", 0, 1), ("В", 1, 0)]:
        vector = project(dx, dy, 270)
        end = origin + 540 * vector / np.linalg.norm(vector)
        ax.annotate("", xy=end, xytext=origin, arrowprops={"arrowstyle": "-|>", "color": INK})
        ax.text(*end, letter, ha="center", va="bottom", fontsize=9, color=INK)
    text(0.775, 0.739, "У станции Атбасар-1", 15, weight="bold")
    text(0.775, 0.705, "Тот же снимок · вид сверху", 10, color=MUTED)
    inset = fig.add_axes([0.775, 0.493, 0.182, 0.183])
    inset.axis("off")
    physical_extent = (west, east, south, north)
    inset.imshow(rgb, extent=physical_extent, origin="upper", interpolation="nearest")
    inset.set_xlim(e - 1300, e + 1300)
    inset.set_ylim(n - 760, n + 760)
    inset.scatter(e, n, s=45, facecolor="none", edgecolor="#fff1c4", linewidth=1.35)
    inset.plot([e - 1120, e - 620], [n - 590, n - 590], color="white", lw=2)
    inset.text(e - 1120, n - 540, "500 м", color="white", weight="bold", fontsize=8)
    text(0.775, 0.45, "Разрез А–Б", 15, weight="bold")
    text(0.775, 0.415, "Высота поверхности, м EGM2008", 10, color=MUTED)
    profile = fig.add_axes([0.786, 0.276, 0.166, 0.101], facecolor=PAPER)
    dist = np.arange(nx) * step / 1000
    idx = int(np.argmin(transect))
    profile.fill_between(dist, transect, 260, color="#d3d8bc")
    profile.plot(dist, transect, color="#4a6653", lw=1.25)
    profile.scatter(dist[idx], transect[idx], s=18, c="#9c542d", zorder=3)
    profile.set(xlim=(0, dist[-1]), ylim=(265, 330), xticks=[0, 5, 10], yticks=[270, 310])
    profile.tick_params(labelsize=8, length=2, color=MUTED, labelcolor=MUTED)
    for name, spine in profile.spines.items():
        spine.set_visible(name in ("bottom", "left"))
        spine.set_color("#a8b6a4")
    text(0.949, 0.25, "км", 8)
    caption = f"Минимум {transect[idx]:.1f} м на {dist[idx]:.2f} км".replace(".", ",")
    text(0.775, 0.205, caption, 10, color=MUTED)
    fig.add_artist(Line2D([0.046, 0.955], [0.17, 0.17], color="#adbaaa", lw=0.8))
    text(0.046, 0.133, "Снимок · естественные цвета", 11, weight="bold")
    text(0.046, 0.104, f"Sentinel-2 L2A · {format_day} · видимые каналы RGB", 10)
    text(0.49, 0.133, "Рельеф · Copernicus DEM GLO-30", 11, weight="bold")
    text(0.49, 0.104, f"Сетка {step} м · EGM2008 · вертикальный масштаб ×{VER}", 10)
    text(
        0.046,
        0.073,
        source["credit"] + "   ·   Ориентиры: © OpenStreetMap contributors · ODbL 1.0",
        8,
        color=MUTED,
    )
    text(0.046, 0.046, grid["source"]["attribution"], 7.5, color=MUTED)
    text(0.046, 0.023, grid["source"]["liability"], 7.5, color=MUTED)
    fig.savefig(output, dpi=185, facecolor=PAPER, pil_kwargs={"quality": 94, "subsampling": 0})


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path, nargs="?", default=ROOT / "atbasar-satellite-3d.jpg")
    render(parser.parse_args().output)
