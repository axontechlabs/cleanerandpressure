"""Mapas de presión plantar en PNG (estilo baropodometría estática).

Fondo negro, gradiente térmico azul → cian → verde → amarillo → naranja → rojo y una única
escala absoluta en kPa compartida por los dos pies y por los mapas individuales, para que
las diferencias sean comparables. Vista superior: pie izquierdo a la izquierda, dedos arriba.

Los mapas se dibujan en el marco de la postura (columnas ``x_mm``/``y_mm`` del CSV) con escala
1:1 en X e Y, una barra de escala de 50 mm y, en los metadatos del PNG (``axontech:frame``), la
relación exacta píxel ↔ milímetro para superponerlos con los STL sin reescalar a mano.
"""
from __future__ import annotations

import io
import json

import numpy as np

THERMAL = ["#0000ff", "#00ffff", "#00ff00", "#ffff00", "#ff8000", "#ff0000"]
# Sistema de diseño AxonTech: negro, texto blanco, secundario gris, un único verde de marca.
BRAND = "#00B86F"
INK = "#FFFFFF"
MUTED = "#A6A6A6"
LINE = "#5A5A5A"
FONT = ["Helvetica Now Text", "Helvetica Neue", "Helvetica", "Arial", "DejaVu Sans"]
SCALE_BAR_MM = 50.0


def thermal_cmap():
    from matplotlib.colors import LinearSegmentedColormap
    return LinearSegmentedColormap.from_list("termico", THERMAL, N=256)


def brand_font() -> str:
    """Primera fuente de la pila tipográfica de AxonTech instalada en el equipo."""
    from matplotlib import font_manager
    have = {f.name for f in font_manager.fontManager.ttflist}
    return next((f for f in FONT if f in have), "DejaVu Sans")


def nice_max(v: float) -> float:
    if v <= 0:
        return 1.0
    e = 10 ** np.floor(np.log10(v))
    for m in (1, 1.2, 1.5, 2, 2.5, 3, 4, 5, 6, 8, 10):
        if m * e >= v:
            return float(m * e)
    return float(10 * e)


TXT = {
    "es": {"side": {"izquierdo": "Izquierdo", "derecho": "Derecho"}, "max": "máx.",
           "title_bi": "Presión plantar · bipedestación estática bilateral", "title_one": "Presión plantar · pie {s}",
           "sub_bi": "{m:.1f} kg · {w:.0f} N · reparto I/D {l:.1f} / {r:.1f} %",
           "sub_one": "{f:.0f} N ({p:.1f} % del peso) · escala común con el mapa bilateral",
           "cbar": "Presión (kPa)", "leg_foot": "+  centro de presiones del pie", "leg_glob": "○  centro de presiones global",
           "sim": "Simulación (no es una medición)",
           "axes": "Vista superior · X derecha, Y hacia los dedos · mm (marco de postura del CSV)"},
    "en": {"side": {"izquierdo": "Left", "derecho": "Right"}, "max": "peak",
           "title_bi": "Plantar pressure · bilateral static standing", "title_one": "Plantar pressure · {s} foot",
           "sub_bi": "{m:.1f} kg · {w:.0f} N · L/R split {l:.1f} / {r:.1f} %",
           "sub_one": "{f:.0f} N ({p:.1f} % of body weight) · same scale as the bilateral map",
           "cbar": "Pressure (kPa)", "leg_foot": "+  foot centre of pressure", "leg_glob": "○  overall centre of pressure",
           "sim": "Simulation (not a measurement)",
           "axes": "Top view · X right, Y toward the toes · mm (CSV stance frame x_mm, y_mm)"},
}


