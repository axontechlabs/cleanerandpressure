"""Celdas lattice de la suela paramétrica y su mecánica (Gibson–Ashby).

Cuatro celdas, cada una para una función biomecánica distinta:

* ``diamond`` – red Schwarz D (TPMS de tipo red). Dominada por flexión: absorbe impacto
  con una curva de compresión suave. Talón.
* ``bccz``   – cúbica centrada en el cuerpo con montantes verticales. Los montantes trabajan a
  compresión directa (dominada por tracción/compresión en Z): rígida en vertical con poca
  densidad. Mediopié / soporte del arco.
* ``gyroid`` – red giroide (TPMS). Casi isótropa y muy flexible a flexión: acompaña el
  despegue del antepié. Cabezas metatarsianas.
* ``bcc``    – cúbica centrada en el cuerpo sin montantes. Ligera y blanda. Dedos.

Cada celda se describe con un **campo de distancia con signo aproximado** (mm, negativo en
el sólido) a partir de un parámetro de espesor: el umbral del TPMS o el radio de la barra.
La densidad relativa ρ̄ de cada parámetro se mide muestreando la celda (no se supone), y el
módulo efectivo sigue la ley de Gibson–Ashby

    E*/Es = C · ρ̄ⁿ

con C y n de cada celda ajustados por homogeneización por elementos finitos de un volumen
representativo (``rve_calibrate``; resultados en ``assets/sole_lattice_calibration.json``).
Es del material sale de la dureza Shore A por la relación de Gent (1958):

    E (MPa) = 0,0981 (56 + 7,62336 S) / (0,137505 (254 − 2,54 S))
"""
from __future__ import annotations

import json
from functools import lru_cache
from pathlib import Path

import numpy as np
from scipy import ndimage

CELL_TYPES = ("diamond", "bccz", "gyroid", "bcc")
CELL_NAMES = {"diamond": "Diamante (Schwarz D, red)", "bccz": "BCC + montantes Z",
              "gyroid": "Giroide (red)", "bcc": "BCC"}
CALIB_FILE = Path(__file__).resolve().parent.parent / "assets" / "sole_lattice_calibration.json"

# Valores de partida si no hay calibración guardada (se sustituyen por los de la FEA).
DEFAULT_GA = {"diamond": (0.62, 1.91), "bccz": (0.55, 1.45), "gyroid": (0.45, 2.10), "bcc": (0.30, 2.05)}


def shore_a_to_modulus(shore_a: float) -> float:
    """Módulo de Young (MPa) a partir de la dureza Shore A (Gent, 1958)."""
    s = float(shore_a)
    return 0.0981 * (56.0 + 7.62336 * s) / (0.137505 * (254.0 - 2.54 * s))


# ============================================================================ campos de celda
TWO_PI = 2.0 * np.pi
_BCC_CORNERS = np.array([[x, y, z] for x in (0, 1) for y in (0, 1) for z in (0, 1)], float)


def _smin_exp(ds: list[np.ndarray], k: float) -> np.ndarray:
    """Unión suave (mínimo exponencial) de distancias: nodos redondeados, sin aristas vivas."""
    acc = np.zeros_like(ds[0])
    for d in ds:
        acc += np.exp(-d / k)
    return -k * np.log(np.maximum(acc, 1e-30))


def _seg_dist(p: np.ndarray, a: np.ndarray, b: np.ndarray) -> np.ndarray:
    ba = b - a
    pa = p - a
    t = np.clip((pa @ ba) / float(ba @ ba), 0.0, 1.0)
    return np.linalg.norm(pa - t[:, None] * ba, axis=1)


def strut_distance(q: np.ndarray, cell_mm: np.ndarray, kind: str) -> np.ndarray:
    """Distancia (mm) al eje de las barras de una celda BCC/BCCz.

    ``q``: coordenadas fraccionarias en [0,1)³; ``cell_mm``: (N,3) o (3,) tamaño de celda.
    """
    cell_mm = np.broadcast_to(np.asarray(cell_mm, float), q.shape)
    p = q * cell_mm
    c = 0.5 * cell_mm
    ds = []
    for corner in _BCC_CORNERS:
        a = c
        b = corner * cell_mm
        ba = b - a
        pa = p - a
        t = np.clip((pa * ba).sum(1) / np.maximum((ba * ba).sum(1), 1e-12), 0.0, 1.0)
        ds.append(np.linalg.norm(pa - t[:, None] * ba, axis=1))
    if kind == "bccz":
        # montantes verticales en las cuatro aristas (compartidas por las celdas vecinas)
        dx = np.minimum(p[:, 0], cell_mm[:, 0] - p[:, 0])
        dy = np.minimum(p[:, 1], cell_mm[:, 1] - p[:, 1])
        ds.append(np.hypot(dx, dy))
    k = 0.04 * float(np.mean(cell_mm[:, :2]))
    return _smin_exp(ds, k)


