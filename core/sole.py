"""Suela paramétrica con relleno lattice zonificado (impresión MSLA en resina flexible).

La geometría exterior es siempre la de la suela de referencia (``sole_template``), escalada a
la talla de la persona. Lo que cambia es el **relleno**:

* **Zonificación anatómica**, con las regiones del pie que da la simulación bilateral (talón,
  mediopié, cabezas metatarsianas, dedos) llevadas a la suela, y la línea de las articulaciones
  metatarsofalángicas (MTF) ajustada a las cabezas del pie escaneado. Cada zona usa la celda
  adecuada a su función (``sole_lattice``) y las transiciones son continuas.
* **Rigidez por zonas a partir del mapa de presión** (ver ``design_maps``):

  1. presión de diseño  P = f_carga · P_estática   (o el soporte mínimo del arco, si es mayor)
  2. deformación objetivo  ε = ε_ref · (P/P_ref)^β,  limitada a [ε_mín, ε_máx]
  3. módulo necesario  E* = P/ε  =  P^(1−β) · P_ref^β / ε_ref
  4. densidad relativa  ρ̄ = (E*/(C·Es))^(1/n)  (Gibson–Ashby, C y n por FEA de cada celda)
  5. límites de fabricación: barra ≥ espesor mínimo y poro ≥ poro mínimo (drenaje de resina)

  Con β > 0 la deformación crece con la presión: bajo los picos (calcáneo, cabezas
  metatarsianas) la suela cede más y reparte la carga hacia el tejido vecino (principio de
  contacto total), sin dejar de ser más rígida en valor absoluto donde más se carga.

* **Capas que recubren el relleno**, cada una con su espesor y que se pueden ver u ocultar:
  piso de tracción (inferior), pared lateral cerrada, anillo de pegado (la «dona» que sube por
  los laterales y avanza hacia el centro de la cara superior, siempre cerrada: es la superficie
  donde se pega el corte del zapato) y cubierta superior en la zona de apoyo del pie, con
  ventanas de drenaje (o abierta, o cerrada). El lattice solo se ve por la cara superior.
* **Fabricación MSLA**: sin vacíos cerrados (se rellenan y se informa), sin fragmentos sueltos,
  barras y poros dentro de los límites, malla estanca y sin aristas no-variedad.
"""
from __future__ import annotations

import time
from dataclasses import asdict, dataclass, field

import numpy as np
from scipy import ndimage

from . import sole_lattice as SL
from .mesh import Mesh
from .sole_template import (SoleVolume, build_volume, last_length_mm, size_from_foot_length, sized_template)

ZONE_CELL = {"talon_medial": "diamond", "talon_lateral": "diamond", "mediopie": "bccz",
             "met1": "gyroid", "met23": "gyroid", "met45": "gyroid", "hallux": "bcc", "dedos": "bcc"}
REGION_KEYS = ("talon_medial", "talon_lateral", "mediopie", "met1", "met23", "met45", "hallux", "dedos")
EN_REGION = {"heel_medial": "talon_medial", "heel_lateral": "talon_lateral", "midfoot": "mediopie",
             "lesser_toes": "dedos"}
LAYERS = ("traccion", "pared", "anillo", "cubierta", "lattice")
LAYER_NAMES = {"traccion": "Piso de tracción", "pared": "Pared lateral", "anillo": "Anillo de pegado",
               "cubierta": "Cubierta superior", "lattice": "Relleno lattice"}
LAYER_EN = {"traccion": "outsole", "pared": "sidewall", "anillo": "glue_ring", "cubierta": "top_skin",
            "lattice": "lattice_infill"}
RESOLUTION = {"borrador": 0.6, "normal": 0.4, "fino": 0.3}
RIM_MM = 4.0           # espesor de la pared de la suela al medir el espacio útil para el pie


class SoleError(ValueError):
    pass


@dataclass
class SoleParams:
    # talla y ajuste
    size_eu: float = 39.0             # talla que suele usar la persona (EU)
    width_grade_mm: float = 1.6       # gradación de anchura por talla (mm)
    extra_width_mm: float = 0.0       # anchura añadida (pies anchos)
    toe_allowance_mm: float = 15.0    # holgura horma − pie para recomendar la talla
    heel_gap_mm: float = 4.0          # distancia del talón del pie al borde trasero del apoyo
    resolution: str = "normal"        # borrador | normal | fino (tamaño de vóxel)
    voxel_mm: float = 0.0             # > 0: tamaño de vóxel explícito
    # capas
    outsole_mm: float = 3.5           # piso de tracción (sobre las ranuras)
    sidewall_mm: float = 1.6          # pared lateral
    glue_ring_mm: float = 19.0        # anchura del anillo de pegado desde el canto
    glue_depth_mm: float = 3.0        # espesor macizo bajo la superficie de pegado
    top_mode: str = "perforada"       # perforada | abierta | cerrada
    top_skin_mm: float = 1.2          # cubierta superior en la zona de apoyo
    drain_diameter_mm: float = 5.0    # ventanas de drenaje de la cubierta
    drain_pitch_cells: float = 1.0    # separación de ventanas, en celdas
    thin_wall_mm: float = 2.5         # zonas más finas que esto se hacen macizas (bordes, puntera)
    # lattice
    cell_xy_mm: float = 9.0
    cell_z_mm: float = 7.5
    blend_mm: float = 6.0             # anchura de transición entre zonas
    min_feature_mm: float = 0.8       # barra mínima imprimible en MSLA
    min_pore_mm: float = 2.0          # poro mínimo para drenar la resina
    rho_min: float = 0.12
    rho_max: float = 0.50
    # mecánica
    shore_a: float = 65.0             # Resione F39: 60–75 A
    load_factor: float = 1.5          # marcha / bipedestación estática
    p_ref_kpa: float = 150.0
    strain_ref: float = 0.15
    beta: float = 0.5
    strain_min: float = 0.05
    strain_max: float = 0.35
    arch_support: float = 0.6        # soporte del arco: fracción de la presión media de contacto
    mtp_flex: float = 0.7            # rigidez relativa en la línea de flexión MTF
    mtp_band_mm: float = 8.0

    @classmethod
    def from_dict(cls, d: dict | None) -> "SoleParams":
        d = d or {}
        out = {}
        for k, v in d.items():
            if k in cls.__dataclass_fields__ and v is not None and v != "":
                t = type(getattr(cls, k))
                out[k] = t(v)
        return cls(**out)

    @property
    def voxel(self) -> float:
        return self.voxel_mm if self.voxel_mm > 0 else RESOLUTION.get(self.resolution, 0.4)