def render_map(result: dict, which: str = "bilateral", dpi: int = 150, lang: str = "es") -> bytes:
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    T = TXT.get(lang, TXT["es"])
    arr = result["_arrays"]
    grid = arr["grid"]
    xs, ys = grid.node_xy()
    thr = result["params"]["contact_threshold"]
    vmax = nice_max(result["global"]["peak_kPa"])
    sides = ("izquierdo", "derecho") if which == "bilateral" else (which,)
    masks = {s: arr["fields"][s].mask for s in sides}
    union = np.zeros(grid.shape, dtype=bool)
    for m in masks.values():
        union |= m
    ii, jj = np.nonzero(union)
    pad = 12.0
    x0, x1 = xs[ii.min()] - pad, xs[ii.max()] + pad
    y0, y1 = ys[jj.min()] - pad, ys[jj.max()] + pad
    p = np.zeros(grid.shape)
    for s in sides:
        p = p + arr["pressure"][s]
    shown = np.ma.masked_where(p <= thr, p)

    w_mm, h_mm = x1 - x0, y1 - y0
    fig_h = 7.5
    fig_w = max(4.6, fig_h * w_mm / h_mm * 0.82 + 1.9)
    plt.rcParams["font.family"] = brand_font()
    fig = plt.figure(figsize=(fig_w, fig_h), facecolor="black", dpi=dpi)
    ax = fig.add_axes([0.03, 0.10, 0.80, 0.80])
    ax.set_facecolor("black")
    cmap = thermal_cmap().with_extremes(bad="black")
    im = ax.imshow(shown.T, origin="lower", extent=(xs[0] - grid.res / 2, xs[-1] + grid.res / 2,
                                                    ys[0] - grid.res / 2, ys[-1] + grid.res / 2),
                   cmap=cmap, vmin=0.0, vmax=vmax, interpolation="bilinear")
    for s in sides:
        ax.contour(xs, ys, masks[s].T.astype(float), levels=[0.5], colors=LINE, linewidths=0.8)
    feet = result["feet"]
    for s in sides:
        f = feet[s]
        cx, cy = f["cop_world_mm"]
        ax.plot(cx, cy, marker="+", color=INK, markersize=14, mew=2)
        m = masks[s]
        mi, mj = np.nonzero(m)
        tx = xs[mi].mean()
        ax.text(tx, ys[mj].min() - 7, f"{T['side'][s]}\n{f['pct_body']:.1f} % · {f['force_N']:.0f} N\n"
                f"{T['max']} {f['peak_kPa']:.0f} kPa · {f['contact_area_cm2']:.0f} cm²",
                color=INK, ha="center", va="top", fontsize=9)
    if which == "bilateral":
        gx, gy = result["global"]["cop_world_mm"]
        ax.plot(gx, gy, marker="o", mfc="none", mec=INK, markersize=11, mew=1.8)
        ax.plot(gx, gy, marker=".", color=INK, markersize=4)
    # barra de escala (50 mm) abajo a la derecha de la zona del dibujo
    bx1 = x1 - 4.0
    bx0 = bx1 - SCALE_BAR_MM
    by = y0 - 40.0
    ax.plot([bx0, bx1], [by, by], color=INK, lw=2.2, solid_capstyle="butt")
    for bx in (bx0, bx1):
        ax.plot([bx, bx], [by - 2.0, by + 2.0], color=INK, lw=1.2)
    ax.text(0.5 * (bx0 + bx1), by + 3.0, f"{SCALE_BAR_MM:.0f} mm", color=INK, ha="center", va="bottom", fontsize=8)
    ax.set_xlim(x0, x1)
    ax.set_ylim(y0 - 46, y1)
    ax.set_aspect("equal")
    ax.axis("off")
    g = result["global"]
    title = (T["title_bi"] if which == "bilateral" else T["title_one"].format(s=T["side"][which].lower()))
    sub = (T["sub_bi"].format(m=g["mass_kg"], w=g["weight_N"], l=g["split_left_pct"], r=g["split_right_pct"])
           if which == "bilateral" else
           T["sub_one"].format(f=feet[which]["force_N"], p=feet[which]["pct_body"]))
    fig.text(0.03, 0.965, title, color=INK, fontsize=12, weight="bold", va="top")
    fig.text(0.03, 0.93, sub, color=MUTED, fontsize=9, va="top")
    fig.text(0.03, 0.905, T["axes"], color=MUTED, fontsize=7.5, va="top")
    cax = fig.add_axes([0.86, 0.14, 0.035, 0.72])
    cb = fig.colorbar(im, cax=cax)
    cb.set_label(T["cbar"], color=INK)
    cb.ax.yaxis.set_tick_params(color=INK)
    for t in cb.ax.get_yticklabels():
        t.set_color(INK)
    cb.outline.set_edgecolor(LINE)
    legend = T["leg_foot"] + ("\n" + T["leg_glob"] if which == "bilateral" else "")
    fig.text(0.03, 0.03, legend, color=MUTED, fontsize=8, va="bottom")
    fig.text(0.97, 0.03, T["sim"], color=MUTED, fontsize=7, ha="right", va="bottom")
    fig.text(0.97, 0.055, "AxonTech", color=BRAND, fontsize=8, weight="bold", ha="right", va="bottom")
    # relación píxel ↔ mm del PNG (origen del píxel arriba a la izquierda)
    fig.canvas.draw()
    W_px, H_px = fig.canvas.get_width_height()
    (dx0, dy0), (dx1, dy1) = ax.transData.transform([(0.0, 0.0), (100.0, 100.0)])
    sx, sy = (dx1 - dx0) / 100.0, (dy1 - dy0) / 100.0          # píxeles por mm (iguales: aspecto 1:1)
    meta = {"frame": "stance (CSV x_mm, y_mm)", "units": "mm", "width_px": int(W_px), "height_px": int(H_px),
            "mm_per_px": 1.0 / sx, "mm_per_px_y": 1.0 / sy,
            "x0_mm": -dx0 / sx, "y0_mm": (H_px - dy0) / sy,
            "formula": "x_mm = x0_mm + px * mm_per_px ; y_mm = y0_mm - py * mm_per_px (origin top-left)"}
    buf = io.BytesIO()
    fig.savefig(buf, format="png", dpi=dpi, facecolor="black", metadata={"axontech:frame": json.dumps(meta)})
    plt.close(fig)
    return buf.getvalue()