def tpms(u: np.ndarray, cell_mm: np.ndarray, kind: str):
    """Valor y módulo del gradiente (1/mm) de la red TPMS (sólido donde f > t)."""
    cell_mm = np.broadcast_to(np.asarray(cell_mm, float), u.shape)
    X = TWO_PI * u
    sx, cx = np.sin(X[:, 0]), np.cos(X[:, 0])
    sy, cy = np.sin(X[:, 1]), np.cos(X[:, 1])
    sz, cz = np.sin(X[:, 2]), np.cos(X[:, 2])
    k = TWO_PI / cell_mm
    if kind == "gyroid":
        f = sx * cy + sy * cz + sz * cx
        gx = (cx * cy - sz * sx) * k[:, 0]
        gy = (-sx * sy + cy * cz) * k[:, 1]
        gz = (-sy * sz + cz * cx) * k[:, 2]
    elif kind == "diamond":
        f = sx * sy * sz + sx * cy * cz + cx * sy * cz + cx * cy * sz
        gx = (cx * sy * sz + cx * cy * cz - sx * sy * cz - sx * cy * sz) * k[:, 0]
        gy = (sx * cy * sz - sx * sy * cz + cx * cy * cz - cx * sy * sz) * k[:, 1]
        gz = (sx * sy * cz - sx * cy * sz - cx * sy * sz + cx * cy * cz) * k[:, 2]
    else:
        raise ValueError(kind)
    return f, np.sqrt(gx * gx + gy * gy + gz * gz) + 1e-6


def cell_sdf(kind: str, u: np.ndarray, cell_mm: np.ndarray, par: np.ndarray) -> np.ndarray:
    """Distancia con signo aproximada (mm, < 0 en el sólido) de una celda.

    ``u`` son coordenadas en unidades de celda (sin reducir a [0,1)); ``par`` es el umbral del
    TPMS (diamond, gyroid) o el radio de la barra en mm (bcc, bccz).
    """
    if kind in ("diamond", "gyroid"):
        f, g = tpms(u, cell_mm, kind)
        return (par - f) / g
    q = u - np.floor(u)
    return strut_distance(q, cell_mm, kind) - par


# ============================================================================ densidad y tamaño
def param_range(kind: str, cell_mm) -> np.ndarray:
    if kind in ("diamond", "gyroid"):
        return np.linspace(1.35, -0.6, 40) if kind == "gyroid" else np.linspace(0.95, -0.4, 40)
    a = float(np.mean(cell_mm[:2]))
    return np.linspace(0.025 * a, 0.22 * a, 40)


