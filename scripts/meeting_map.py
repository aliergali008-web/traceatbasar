"""Draw the Atbasar meeting map as a PNG and vector-text PDF (Matplotlib 3.10)."""

import json
from pathlib import Path

import matplotlib as mpl
import matplotlib.patheffects as pe
import numpy as np
from matplotlib import colors
from matplotlib.backends.backend_agg import FigureCanvasAgg
from matplotlib.collections import LineCollection
from matplotlib.figure import Figure

DOCS = Path(__file__).resolve().parents[1] / "docs"
INK, MUTED, PAPER = "#18382f", "#475d53", "#fbfaf5"
SECTION, WATER, RAIL = "#923f25", "#125d87", "#4c414a"
HALO = [pe.withStroke(linewidth=3.0, foreground=PAPER)]


def layer(filename):
    text = (DOCS / filename).read_text(encoding="utf-8")
    return json.loads(text[text.index("{") : text.rindex("}") + 1])


def decimal(value, places=1):
    return f"{value:.{places}f}".replace(".", ",")


def render():
    grid, hydro, city = (layer(n) for n in ("terrain-data.js", "overlay-data.js", "city-data.js"))
    if not grid["crs"] == hydro["crs"] == city["crs"] == "EPSG:32642":
        raise ValueError("All map layers must use WGS 84 / UTM zone 42N")
    h = np.reshape(grid["heights"], (grid["ny"], grid["nx"]))
    town = next(f["coordinates"] for f in hydro["features"] if f["type"] == "point")
    step = grid["step_m"] / 1000
    row = round((grid["north"] - town[1]) / grid["step_m"])
    origin = [grid["west"], grid["north"] - row * grid["step_m"]]

    def xy(coords):
        return (np.asarray(coords) - origin) / 1000

    profile = h[row]
    distance = np.arange(len(profile)) * step
    last = distance[-1]
    columns = [25, int(np.argmin(profile)), 85]
    palette = colors.LinearSegmentedColormap.from_list(
        "atbasar", ["#c1d6b4", "#d5debe", "#e7e4c7", "#ede0ba", "#dfc9a3", "#cba986"]
    )
    norm = colors.Normalize(270, 325)
    mpl.rcParams.update({"font.family": "DejaVu Sans", "pdf.fonttype": 42})
    fig = Figure(figsize=(16, 9.6), facecolor=PAPER)
    FigureCanvasAgg(fig)

    def label(x, y, s, size=13, color=INK, **opts):
        return fig.text(x, y, s, fontsize=size, color=color, **opts)

    label(0.033, 0.936, "Атбасар и долина Жабая", 36, weight="bold")
    label(0.035, 0.887, "Улицы и железная дорога на карте высот поверхности", 19, MUTED)
    ax = fig.add_axes([0.035, 0.173, 0.61, 0.665])
    north = row * step
    south = north - (grid["ny"] - 1) * step
    ax.imshow(
        h,
        extent=(-step / 2, last + step / 2, south - step / 2, north + step / 2),
        cmap=palette,
        norm=norm,
        origin="upper",
        interpolation="nearest",
        aspect="equal",
    )
    ax.set(xlim=(0, last), ylim=(-3.40, 3.93), xticks=[], yticks=[])
    for spine in ax.spines.values():
        spine.set_color("#a5ad9a")
    for kind, color, width in (
        ("street", "#929287", 0.50),
        ("major", "#797e73", 1.1),
        ("rail", RAIL, 1.7),
    ):
        paths = [xy(f["xy"]) for f in city["lines"] if f["kind"] == kind]
        ax.add_collection(LineCollection(paths, colors=color, linewidths=width))
        if kind == "rail":
            ax.add_collection(
                LineCollection(paths, colors="#f8f3e6", linewidths=0.65, linestyles=(0, (3, 4)))
            )
    rivers = [xy(f["coordinates"]) for f in hydro["features"] if f["type"] == "line"]
    ax.add_collection(LineCollection(rivers, colors="#e5f0f1", linewidths=3.8))
    ax.add_collection(LineCollection(rivers, colors=WATER, linewidths=2.1))
    ax.axhline(0, color=PAPER, lw=2.8)
    ax.axhline(0, color=SECTION, lw=1.5, ls=(0, (5, 4)))
    for x, name in [(0.17, "А"), (last - 0.16, "Б")]:
        ax.text(x, 0.2, name, color=SECTION, ha="center", weight="bold", size=17, path_effects=HALO)
    river = max(rivers, key=len)
    tx, ty = river[np.abs(river[:, 1] - 2.8).argmin()]
    ax.text(tx + 0.1, ty, "Жабай", color=WATER, fontsize=15, weight="bold", path_effects=HALO)
    for loc in city["labels"][:2]:
        x, y = xy(loc["xy"])
        if 0 < x < last and -3.4 < y < 3.93:
            ax.annotate(
                loc["name"],
                (x, y),
                xytext=(5, 5),
                textcoords="offset points",
                color=INK,
                size=12,
                path_effects=HALO,
            )
    ax.annotate(
        "С",
        (0.058, 0.93),
        xycoords="axes fraction",
        size=14,
        ha="center",
        weight="bold",
        color=INK,
        path_effects=HALO,
    )
    ax.annotate(
        "",
        xy=(0.058, 0.915),
        xytext=(0.058, 0.832),
        xycoords="axes fraction",
        arrowprops={"arrowstyle": "-|>", "lw": 2, "color": INK},
    )
    ax.plot([0.38, 1.38], [-3.09, -3.09], color=INK, lw=3)
    ax.text(0.88, -2.96, "1 км", size=12, ha="center", color=INK, path_effects=HALO)

    def marker(axis, x, y, number):
        axis.scatter(
            x, y, s=280, facecolor=SECTION, edgecolor=PAPER, linewidth=1.5, zorder=8, clip_on=False
        )
        axis.text(
            x,
            y,
            str(number),
            ha="center",
            va="center",
            weight="bold",
            color="white",
            size=12,
            zorder=9,
        )

    label(0.677, 0.809, "Разрез А—Б", 24, weight="bold")
    label(0.678, 0.764, "С запада на восток  ·  11,16 км", 14, MUTED)
    label(0.678, 0.709, "Высота поверхности, м EGM2008", 13)
    chart = fig.add_axes([0.713, 0.51, 0.245, 0.165], facecolor=PAPER)
    chart.fill_between(distance, profile, 267, color="#e0e7cd")
    chart.plot(distance, profile, color=INK, lw=2.4)
    chart.set(
        xlim=(0, last), ylim=(266, 330), xticks=[0, 3, 6, 9, 11.16], yticks=[270, 290, 310, 330]
    )
    chart.set_xticklabels(["А · 0", "3", "6", "9", "11,16 · Б"])
    chart.tick_params(colors=MUTED, labelsize=11, length=0, pad=5)
    chart.grid(axis="y", color="#bac4b2", lw=0.7)
    for edge in chart.spines.values():
        edge.set_visible(False)
    label(0.713, 0.451, "Расстояние от А, км", 12, MUTED)
    for n, col in enumerate(columns, 1):
        marker(ax, distance[col], 0, n)
        marker(chart, distance[col], profile[col], n)
        y = 0.389 - (n - 1) * 0.052
        label(
            0.68,
            y,
            str(n),
            12,
            "white",
            ha="center",
            va="center",
            weight="bold",
            bbox={"boxstyle": "circle,pad=.29", "facecolor": SECTION, "edgecolor": "none"},
        )
        label(0.703, y, decimal(distance[col], 2) + " км", 15, va="center")
        label(0.817, y, decimal(profile[col]) + " м", 17, weight="bold", va="center")
    label(
        0.677,
        0.208,
        "Глубина и граница затопления\nтребуют отдельного расчёта.",
        14,
        MUTED,
        linespacing=1.35,
    )
    legend = fig.add_axes([0.035, 0.114, 0.61, 0.043])
    legend.set_axis_off()
    for x, name, color, width in [
        (0, "Улицы", "#85887e", 1.15),
        (0.177, "Главные улицы", "#797e73", 2),
        (0.465, "Железная дорога", RAIL, 2.8),
        (0.805, "Русло", WATER, 2.7),
    ]:
        legend.plot([x, x + 0.037], [0.5, 0.5], c=color, lw=width, transform=legend.transAxes)
        if color == RAIL:
            legend.plot(
                [x, x + 0.037],
                [0.5, 0.5],
                c=PAPER,
                lw=0.8,
                ls=(0, (3, 4)),
                transform=legend.transAxes,
            )
        legend.text(
            x + 0.046, 0.5, name, transform=legend.transAxes, va="center", size=13, color=INK
        )
    label(0.036, 0.083, "Сетка 120 м", 12, weight="bold")
    sw = fig.add_axes([0.13, 0.086, 0.17, 0.012])
    sw.imshow(np.linspace(270, 325, 255).reshape(1, -1), aspect="auto", cmap=palette, norm=norm)
    sw.set_axis_off()
    label(0.13, 0.064, "270 м", 10, MUTED)
    label(0.299, 0.064, "325 м", 10, MUTED, ha="right")
    label(0.335, 0.083, "Высоты EGM2008  ·  Copernicus DEM GLO-30", 12)
    label(
        0.677,
        0.115,
        "© OpenStreetMap contributors · ODbL 1.0",
        11,
        MUTED,
        url="https://www.openstreetmap.org/copyright",
    )
    label(0.036, 0.034, grid["source"]["attribution"], 8, MUTED)
    label(0.036, 0.016, grid["source"]["liability"], 8, MUTED)
    fig.savefig(DOCS / "meeting-map.png", dpi=155)
    fig.savefig(
        DOCS / "meeting-map.pdf",
        metadata={"Title": "Атбасар и долина Жабая", "CreationDate": None, "ModDate": None},
    )


if __name__ == "__main__":
    render()