# ============================================================================ datos del pie
@dataclass
class FootInput:
    """Pie en su marco local (X: derecha de la persona, Y: del talón a los dedos, origen en el
    centro del talón sobre el suelo), con la presión estática de cada celda."""

    side: str
    xy: np.ndarray                    # (n,2) mm
    pressure: np.ndarray              # (n,) kPa
    region: np.ndarray                # (n,) índice en REGION_KEYS (−1 sin región)
    height: np.ndarray                # (n,) altura de la planta sin carga (mm)
    cell_mm: float = 1.0
    source: str = "simulación bilateral"
    loaded: dict = field(default_factory=dict)
    generic: bool = False

    @property
    def medial_sign(self) -> float:
        return -1.0 if self.side in ("derecho", "right") else 1.0

    @property
    def length(self) -> float:
        return float(np.ptp(self.xy[:, 1]))


def foot_from_session(session, side: str) -> FootInput:
    """Pie de la sesión bilateral ya simulada."""
    res = getattr(session, "result", None)
    if res is None:
        raise SoleError("Simule primero la bipedestación bilateral (o genere la suela con el pie genérico).")
    arr = res["_arrays"]
    ff = arr["fields"][side]
    ii, jj = np.nonzero(ff.mask)
    xy = ff.local[ii, jj]
    loaded = (res["feet"][side].get("loaded_foot") or {}).get("loaded", {})
    return FootInput(side, xy.astype(float), arr["pressure"][side][ii, jj].astype(float),
                     ff.region[ii, jj].astype(int), np.where(np.isfinite(ff.h[ii, jj]), ff.h[ii, jj], 0.0),
                     float(arr["grid"].res), loaded=dict(loaded))


def foot_from_csv(data: bytes, side: str) -> FootInput:
    """Pie a partir del CSV de presiones exportado (en inglés o en castellano)."""
    import csv
    import io
    rows = list(csv.DictReader(io.StringIO(data.decode("utf-8"))))
    if not rows:
        raise SoleError("El CSV de presiones está vacío.")
    sk = "side" if "side" in rows[0] else "pie"
    want = {"derecho": ("right", "derecho"), "izquierdo": ("left", "izquierdo")}[side]
    rows = [r for r in rows if r[sk] in want]
    if not rows:
        raise SoleError(f"El CSV no tiene celdas del pie {side}.")
    pk = "pressure_kPa" if "pressure_kPa" in rows[0] else "presion_kPa"
    hk = "unloaded_height_mm" if "unloaded_height_mm" in rows[0] else "altura_sin_carga_mm"
    xy = np.array([[float(r["x_local_mm"]), float(r["y_local_mm"])] for r in rows])
    reg = np.array([REGION_KEYS.index(EN_REGION.get(r["region"], r["region"]))
                    if EN_REGION.get(r["region"], r["region"]) in REGION_KEYS else -1 for r in rows])
    return FootInput(side, xy, np.array([float(r[pk]) for r in rows]), reg,
                     np.array([float(r.get(hk) or 0) for r in rows]), 1.0, source="CSV de presiones")


