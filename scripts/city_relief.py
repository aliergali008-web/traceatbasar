"""Render the Atbasar city relief from the three bundled public layers (Matplotlib 3.10)."""

import argparse
import itertools
from pathlib import Path

import numpy as np
from matplotlib import colors
from matplotlib.backends.backend_agg import FigureCanvasAgg
from matplotlib.collections import LineCollection, TriMesh
from matplotlib.figure import Figure
from matplotlib.lines import Line2D
from matplotlib.tri import Triangulation
from terrain_poster import read_layer

INK = "#203d38"
MUTED = "#536961"
PAPER = "#f9f8f1"
BLUE = "#166783"
RAIL = "#76462e"
STREET = "#5d6357"
VER = 10
AZ = np.deg2rad(20)
EL = np.deg2rad(36)


def project(x, y, h):
    return np.stack(
        (
            x * np.cos(AZ) - y * np.sin(AZ),
            (x * np.sin(AZ) + y * np.cos(AZ)) * np.sin(EL) + (h - 270) * VER * np.cos(EL),
        ),
        axis=-1,
    )


def render(output: Path) -> None:
    grid = read_layer("terrain-data.js")
    city = read_layer("city-data.js")
    context = read_layer("overlay-data.js")
    assert grid["crs"] == city["crs"] == context["crs"] == "EPSG:32642"
    step = grid["step_m"]
    z = np.array(grid["heights"]).reshape(grid["ny"], grid["nx"])
    ny, nx = z.shape
    west, north = grid["west"], grid["north"]
    south = north - (ny - 1) * step
    x, y = np.meshgrid(np.arange(nx) * step, (ny - 1 - np.arange(ny)) * step)
    cmap = colors.LinearSegmentedColormap.from_list(
        "atbasar", ["#8fb9a8", "#b6cbb0", "#dbe0bc", "#efdab3", "#d6a776", "#ac7754"]
    )
    norm = colors.Normalize(270, 325)

    def height(e, n):
        i = np.clip((e - west) / step, 0, nx - 1)
        j = np.clip((north - n) / step, 0, ny - 1)
        a = np.minimum(i.astype(int), nx - 2)
        b = np.minimum(j.astype(int), ny - 2)
        u, v = i - a, j - b
        return (
            (1 - u) * (1 - v) * z[b, a]
            + u * (1 - v) * z[b, a + 1]
            + (1 - u) * v * z[b + 1, a]
            + u * v * z[b + 1, a + 1]
        )

    def drape(coords):
        coords = np.asarray(coords)
        points = []
        for p, q in itertools.pairwise(coords):
            count = max(1, int(np.ceil(np.linalg.norm(q - p) / (step / 2))))
            points.extend(np.linspace(p, q, count, endpoint=False))
        points.append(coords[-1])
        e, n = np.array(points).T
        return project(e - west, n - south, height(e, n))

    fig = Figure(figsize=(15, 8.8), facecolor=PAPER)
    FigureCanvasAgg(fig)

    def text(x, y, s, size, **kwargs):
        fig.text(x, y, s, fontsize=size, color=kwargs.pop("color", INK), **kwargs)

    text(0.045, 0.955, "TRACE ATBASAR     /     КАЗАХСТАН", 10, weight="bold", color=MUTED)
    text(0.044, 0.876, "Атбасар и долина Жабая", 39, family="DejaVu Serif")
    text(0.047, 0.827, "Городские улицы, железная дорога и русло реки на модели поверхности", 14)
    ax = fig.add_axes([0.035, 0.21, 0.72, 0.61], aspect="equal")
    ax.axis("off")
    uv = project(x, y, z)
    base = project(x, y, 253)
    for edge in (np.s_[-1, :], np.s_[:, 0]):
        cap, bottom = uv[edge], base[edge]
        boundary = np.vstack((cap, bottom[::-1]))
        ax.fill(*boundary.T, color="#b3b09c" if edge[0] == -1 else "#a2a693", ec="#898f7f", lw=0.55)
        for level in (260, 270):
            pts = project(x[edge], y[edge], level)
            ax.plot(*pts.T, color="#899583", lw=0.45)
    cells = np.arange(nx * ny).reshape(ny, nx)[:-1, :-1].ravel()
    triangles = np.vstack(
        (
            np.column_stack((cells, cells + nx, cells + 1)),
            np.column_stack((cells + 1, cells + nx, cells + nx + 1)),
        )
    )
    # Painter order is far to near in the projected view.
    depth = (x * np.sin(AZ) + y * np.cos(AZ)).ravel()
    triangles = triangles[np.argsort(-depth[triangles].mean(axis=1))]
    gy, gx = np.gradient(z, step)
    shade = np.clip((gx + gy) * 1.8, -0.20, 0.16)
    rgb = np.clip(cmap(norm(z))[..., :3] + shade[..., None], 0, 1)
    mesh = TriMesh(Triangulation(uv[..., 0].ravel(), uv[..., 1].ravel(), triangles))
    mesh.set_facecolors(rgb.reshape(-1, 3))
    ax.add_collection(mesh)
    for kind, colour, lw in (
        ("street", STREET, 0.47),
        ("major", "#805d40", 0.95),
        ("rail", RAIL, 1.65),
    ):
        segments = [drape(line["xy"]) for line in city["lines"] if line["kind"] == kind]
        ax.add_collection(LineCollection(segments, colors=colour, linewidths=lw, zorder=3))
        if kind == "rail":
            ax.add_collection(
                LineCollection(
                    segments, colors="#fcf4de", linewidths=0.65, linestyles=(0, (3, 3)), zorder=4
                )
            )
    river = next(f for f in context["features"] if f["type"] == "line")
    water = drape(river["coordinates"])
    ax.plot(*water.T, color="#eaf3e8", lw=3.15, zorder=5)
    ax.plot(*water.T, color=BLUE, lw=1.85, zorder=6)

    marker = next(f for f in context["features"] if f["type"] == "point" and f["name"] == "Атбасар")
    row = round((north - marker["coordinates"][1]) / step)
    transect = z[row]
    section = uv[row]
    ax.plot(*section.T, color=PAPER, lw=2.5, zorder=6)
    ax.plot(*section.T, color="#823e22", lw=1.15, dashes=(5, 4), zorder=7)
    for endpoint, letter, shift in [(section[0], "А", -8), (section[-1], "Б", 8)]:
        ax.annotate(
            letter,
            endpoint,
            xytext=(shift, 4),
            textcoords="offset points",
            color="#823e22",
            weight="bold",
            ha="center",
            fontsize=11,
            zorder=9,
        )

    def label(xy, name, offset, color):
        ax.annotate(
            name,
            xy,
            xytext=offset,
            textcoords="offset points",
            fontsize=11,
            color=color,
            weight="bold",
            ha="center",
            zorder=9,
            bbox={"boxstyle": "round,pad=.28", "fc": PAPER, "ec": "none", "alpha": 0.94},
            arrowprops={"arrowstyle": "-", "color": color, "lw": 1.1},
        )
        ax.scatter(*xy, s=18, c=color, edgecolors=PAPER, linewidths=0.8, zorder=8)

    for index, name, offset in [(0, "Ст. Атбасар-1", (-76, -27)), (1, "ул. Нурсеитова", (-78, 20))]:
        e, n = np.array(city["labels"][index]["xy"])
        label(project(e - west, n - south, height(e, n)), name, offset, INK)
    label(water[len(water) // 3], "Жабай", (48, 24), BLUE)
    ax.set_xlim(uv[..., 0].min() - 450, uv[..., 0].max() + 300)
    ax.set_ylim(base[..., 1].min() - 550, uv[..., 1].max() + 360)
    # Show both horizontal axes in their actual projected directions.
    origin = np.array([ax.get_xlim()[0] + 900, ax.get_ylim()[0] + 850])
    for name, dx, dy in [("С", 0, 1), ("В", 1, 0)]:
        direction = project(dx, dy, 270)
        dest = origin + 560 * direction / np.linalg.norm(direction)
        ax.annotate(
            "",
            xy=dest,
            xytext=origin,
            xycoords="data",
            arrowprops={"arrowstyle": "-|>", "lw": 1.2, "color": INK},
        )
        ax.text(*dest, name, fontsize=9, color=INK, ha="center", va="bottom")

    text(0.77, 0.745, "Высота поверхности", 15, weight="bold")
    text(0.77, 0.708, "Метры над геоидом EGM2008", 10, color=MUTED)
    ramp = fig.add_axes([0.77, 0.663, 0.18, 0.023])
    ramp.imshow(np.linspace(0, 1, 256)[None, :], cmap=cmap, aspect="auto", extent=(270, 325, 0, 1))
    ramp.set(xticks=[270, 295, 325], yticks=[])
    ramp.tick_params(labelsize=9, length=0, pad=5, labelcolor=INK)
    for spine in ramp.spines.values():
        spine.set_visible(False)
    text(0.77, 0.556, "Обозначения", 15, weight="bold")
    glyph = fig.add_axes([0.77, 0.425, 0.18, 0.10])
    glyph.axis("off")
    glyph.set(xlim=(0, 1), ylim=(0, 3))
    for k, (colour, title) in enumerate(
        [(BLUE, "Русло Жабая"), (RAIL, "Железная дорога"), (STREET, "Улицы")]
    ):
        gy = 2.7 - k
        glyph.plot([0, 0.16], [gy, gy], color=colour, lw=2 if k < 2 else 0.9)
        if k == 1:
            glyph.plot([0, 0.16], [gy, gy], color=PAPER, lw=0.7, dashes=[3, 3])
        glyph.text(0.22, gy, title, va="center", fontsize=10, color=INK)
    text(0.77, 0.351, "Разрез А–Б · запад — восток", 13, weight="bold")
    minimum = int(np.argmin(transect))
    caption = f"Минимум {transect[minimum]:.1f} м на {minimum * step / 1000:.2f} км".replace(
        ".", ","
    )
    text(0.77, 0.321, caption, 9, color=MUTED)
    profile = fig.add_axes([0.777, 0.217, 0.174, 0.078])
    distance = np.arange(nx) * step / 1000
    profile.fill_between(distance, transect, 265, color="#d8dfc3")
    profile.plot(distance, transect, color="#52715b", linewidth=1.1)
    profile.scatter(distance[minimum], transect[minimum], s=16, color="#823e22", zorder=3)
    profile.set(xlim=(0, distance[-1]), ylim=(265, 330), xticks=[0, 5, 10], yticks=[270, 310])
    profile.tick_params(labelsize=8, length=2, color=MUTED, labelcolor=MUTED, pad=2)
    profile.set_facecolor(PAPER)
    for side, spine in profile.spines.items():
        spine.set_visible(side in ("left", "bottom"))
        spine.set_color("#a8b6a4")
    text(0.953, 0.199, "км", 8, color=MUTED)
    text(0.745, 0.297, "м", 8, color=MUTED)
    fig.add_artist(Line2D([0.046, 0.955], [0.175, 0.175], color="#adbaaa", lw=0.8))
    text(
        0.046,
        0.130,
        f"Вертикальный масштаб ×{VER}   ·   Шаг сетки {step} м   ·   Поверхность включает здания и растительность. Объекты показаны по современной карте.",
        11,
    )
    text(
        0.046,
        0.092,
        "Поверхность: Copernicus DEM GLO-30 Public.    География: © OpenStreetMap contributors · ODbL 1.0 · openstreetmap.org/copyright",
        9,
        color=MUTED,
    )
    text(0.046, 0.052, grid["source"]["attribution"], 7.8, color=MUTED)
    text(0.046, 0.028, grid["source"]["liability"], 7.8, color=MUTED)
    fig.savefig(output, dpi=160, facecolor=PAPER)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path, nargs="?", default=Path("docs/city-relief.png"))
    render(parser.parse_args().output)