@lru_cache(maxsize=32)
def density_table(kind: str, a: float, cz: float, n: int = 32) -> dict:
    """ρ̄(parámetro), espesor mínimo del sólido y tamaño de poro, medidos en la celda.

    El espesor de barra y el poro se miden con la transformada de distancia sobre la celda
    replicada periódicamente (equivalente cilíndrico: 6 × distancia media al contorno).
    """
    cell = np.array([a, a, cz], float)
    g = (np.arange(n) + 0.5) / n
    U = np.stack(np.meshgrid(g, g, g, indexing="ij"), -1).reshape(-1, 3)
    pars = param_range(kind, cell)
    rho, thick, pore = [], [], []
    h = cell / n
    for p in pars:
        d = cell_sdf(kind, U, cell, np.full(len(U), p)).reshape(n, n, n)
        solid = d < 0
        rho.append(float(solid.mean()))
        tiled = np.pad(solid, n // 2, mode="wrap")
        sl = (slice(n // 2, n // 2 + n),) * 3
        dt_s = ndimage.distance_transform_edt(tiled, sampling=h)[sl]
        dt_v = ndimage.distance_transform_edt(~tiled, sampling=h)[sl]
        # Espesor característico de barra: para un cilindro de radio R la distancia media al
        # contorno dentro de su sección es R/3, así que 2R = 6·media (igual para el poro).
        thick.append(float(6.0 * dt_s[solid].mean()) if solid.any() else 0.0)
        pore.append(float(6.0 * dt_v[~solid].mean()) if (~solid).any() else 0.0)
    rho = np.array(rho)
    order = np.argsort(rho)
    return {"param": pars[order], "rho": rho[order], "thickness_mm": np.array(thick)[order],
            "pore_mm": np.array(pore)[order]}


def param_for_density(kind: str, rho: np.ndarray, a: float, cz: float) -> np.ndarray:
    t = density_table(kind, float(a), float(cz))
    return np.interp(rho, t["rho"], t["param"])


def feature_sizes(kind: str, rho, a: float, cz: float):
    t = density_table(kind, float(a), float(cz))
    return np.interp(rho, t["rho"], t["thickness_mm"]), np.interp(rho, t["rho"], t["pore_mm"])


def printable_density_range(kind: str, a: float, cz: float, min_feature_mm: float, min_pore_mm: float):
    """Densidades con barras ≥ ``min_feature_mm`` y poros ≥ ``min_pore_mm`` (drenaje de resina)."""
    t = density_table(kind, float(a), float(cz))
    ok = (t["thickness_mm"] >= min_feature_mm) & (t["pore_mm"] >= min_pore_mm)
    if not ok.any():
        return None
    r = t["rho"][ok]
    return float(r.min()), float(r.max())


# ============================================================================ Gibson–Ashby
def load_calibration() -> dict:
    try:
        data = json.loads(CALIB_FILE.read_text())
        return {k: (float(v["C"]), float(v["n"])) for k, v in data["cells"].items()}
    except Exception:  # noqa: BLE001 - sin calibración guardada se usan los valores de partida
        return dict(DEFAULT_GA)


def modulus_ratio(kind: str, rho, ga: dict | None = None):
    C, n = (ga or load_calibration())[kind]
    return C * np.power(np.clip(rho, 1e-4, 1.0), n)


def density_for_modulus(kind: str, e_ratio, ga: dict | None = None):
    """Inversa de Gibson–Ashby: ρ̄ = (E*/(C·Es))^(1/n)."""
    C, n = (ga or load_calibration())[kind]
    return np.power(np.clip(e_ratio, 1e-9, None) / C, 1.0 / n)


# ============================================================================ calibración por FEA
def _hex8(nu: float):
    C = np.array([[1 - nu, nu, nu, 0, 0, 0], [nu, 1 - nu, nu, 0, 0, 0], [nu, nu, 1 - nu, 0, 0, 0],
                  [0, 0, 0, (1 - 2 * nu) / 2, 0, 0], [0, 0, 0, 0, (1 - 2 * nu) / 2, 0],
                  [0, 0, 0, 0, 0, (1 - 2 * nu) / 2]]) / ((1 + nu) * (1 - 2 * nu))
    nodes = np.array([[0, 0, 0], [1, 0, 0], [1, 1, 0], [0, 1, 0], [0, 0, 1], [1, 0, 1], [1, 1, 1], [0, 1, 1]], float)
    g = np.array([0.5 - 0.5 / np.sqrt(3), 0.5 + 0.5 / np.sqrt(3)])
    KE = np.zeros((24, 24))
    for x in g:
        for y in g:
            for z in g:
                dN = np.zeros((8, 3))
                for a, (nx, ny, nz) in enumerate(nodes):
                    fx, fy, fz = (x if nx else 1 - x), (y if ny else 1 - y), (z if nz else 1 - z)
                    sx, sy, sz = (1 if nx else -1), (1 if ny else -1), (1 if nz else -1)
                    dN[a] = [sx * fy * fz, fx * sy * fz, fx * fy * sz]
                B = np.zeros((6, 24))
                for a in range(8):
                    B[0, 3 * a], B[1, 3 * a + 1], B[2, 3 * a + 2] = dN[a]
                    B[3, 3 * a], B[3, 3 * a + 1] = dN[a, 1], dN[a, 0]
                    B[4, 3 * a + 1], B[4, 3 * a + 2] = dN[a, 2], dN[a, 1]
                    B[5, 3 * a], B[5, 3 * a + 2] = dN[a, 2], dN[a, 0]
                KE += B.T @ C @ B / 8
    return KE


def rve_modulus(kind: str, rho: float, a: float = 9.0, cz: float = 7.5, h: float = 0.45,
                ncell=(2, 2, 2), nu: float = 0.45) -> tuple[float, float]:
    """Módulo efectivo en compresión vertical (E*/Es) de un bloque de celdas por FEA.

    Elementos hexaédricos de 8 nodos sobre el vóxel; compresión del 1 % entre placas
    (deslizamiento libre) con caras laterales de simetría. Devuelve (ρ̄ real, E*/Es).
    """
    import scipy.sparse as sp
    from scipy.sparse.linalg import cg
    cell = np.array([a, a, cz])
    nx, ny, nz = [int(round(n * s / h)) for n, s in zip(ncell, cell)]
    gi = [(np.arange(m) + 0.5) * h / s for m, s in zip((nx, ny, nz), cell)]
    U = np.stack(np.meshgrid(*gi, indexing="ij"), -1).reshape(-1, 3)
    par = float(param_for_density(kind, np.array([rho]), a, cz)[0])
    m = (cell_sdf(kind, U, cell, np.full(len(U), par)) < 0).reshape(nx, ny, nz)
    lab, _ = ndimage.label(m)
    sz = np.bincount(lab.ravel())
    sz[0] = 0
    m = lab == np.argmax(sz)
    ei, ej, ek = np.nonzero(m)
    off = np.array([[0, 0, 0], [1, 0, 0], [1, 1, 0], [0, 1, 0], [0, 0, 1], [1, 0, 1], [1, 1, 1], [0, 1, 1]])
    nid = ((ei[:, None] + off[:, 0]) * (ny + 1) + (ej[:, None] + off[:, 1])) * (nz + 1) + (ek[:, None] + off[:, 2])
    uniq, inv = np.unique(nid, return_inverse=True)
    inv = inv.reshape(-1, 8)
    edof = (3 * inv[:, :, None] + np.arange(3)).reshape(-1, 24)
    KE = _hex8(nu) * h
    K = sp.coo_matrix((np.tile(KE.ravel(), len(ei)), (np.repeat(edof, 24, 1).ravel(), np.tile(edof, (1, 24)).ravel())),
                      shape=(3 * len(uniq),) * 2).tocsr()
    zi = uniq % (nz + 1)
    yi = (uniq // (nz + 1)) % (ny + 1)
    xi = uniq // ((nz + 1) * (ny + 1))
    eps = 0.01
    fixed, val = [], []
    for sel, comp, v in ((zi == 0, 2, 0.0), (zi == nz, 2, -eps * nz * h), (xi == 0, 0, 0.0), (xi == nx, 0, 0.0),
                         (yi == 0, 1, 0.0), (yi == ny, 1, 0.0)):
        idx = np.flatnonzero(sel)
        fixed.extend(3 * idx + comp)
        val.extend([v] * len(idx))
    fixed, ui = np.unique(np.array(fixed), return_index=True)
    val = np.array(val)[ui]
    free = np.ones(K.shape[0], bool)
    free[fixed] = False
    u = np.zeros(K.shape[0])
    u[fixed] = val
    rhs = -K[free][:, fixed] @ val
    Kff = K[free][:, free]
    x, _ = cg(Kff, rhs, M=sp.diags(1.0 / Kff.diagonal()), rtol=1e-6, maxiter=20000)
    u[free] = x
    R = K @ u
    top = np.flatnonzero(zi == nz)
    F = -R[3 * top + 2].sum()
    return float(m.mean()), float((F / (nx * ny * h * h)) / eps)


def rve_calibrate(a: float = 9.0, cz: float = 7.5, densities=(0.18, 0.26, 0.36), h: float = 0.45,
                  save: bool = True) -> dict:
    """Ajusta C y n de Gibson–Ashby para cada celda (regresión log-log sobre la FEA)."""
    out = {"cell_mm": [a, a, cz], "voxel_mm": h, "method": "hex8 FEA, 1 % compresión vertical, 2×2×2 celdas",
           "cells": {}}
    for kind in CELL_TYPES:
        pts = [rve_modulus(kind, r, a, cz, h) for r in densities]
        rr = np.array([p[0] for p in pts])
        ee = np.array([p[1] for p in pts])
        n, lnC = np.polyfit(np.log(rr), np.log(ee), 1)
        out["cells"][kind] = {"C": float(np.exp(lnC)), "n": float(n),
                              "samples": [{"rho": float(r), "E_ratio": float(e)} for r, e in zip(rr, ee)]}
    if save:
        CALIB_FILE.write_text(json.dumps(out, indent=1))
    return out


if __name__ == "__main__":
    import sys
    if "--calibrate" in sys.argv:
        print(json.dumps(rve_calibrate(), indent=1))
    else:
        for k in CELL_TYPES:
            t = density_table(k, 9.0, 7.5)
            print(k, "rho", t["rho"][[0, -1]].round(3), "thick", t["thickness_mm"][[0, -1]].round(2),
                  "pore", t["pore_mm"][[0, -1]].round(2))