def generic_foot(side: str, size_eu: float, allowance_mm: float = 15.0) -> FootInput:
    """Pie genérico (sin escaneo): regiones por porcentajes de longitud y presión estática típica
    de bipedestación (talón ≈ 120 kPa, cabezas metatarsianas ≈ 80 kPa, banda lateral del mediopié,
    dedos con algo de carga). Sirve para generar la suela antes de tener la simulación."""
    L = max(last_length_mm(size_eu) - allowance_mm, 150.0)
    W = 0.36 * L
    ys = np.arange(-0.07 * L, 0.93 * L, 1.0)
    pts, pr, rg, hh = [], [], [], []
    ms = -1.0 if side == "derecho" else 1.0
    for y in ys:
        s = (y + 0.07 * L) / L
        half = 0.5 * W * np.interp(s, [0, 0.05, 0.2, 0.45, 0.7, 0.85, 1.0], [0.35, 0.6, 0.66, 0.62, 1.0, 0.92, 0.5])
        for xm in np.arange(-half, half + 0.1, 1.0):     # xm: hacia medial positivo
            t = (half - xm) / (2 * half)                 # 0 medial, 1 lateral
            # presión continua: talón, banda lateral del mediopié, cabezas metatarsianas y dedos
            p = (120 * np.exp(-((s - 0.11) / 0.09) ** 2)
                 + 40 * np.exp(-((s - 0.45) / 0.15) ** 2) * np.clip((t - 0.40) / 0.60, 0, 1) ** 1.5
                 + 85 * np.exp(-((s - 0.72) / 0.07) ** 2) * (1.0 - 0.3 * t)
                 + (40 if t < 0.36 else 25) * np.exp(-((s - 0.91) / 0.05) ** 2))
            h = 14 * np.clip((0.55 - t) / 0.45, 0, 1) * np.exp(-((s - 0.42) / 0.12) ** 2)
            if s < 0.30:
                r = "talon_medial" if t < 0.5 else "talon_lateral"
            elif s < 0.60:
                r = "mediopie"
            elif s < 0.80:
                r = "met1" if t < 0.33 else ("met23" if t < 0.67 else "met45")
            else:
                r = "hallux" if t < 0.36 else "dedos"
                h = max(h, 2.0)
            pts.append([ms * xm, y])
            pr.append(p)
            rg.append(REGION_KEYS.index(r))
            hh.append(h)
    return FootInput(side, np.array(pts), np.array(pr), np.array(rg), np.array(hh), 1.0,
                     source="pie genérico (sin simulación)", generic=True)


# ============================================================================ diseño (mapas 2D)
def _smooth_in(f: np.ndarray, mask: np.ndarray, sigma: float) -> np.ndarray:
    w = ndimage.gaussian_filter(mask.astype(float), sigma)
    return ndimage.gaussian_filter(np.where(mask, f, 0.0), sigma) / np.maximum(w, 1e-9)


def register_foot(vol: SoleVolume, foot: FootInput, prm: SoleParams) -> dict:
    """Coloca el pie sobre la cara de apoyo de la suela (mismo marco: X derecha, Y adelante).

    Y: el borde del talón del pie queda a ``heel_gap_mm`` del borde trasero del interior útil
    (la suela sin los ``RIM_MM`` de pared).
    X: la línea media del pie coincide con la de la zona de apoyo entre el 10 % y el 60 % de la
    longitud (talón y mediopié, donde la suela es simétrica respecto al pie).
    """
    P = vol.P
    inter = vol.fp & (vol.edge > RIM_MM)          # interior útil: dentro de las paredes de la suela
    ii, jj = np.nonzero(inter)
    yb = vol.Y[jj].min()
    fy0 = foot.xy[:, 1].min()
    ty = yb + prm.heel_gap_mm - fy0
    L = foot.length
    bins = np.linspace(fy0 + 0.10 * L, fy0 + 0.60 * L, 12)
    off = []
    for a, b in zip(bins[:-1], bins[1:]):
        f = (foot.xy[:, 1] >= a) & (foot.xy[:, 1] < b)
        s = (vol.Y[jj] - ty >= a) & (vol.Y[jj] - ty < b)
        if f.sum() > 5 and s.sum() > 5:
            off.append(0.5 * (vol.X[ii[s]].min() + vol.X[ii[s]].max()) - 0.5 * (foot.xy[f, 0].min() + foot.xy[f, 0].max()))
    tx = float(np.median(off)) if off else 0.0
    # comprobación de ajuste: longitud y anchura del pie (en carga si se conoce) frente al apoyo
    sole_len = float(np.ptp(vol.Y[jj])) + 2 * P
    loadedL = float(foot.loaded.get("length_mm") or L)
    loadedW = float(foot.loaded.get("ball_width_mm") or 0.0)
    fy = foot.xy[:, 1] - fy0
    ball = (fy > 0.6 * L) & (fy < 0.8 * L)
    footW = loadedW or (float(np.ptp(foot.xy[ball, 0])) if ball.any() else 0.0)
    sb = (vol.Y[jj] - yb > 0.6 * sole_len) & (vol.Y[jj] - yb < 0.8 * sole_len)
    bedW = float(np.ptp(vol.X[ii[sb]])) if sb.any() else 0.0
    return {"tx": tx, "ty": float(ty), "foot_length_mm": L, "foot_length_loaded_mm": loadedL,
            "foot_ball_width_mm": footW, "footbed_length_mm": sole_len, "footbed_ball_width_mm": bedW,
            "length_margin_mm": sole_len - loadedL - prm.heel_gap_mm, "width_margin_mm": bedW - footW}


