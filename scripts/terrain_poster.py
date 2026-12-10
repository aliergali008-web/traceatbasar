"""Render the public Atbasar plan and a west-to-east surface profile (Matplotlib 3.10)."""

import argparse
import json
import textwrap
from pathlib import Path

import matplotlib
import matplotlib.patheffects as pe
import numpy as np
from matplotlib import colors
from matplotlib.backends.backend_agg import FigureCanvasAgg
from matplotlib.figure import Figure

ROOT = Path(__file__).resolve().parents[1]
INK = "#173e38"
PAPER = "#faf9f4"
RIVER = "#165380"
TRANSECT = "#823e22"


def read_layer(name: str) -> dict:
    script = (ROOT / "docs" / name).read_text(encoding="utf-8")
    return json.loads(script[script.index("{") : script.rindex("}") + 1])


def render(output: Path) -> None:
    grid = read_layer("terrain-data.js")
    context = read_layer("overlay-data.js")
    assert grid["crs"] == context["crs"] == "EPSG:32642"
    height = np.array(grid["heights"]).reshape(grid["ny"], grid["nx"])
    step = grid["step_m"] / 1000
    x = np.arange(grid["nx"]) * step
    length_y = (grid["ny"] - 1) * step

    def project(coords):
        pts = np.asarray(coords, dtype=float)
        return (pts[..., 0] - grid["west"]) / 1000, (pts[..., 1] - grid["north"]) / 1000 + length_y

    city = next(f for f in context["features"] if f["type"] == "point" and f["name"] == "Атбасар")
    cx, cy = project(city["coordinates"])
    row = round((length_y - cy) / step)
    line_y = length_y - row * step
    profile = height[row]
    palette = colors.LinearSegmentedColormap.from_list(
        "surface", ["#97bcb0", "#aecabd", "#dce0be", "#eac998", "#c6926a", "#84634d"]
    )
    norm = colors.Normalize(270, 325)
    rgba = palette(norm(height))[:, :, :3]
    gy, gx = np.gradient(height, grid["step_m"])
    shade = np.clip((gx - gy) * 2.4, -0.15, 0.14)
    surface = np.clip(rgba + shade[:, :, None], 0, 1)
    fig = Figure(figsize=(12.8, 8.6), facecolor=PAPER)
    FigureCanvasAgg(fig)
    fig.text(0.055, 0.95, "Рельеф Атбасара и долина Жабая", color=INK, fontsize=28, weight="bold")
    fig.text(0.056, 0.908, "Вид сверху и профиль поверхности по линии А—Б", fontsize=14, color=INK)
    ax = fig.add_axes([0.053, 0.218, 0.525, 0.641])
    ax.imshow(
        surface,
        origin="upper",
        interpolation="nearest",
        extent=(-step / 2, x[-1] + step / 2, -step / 2, length_y + step / 2),
    )
    ax.set(xlim=(0, x[-1]), ylim=(0, length_y), xticks=[], yticks=[])
    for spine in ax.spines.values():
        spine.set_color("#809c90")
    for feature in context["features"]:
        if feature["type"] == "line":
            rx, ry = project(feature["coordinates"])
            ax.plot(rx, ry, color="#f4fafb", linewidth=3.1)
            ax.plot(rx, ry, color=RIVER, linewidth=1.65)
    ax.axhline(line_y, color="white", linewidth=2.4)
    ax.axhline(line_y, linestyle=(0, (5, 4)), color=TRANSECT, linewidth=1.35)
    for xpos, align, label in [(0.18, "left", "А"), (x[-1] - 0.17, "right", "Б")]:
        ax.text(
            xpos,
            line_y + 0.19,
            label,
            weight="bold",
            color=TRANSECT,
            ha=align,
            fontsize=11,
            path_effects=[pe.withStroke(linewidth=2.5, foreground="white")],
        )
    ax.scatter(cx, cy, color=INK, s=46, edgecolors="white", linewidths=1.4, zorder=4)
    ax.annotate(
        "Атбасар",
        (cx, cy),
        xytext=(4, -18),
        textcoords="offset points",
        color=INK,
        weight="bold",
        fontsize=13,
        path_effects=[pe.withStroke(linewidth=3, foreground=PAPER)],
    )
    ax.annotate(
        "С",
        xy=(0.075, 0.90),
        xytext=(0.075, 0.95),
        xycoords="axes fraction",
        ha="center",
        fontsize=11,
        weight="bold",
        color=INK,
    )
    ax.annotate(
        "",
        xy=(0.075, 0.94),
        xytext=(0.075, 0.85),
        xycoords="axes fraction",
        arrowprops={"arrowstyle": "-|>", "color": INK, "lw": 1.8},
    )
    ax.plot([0.55, 2.55], [0.5, 0.5], color=INK, lw=2.3)
    ax.text(
        1.55,
        0.65,
        "2 км",
        ha="center",
        fontsize=10,
        color=INK,
        path_effects=[pe.withStroke(linewidth=2.5, foreground=PAPER)],
    )

    fig.text(0.612, 0.819, "Что видно на карте", color=INK, fontsize=18, weight="bold")
    fig.text(
        0.612,
        0.745,
        "Цвет показывает высоту поверхности.\nСиняя линия — русло Жабая по OpenStreetMap.\nТочка обозначает город.",
        color=INK,
        fontsize=11,
        linespacing=1.48,
    )
    cbax = fig.add_axes([0.615, 0.68, 0.326, 0.022])
    cb = fig.colorbar(
        matplotlib.cm.ScalarMappable(norm=norm, cmap=palette),
        cax=cbax,
        orientation="horizontal",
        ticks=[270, 285, 305, 325],
    )
    cb.outline.set_visible(False)
    cb.ax.tick_params(length=2, color=INK, labelcolor=INK)
    cb.ax.set_title("Высота поверхности, м EGM2008", loc="left", fontsize=10, color=INK, pad=7)
    fig.text(0.612, 0.578, "Разрез А—Б", color=INK, fontsize=18, weight="bold")
    fig.text(0.612, 0.544, "С запада на восток через район города", color=INK, fontsize=11)
    prof = fig.add_axes([0.644, 0.359, 0.30, 0.140])
    prof.fill_between(x, profile, 265, color="#cbd9c5", alpha=0.82)
    prof.plot(x, profile, color=INK, lw=1.65)
    prof.set(
        xlim=(0, x[-1]), ylim=(265, 330), xticks=[0, 2, 4, 6, 8, 10], yticks=[270, 290, 310, 330]
    )
    prof.set_facecolor(PAPER)
    prof.grid(axis="y", color="#c4cbbf", linewidth=0.7)
    prof.spines[["top", "right"]].set_visible(False)
    for side in ["bottom", "left"]:
        prof.spines[side].set_color("#829187")
    prof.tick_params(labelsize=9, colors=INK)
    prof.set_xlabel("Расстояние от точки А, км", fontsize=10, color=INK)
    prof.set_ylabel("м EGM2008", fontsize=9, color=INK)
    fig.text(
        0.612,
        0.231,
        "Шаг сетки — 120 м. Здания и растительность\nмогут влиять на высоту. Гребень узкого вала\nтребует отдельной съёмки.",
        fontsize=10,
        color=INK,
        linespacing=1.35,
    )
    fig.text(
        0.055,
        0.174,
        "Уровни Жабая на посту заданы в Балтийской системе. Для сравнения с этой поверхностью нужна высотная привязка.",
        fontsize=10.5,
        color=INK,
    )
    source = grid["source"]
    small = fig.text(
        0.055,
        0.129,
        "Copernicus DEM GLO-30 · WGS 84 / UTM 42N · © OpenStreetMap contributors (ODbL 1.0): openstreetmap.org/copyright",
        fontsize=8.4,
        color="#445953",
    )
    small.set_url("https://www.openstreetmap.org/copyright")
    fig.text(
        0.055,
        0.098,
        textwrap.fill(source["attribution"], 153),
        fontsize=7,
        color="#445953",
        va="top",
        linespacing=1.2,
    )
    fig.text(
        0.055,
        0.053,
        textwrap.fill(source["liability"], 159),
        fontsize=7,
        color="#445953",
        va="top",
        linespacing=1.2,
    )
    fig.savefig(output, dpi=145, facecolor=PAPER)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    render(parser.parse_args().output)