def design_maps(vol: SoleVolume, foot: FootInput, prm: SoleParams, log=print) -> dict:
    """Pesos de cada celda y densidad relativa en cada columna de la suela."""
    P = vol.P
    nx, ny = vol.fp.shape
    reg = register_foot(vol, foot, prm)
    XX, YY = np.meshgrid(vol.X, vol.Y, indexing="ij")
    # celdas del pie -> rejilla de la suela
    fx = foot.xy[:, 0] + reg["tx"]
    fy = foot.xy[:, 1] + reg["ty"]
    gi = np.clip(np.round((fx - vol.X[0]) / P).astype(int), 0, nx - 1)
    gj = np.clip(np.round((fy - vol.Y[0]) / P).astype(int), 0, ny - 1)
    acc = np.zeros((nx, ny))
    cnt = np.zeros((nx, ny))
    hacc = np.zeros((nx, ny))
    np.add.at(acc, (gi, gj), foot.pressure)
    np.add.at(hacc, (gi, gj), foot.height)
    np.add.at(cnt, (gi, gj), 1.0)
    rad = max(1, int(np.ceil(0.75 * foot.cell_mm / P)))
    st = _disk_struct(rad)
    have = ndimage.binary_dilation(cnt > 0, structure=st)
    sig = max(foot.cell_mm, 1.0) / P
    num = ndimage.gaussian_filter(acc, sig)
    den = ndimage.gaussian_filter(cnt, sig)
    Pst = np.where(have, num / np.maximum(den, 1e-9), 0.0)
    Hft = np.where(have, ndimage.gaussian_filter(hacc, sig) / np.maximum(den, 1e-9), 0.0)
    # fuera de la huella del pie: valor más cercano (la suela es más ancha que el pie)
    _, (ei, ej) = ndimage.distance_transform_edt(~have, return_indices=True)
    footprint = have.copy()
    Pst_e = np.where(have, Pst, Pst[ei, ej])
    Pst_e = ndimage.gaussian_filter(Pst_e, 4.0 / P)
    # regiones
    W = {}
    for k in REGION_KEYS:
        m = np.zeros((nx, ny))
        sel = foot.region == REGION_KEYS.index(k)
        np.add.at(m, (gi[sel], gj[sel]), 1.0)
        m = ndimage.binary_dilation(m > 0, structure=st)
        W[k] = m
    lab = np.full((nx, ny), -1)
    for i, k in enumerate(REGION_KEYS):
        lab[W[k]] = i
    known = lab >= 0
    _, (ki, kj) = ndimage.distance_transform_edt(~known, return_indices=True)
    lab = lab[ki, kj]
    sb = prm.blend_mm / 2.355 / P            # FWHM = anchura de transición
    cells = {c: np.zeros((nx, ny)) for c in SL.CELL_TYPES}
    for i, k in enumerate(REGION_KEYS):
        cells[ZONE_CELL[k]] += (lab == i)
    for c in cells:
        cells[c] = ndimage.gaussian_filter(cells[c], sb)
    tot = sum(cells.values())
    for c in cells:
        cells[c] = cells[c] / np.maximum(tot, 1e-9)

    # línea MTF: frente de las cabezas metatarsianas del pie (borde distal de met1/met23/met45)
    metm = np.isin(lab, [REGION_KEYS.index(k) for k in ("met1", "met23", "met45")])
    toe = np.isin(lab, [REGION_KEYS.index(k) for k in ("hallux", "dedos")])
    front = metm & ndimage.binary_dilation(toe, structure=_disk_struct(2))
    d_mtp = ndimage.distance_transform_edt(~front) * P if front.any() else np.full((nx, ny), 1e3)
    mtp_w = np.exp(-(d_mtp / max(prm.mtp_band_mm, 1e-3)) ** 2)

    # soporte del arco: zona medial del mediopié que no toca el suelo (altura > 2 mm)
    cont = footprint & (Pst > 5.0)
    p_mean = float(Pst[cont].mean()) if cont.any() else 60.0
    mid = lab == REGION_KEYS.index("mediopie")
    arch_shape = np.clip((Hft - 0.5) / 6.0, 0, 1) * mid * footprint
    arch_shape = ndimage.gaussian_filter(arch_shape.astype(float), 3.0 / P)
    # todo el mediopié tiene al menos la mitad del soporte del arco (función de «cambrillón»: rigidez
    # a flexión y torsión entre el talón y el antepié aunque esa zona apenas toque el suelo)
    mid_s = ndimage.gaussian_filter(mid.astype(float), prm.blend_mm / 2.355 / P)
    P_sup = prm.arch_support * p_mean * np.maximum(arch_shape, 0.5 * mid_s)

    # ---- ley de diseño: presión -> deformación objetivo -> módulo -> densidad
    Es = SL.shore_a_to_modulus(prm.shore_a)
    Pd = prm.load_factor * np.maximum(Pst_e, P_sup)
    Pd = np.maximum(Pd, 0.15 * prm.load_factor * p_mean)                 # mínimo de soporte en toda la suela
    eps = np.clip(prm.strain_ref * (Pd / prm.p_ref_kpa) ** prm.beta, prm.strain_min, prm.strain_max)
    Ereq = (Pd / eps) / 1000.0                                            # MPa
    Ereq = Ereq * (1.0 - (1.0 - prm.mtp_flex) * mtp_w)
    ga = SL.load_calibration()
    rho = {}
    clamp = {}
    for c in SL.CELL_TYPES:
        r = SL.density_for_modulus(c, Ereq / Es, ga)
        rng = SL.printable_density_range(c, prm.cell_xy_mm, prm.cell_z_mm, prm.min_feature_mm, prm.min_pore_mm)
        lo, hi = prm.rho_min, prm.rho_max
        if rng:
            lo, hi = max(lo, rng[0]), min(hi, rng[1])
        rc = np.clip(r, lo, hi)
        rho[c] = ndimage.gaussian_filter(rc, 1.5 / P)
        w = cells[c] > 0.5
        clamp[c] = {"low_pct": float(100 * ((r < lo) & w & vol.fp).sum() / max((w & vol.fp).sum(), 1)),
                    "high_pct": float(100 * ((r > hi) & w & vol.fp).sum() / max((w & vol.fp).sum(), 1)),
                    "range": [lo, hi]}
    rho_eff = sum(cells[c] * rho[c] for c in SL.CELL_TYPES)
    E_eff = sum(cells[c] * SL.modulus_ratio(c, rho[c], ga) for c in SL.CELL_TYPES) * Es
    strain = (Pd / 1000.0) / np.maximum(E_eff, 1e-6)          # deformación conseguida con la densidad final
    log(f"  diseño: Es={Es:.2f} MPa, presión media de contacto {p_mean:.0f} kPa, "
        f"ρ̄ {float(rho_eff[vol.interior].min()):.2f}–{float(rho_eff[vol.interior].max()):.2f}")
    zones = {}
    for k in REGION_KEYS:
        m = (lab == REGION_KEYS.index(k)) & vol.interior
        if m.any():
            zones[k] = {"cell": ZONE_CELL[k], "area_cm2": float(m.sum() * P * P / 100),
                        "pressure_kPa_mean": float(Pst_e[m].mean()), "pressure_kPa_max": float(Pst_e[m].max()),
                        "rho_mean": float(rho_eff[m].mean()), "rho_min": float(rho_eff[m].min()),
                        "rho_max": float(rho_eff[m].max()), "E_MPa_mean": float(E_eff[m].mean()),
                        "strain_target_mean": float(eps[m].mean()), "strain_design_max": float(strain[m].max())}
    return {"cells": cells, "rho": rho, "rho_eff": rho_eff, "E_eff": E_eff, "strain": strain, "Pd": Pd, "pressure": Pst_e, "footprint": footprint,
            "label": lab, "mtp_w": mtp_w, "arch": arch_shape, "Es_MPa": Es, "p_mean": p_mean, "registration": reg,
            "zones": zones, "clamp": clamp, "gibson_ashby": {c: {"C": ga[c][0], "n": ga[c][1]} for c in ga}}


def _disk_struct(r: int) -> np.ndarray:
    g = np.mgrid[-r:r + 1, -r:r + 1]
    return (g[0] ** 2 + g[1] ** 2) <= r * r


# ============================================================================ ensamblado 3D
def _smin(a, b, k):
    h = np.clip(0.5 + 0.5 * (b - a) / k, 0, 1)
    return b * (1 - h) + a * h - k * h * (1 - h)


def _drain_holes_2d(vol: SoleVolume, prm: SoleParams, inner: np.ndarray) -> np.ndarray:
    """Distancia con signo (mm) a las ventanas de drenaje (< 0 dentro de una ventana).

    Ventanas circulares en los centros de celda (en planta), donde el lattice deja hueco, solo
    en la zona de apoyo y separadas del anillo de pegado al menos un radio + 1 mm."""
    a = prm.cell_xy_mm * max(prm.drain_pitch_cells, 0.5)
    XX, YY = np.meshgrid(vol.X, vol.Y, indexing="ij")
    cx = (np.floor(XX / a) + 0.5) * a
    cy = (np.floor(YY / a) + 0.5) * a
    r = 0.5 * prm.drain_diameter_mm
    d = np.hypot(XX - cx, YY - cy) - r
    ok = ndimage.distance_transform_edt(inner) * vol.P > (r + 1.0)
    okc = ok[np.clip(np.round((cx - vol.X[0]) / vol.P).astype(int), 0, len(vol.X) - 1),
             np.clip(np.round((cy - vol.Y[0]) / vol.P).astype(int), 0, len(vol.Y) - 1)]
    return np.where(okc, d, 10.0).astype(np.float32)


def assemble(vol: SoleVolume, dm: dict, prm: SoleParams, log=print, preview_step: int = 2) -> dict:
    """Campos implícitos (mm, < 0 = material) del conjunto imprimible y de cada capa.

    Se calcula por bloques en X para no multiplicar la memoria; las capas para la vista se
    guardan con paso ``preview_step``."""
    P = vol.P
    nx, ny, nz = vol.shape
    Z = vol.Z
    # zona de apoyo (abierta al lattice): a más de glue_ring_mm del canto, contorno suavizado
    sdi = ndimage.gaussian_filter(np.where(vol.fp, vol.edge - prm.glue_ring_mm, -20.0), 3.0 / P)
    inner = sdi > 0
    zbs = ndimage.gaussian_filter(vol.zfb, 2.0 / P)          # el lattice se alinea con la cara de apoyo
    holes = _drain_holes_2d(vol, prm, inner)
    a, cz = prm.cell_xy_mm, prm.cell_z_mm
    cell = np.array([a, a, cz])
    par = {c: SL.param_for_density(c, dm["rho"][c], a, cz) for c in SL.CELL_TYPES}
    # Altura de celda local: un número entero de capas de celdas entre el piso de tracción y la
    # cubierta, para que los nodos apoyen en las dos caras (N = redondeo(h/cz), cz_local = h/N).
    h_av = (zbs - prm.top_skin_mm) - (vol.zroof + prm.outsole_mm)
    h_av = ndimage.gaussian_filter(np.where(vol.fp, h_av, cz), 4.0 / P)
    n_lay = np.maximum(1.0, np.round(h_av / cz))
    cz_loc = ndimage.gaussian_filter(np.clip(h_av / n_lay, 0.6 * cz, 1.4 * cz), prm.blend_mm / 2.355 / P)
    st = max(1, int(preview_step))
    F = np.empty((nx, ny, nz), np.float32)
    skin_min = np.empty((nx, ny, nz), np.float32)
    pv = {k: np.empty(((nx + st - 1) // st, (ny + st - 1) // st, (nz + st - 1) // st), np.float32) for k in LAYERS}
    t0 = time.time()
    n_pts = 0
    blk = 8 * st
    for i0 in range(0, nx, blk):
        sl = slice(i0, min(nx, i0 + blk))
        se = vol.sd[sl]
        s_out = vol.d_bot[sl] - prm.outsole_mm                       # piso de tracción
        s_wall = vol.d_side[sl] - prm.sidewall_mm                    # pared lateral
        s_thin = vol.rmax[sl] - 0.5 * prm.thin_wall_mm               # zonas finas -> macizas
        ring = (sdi[sl] <= 0)[:, :, None]
        s_ring = np.minimum(np.where(ring, vol.d_top[sl] - prm.glue_depth_mm, 10.0), s_thin)
        if prm.top_mode == "abierta":
            s_top = np.full(se.shape, 10.0, np.float32)
        else:
            s_top = np.where(~ring, vol.d_top[sl] - prm.top_skin_mm, 10.0)
            if prm.top_mode == "perforada":
                s_top = np.maximum(s_top, -holes[sl][:, :, None])
        s_skin = np.minimum(np.minimum(s_out, s_wall), np.minimum(s_ring, s_top)).astype(np.float32)
        # lattice zonificado (media ponderada de los campos de cada celda)
        L = np.full(se.shape, 10.0, np.float32)
        ii, jj, kk = np.nonzero((se < 0.6) & (s_skin > -1.2))
        if len(ii):
            gi = ii + i0
            n_pts += len(ii)
            czl = cz_loc[gi, jj]
            u = np.stack([vol.X[gi] / a, vol.Y[jj] / a, (zbs[gi, jj] - prm.top_skin_mm - Z[kk]) / czl], 1)
            cellv = np.stack([np.full(len(gi), a), np.full(len(gi), a), czl], 1)
            acc = np.zeros(len(ii), np.float32)
            wsum = np.zeros(len(ii), np.float32)
            for c in SL.CELL_TYPES:
                w = dm["cells"][c][gi, jj]
                m = w > 1e-3
                if not m.any():
                    continue
                d = SL.cell_sdf(c, u[m], cellv[m], par[c][gi[m], jj[m]])
                acc[m] += (w[m] * d).astype(np.float32)
                wsum[m] += w[m]
            L[ii, jj, kk] = acc / np.maximum(wsum, 1e-6)
        Lc = np.maximum(L, se)
        kf = (0.6 * np.clip(-se / 2.0, 0, 1) + 0.05).astype(np.float32)
        Fs = _smin(Lc, np.maximum(se, s_skin), kf)
        F[sl] = np.maximum(Fs, se)
        skin_min[sl] = s_skin
        o = (-i0) % st
        ps = slice(o, None, st)
        pi = slice((i0 + o) // st, (i0 + o) // st + len(range(o, se.shape[0], st)))
        for k, f in (("traccion", np.maximum(se, s_out)), ("pared", np.maximum(se, s_wall)),
                     ("anillo", np.maximum(se, s_ring)), ("cubierta", np.maximum(se, s_top)),
                     ("lattice", np.maximum(Lc, -s_skin))):
            pv[k][pi] = f[ps, ::st, ::st]
    log(f"  lattice evaluado en {n_pts / 1e6:.1f} M puntos ({time.time() - t0:.0f} s)")
    return {"F": F, "layers": pv, "inner": inner, "holes": holes, "skin": skin_min, "step": st, "cell_z": cz_loc}


def clean_field(F: np.ndarray, skin: np.ndarray, se: np.ndarray, P: float, min_feature: float, log=print) -> dict:
    """Fabricabilidad: quita restos de barra más finos que el mínimo, fragmentos sueltos y
    rellena los vacíos cerrados (resina atrapada que no podría drenar)."""
    B = F < 0
    din = ndimage.distance_transform_edt(B) * P
    thin = B & (ndimage.maximum_filter(din, size=5) < 0.5 * min_feature) & (skin > 0)
    F[thin] = np.maximum(F[thin], 0.15)
    B = F < 0
    lab, n = ndimage.label(B)
    sz = np.bincount(lab.ravel())
    sz[0] = 0
    keep = int(np.argmax(sz))
    isl = B & (lab != keep)
    n_isl = int(n - 1)
    F[isl] = np.maximum(F[isl], 0.15)
    del lab
    void = (F >= 0)
    lab, n = ndimage.label(void)
    border = np.unique(np.concatenate([lab[0].ravel(), lab[-1].ravel(), lab[:, 0].ravel(), lab[:, -1].ravel(),
                                       lab[:, :, 0].ravel(), lab[:, :, -1].ravel()]))
    enclosed = void & ~np.isin(lab, border)
    n_enc = int(len(np.unique(lab[enclosed]))) if enclosed.any() else 0
    F[enclosed] = np.minimum(F[enclosed], -0.15)
    out = {"thin_voxels_removed": int(thin.sum()), "loose_fragments_removed": n_isl,
           "enclosed_voids_filled": n_enc, "enclosed_void_volume_mm3": float(enclosed.sum() * P ** 3)}
    log(f"  limpieza: {out['thin_voxels_removed']} vóxeles finos, {n_isl} fragmentos sueltos, "
        f"{n_enc} vacíos cerrados rellenados")
    return out


def field_to_mesh(F: np.ndarray, X, Y, Z, step: int = 1) -> Mesh:
    """Marching cubes por bloques con soldadura exacta de las costuras (malla estanca)."""
    from skimage.measure import marching_cubes
    P = float(X[1] - X[0])
    G0 = F[::step, ::step, ::step] if step > 1 else F
    h = P * step
    nx, ny, nz = G0.shape
    Vs, Fs, off = [], [], 0
    blk = 160
    for j0 in range(0, ny - 1, blk):
        j1 = min(ny, j0 + blk + 1)
        G = np.array(G0[:, j0:j1, :], dtype=np.float32)
        G[np.abs(G) < 1e-3] = 1e-3          # sin valores ~0: ningún vértice coincide con un nodo
        G = np.pad(G, ((1, 1), (0, 0), (1, 1)), constant_values=10)
        jo = 0
        if j0 == 0:
            G = np.pad(G, ((0, 0), (1, 0), (0, 0)), constant_values=10)
            jo = -1
        if j1 == ny:
            G = np.pad(G, ((0, 0), (0, 1), (0, 0)), constant_values=10)
        if (G < 0).any():
            v, f, _, _ = marching_cubes(G, 0.0, spacing=(h, h, h), allow_degenerate=False)
            v = v + np.array([X[0] - h, Y[0] + (j0 * step + jo * step) * P, Z[0] - h])
            Vs.append(v)
            Fs.append(f + off)
            off += len(v)
    if not Vs:
        return Mesh(np.zeros((0, 3)), np.zeros((0, 3), int))
    V = np.concatenate(Vs)
    Fc = np.concatenate(Fs)
    key = np.round(V * 1e4).astype(np.int64)
    _, idx, inv = np.unique(key, axis=0, return_index=True, return_inverse=True)
    V = V[idx]
    Fc = inv.reshape(-1)[Fc]
    Fc = Fc[(Fc[:, 0] != Fc[:, 1]) & (Fc[:, 1] != Fc[:, 2]) & (Fc[:, 0] != Fc[:, 2])]
    tri = V[Fc]
    if np.einsum("ij,ij->i", tri[:, 0], np.cross(tri[:, 1], tri[:, 2])).sum() < 0:
        Fc = Fc[:, ::-1]
    return Mesh(V, Fc)


def mesh_check(m: Mesh) -> dict:
    if m.n_faces == 0:
        return {"faces": 0, "watertight": False}
    e = np.concatenate([m.faces[:, [0, 1]], m.faces[:, [1, 2]], m.faces[:, [2, 0]]])
    nV = m.n_vertices
    und = np.minimum(e[:, 0], e[:, 1]).astype(np.int64) * nV + np.maximum(e[:, 0], e[:, 1])
    _, cnt = np.unique(und, return_counts=True)
    bad = int((cnt != 2).sum())
    return {"faces": int(m.n_faces), "vertices": int(nV), "edges_not_2_faces": bad, "watertight": bad == 0,
            "volume_cm3": float(m.volume / 1000.0) if hasattr(m, "volume") else None}


# ============================================================================ orquestación
@dataclass
class SoleResult:
    side: str
    params: dict
    report: dict
    printable: Mesh
    layers: dict          # nombre -> Mesh (vista)
    maps: dict            # mapas 2D para la vista de diseño
    preview: Mesh | None = None   # conjunto imprimible a menor resolución (vista)


def generate(foot: FootInput | None, side: str, prm: SoleParams, log=print, preview_step: int = 2) -> SoleResult:
    t0 = time.time()
    if side not in ("derecho", "izquierdo"):
        raise SoleError("Lado desconocido: «derecho» o «izquierdo».")
    if not (30 <= prm.size_eu <= 50):
        raise SoleError("La talla debe estar entre 30 y 50 (EU).")
    if prm.top_mode not in ("perforada", "abierta", "cerrada"):
        raise SoleError("Cubierta superior: «perforada», «abierta» o «cerrada».")
    log(f"Suela {side}, talla EU {prm.size_eu:g}, vóxel {prm.voxel} mm")
    mesh, sinfo = sized_template(prm.size_eu, side, prm.width_grade_mm, prm.extra_width_mm)
    vol = build_volume(mesh, prm.voxel, log=log)
    foot = foot or generic_foot(side, prm.size_eu, prm.toe_allowance_mm)
    dm = design_maps(vol, foot, prm, log=log)
    asm = assemble(vol, dm, prm, log=log, preview_step=preview_step)
    cl = clean_field(asm["F"], asm["skin"], vol.sd, vol.P, prm.min_feature_mm, log=log)
    printable = field_to_mesh(asm["F"], vol.X, vol.Y, vol.Z)
    chk = mesh_check(printable)
    log(f"  malla imprimible: {chk['faces']:,} caras, estanca={chk['watertight']}")
    layers = {}
    for k in LAYERS:
        layers[k] = field_to_mesh(asm["layers"][k], vol.X[::asm["step"]], vol.Y[::asm["step"]], vol.Z[::asm["step"]])
    st = asm["step"]
    preview = field_to_mesh(asm["F"][::st, ::st, ::st], vol.X[::st], vol.Y[::st], vol.Z[::st]) if st > 1 else printable
    reg = dm["registration"]
    warnings = []
    rec = size_from_foot_length(reg["foot_length_loaded_mm"], prm.toe_allowance_mm) if not foot.generic else None
    if rec is not None and abs(rec - prm.size_eu) > 1.0:
        warnings.append(f"Con el pie escaneado ({reg['foot_length_loaded_mm']:.0f} mm en carga) la talla recomendada "
                        f"es EU {rec:.1f}; se ha generado la EU {prm.size_eu:g} que usa la persona.")
    if not foot.generic and reg["length_margin_mm"] < 5:
        warnings.append(f"El pie queda justo de largo en la suela (margen {reg['length_margin_mm']:.0f} mm).")
    if not foot.generic and reg["width_margin_mm"] < 0:
        warnings.append(f"El antepié del pie es {-reg['width_margin_mm']:.0f} mm más ancho que el apoyo de la suela: "
                        "aumente «anchura añadida».")
    smax = float(dm["strain"][vol.interior].max())
    if smax > prm.strain_max:
        warnings.append(f"Con la densidad máxima imprimible la deformación de diseño llega al {100 * smax:.0f} % "
                        f"(límite {100 * prm.strain_max:.0f} %): suba la dureza del material o el máximo de densidad.")
    if foot.generic:
        warnings.append("Suela generada con el pie genérico: simule la bipedestación para adaptarla a la persona.")
    if not chk["watertight"]:
        warnings.append("La malla imprimible no es estanca: revise los parámetros (tamaño de vóxel).")
    report = {
        "side": side, "size": sinfo, "recommended_size_eu": rec, "foot_source": foot.source,
        "registration": reg, "zones": dm["zones"], "density_limits": dm["clamp"],
        "material": {"shore_a": prm.shore_a, "Es_MPa": dm["Es_MPa"]}, "gibson_ashby": dm["gibson_ashby"],
        "design_law": {"load_factor": prm.load_factor, "p_ref_kPa": prm.p_ref_kpa, "strain_ref": prm.strain_ref,
                       "beta": prm.beta, "strain_range": [prm.strain_min, prm.strain_max],
                       "mean_contact_pressure_kPa": dm["p_mean"]},
        "volume": vol.info, "cleanup": cl, "mesh": chk,
        "resin_ml": float(printable.volume / 1000.0) if printable.n_faces else 0.0,
        "warnings": warnings, "seconds": round(time.time() - t0, 1),
    }
    maps = {"X": vol.X, "Y": vol.Y, "fp": vol.fp, "interior": vol.interior, "inner": asm["inner"],
            "rho": dm["rho_eff"], "E": dm["E_eff"], "pressure": dm["pressure"], "label": dm["label"],
            "cells": dm["cells"], "holes": asm["holes"]}
    log(f"Suela {side} lista en {report['seconds']} s; resina ≈ {report['resin_ml']:.0f} ml")
    return SoleResult(side, asdict(prm), report, printable, layers, maps, preview)


def design_png(res: SoleResult) -> bytes:
    """Mapa de diseño: celda por zona, densidad relativa y presión registrada (PNG)."""
    import io
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    from matplotlib.colors import ListedColormap
    m = res.maps
    ext = [m["X"][0], m["X"][-1], m["Y"][0], m["Y"][-1]]
    fp = m["fp"]
    fig, ax = plt.subplots(1, 3, figsize=(11, 7.5))
    cells = np.stack([m["cells"][c] for c in SL.CELL_TYPES], -1).argmax(-1).astype(float)
    cmap = ListedColormap(["#d9534f", "#5bc0de", "#5cb85c", "#f0ad4e"])
    for a, data, title, kw in ((ax[0], np.where(fp, cells, np.nan), "Lattice cell / zone", dict(cmap=cmap, vmin=-0.5, vmax=3.5)),
                               (ax[1], np.where(fp, m["rho"], np.nan), "Relative density ρ̄", dict(cmap="viridis")),
                               (ax[2], np.where(fp, m["pressure"], np.nan), "Static pressure (kPa)", dict(cmap="jet"))):
        im = a.imshow(data.T, origin="lower", extent=ext, **kw)
        a.contour(m["X"], m["Y"], m["inner"].T.astype(float), [0.5], colors="k", linewidths=0.8)
        a.set_title(title)
        a.set_xlabel("x (mm)")
        a.set_aspect("equal")
        if a is not ax[0]:
            fig.colorbar(im, ax=a, shrink=0.6)
    h = [plt.Rectangle((0, 0), 1, 1, color=cmap(i)) for i in range(4)]
    ax[0].legend(h, [SL.CELL_NAMES[c] for c in SL.CELL_TYPES], loc="lower center", fontsize=7, bbox_to_anchor=(0.5, -0.25))
    ax[0].set_ylabel("y (mm)")
    fig.suptitle(f"Parametric sole — {'right' if res.side == 'derecho' else 'left'} — EU {res.report['size']['size_eu']:g}")
    fig.tight_layout()
    buf = io.BytesIO()
    fig.savefig(buf, format="png", dpi=110)
    plt.close(fig)
    return buf.getvalue()
