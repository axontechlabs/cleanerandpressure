"""Alineación a posteriori de un STL limpio ya exportado con su CSV de presiones.

Para datos antiguos, exportados antes de que la aplicación guardara los STL en el marco del pie:
el STL limpio está en el marco del escáner y el CSV en el del pie (``x_local_mm``, ``y_local_mm``),
sin la transformación que los une. El CSV, sin embargo, contiene la geometría de la planta en el
marco del pie: ``unloaded_height_mm`` es la altura de la piel sobre el suelo en cada celda de
1 mm. Basta, pues, con un registro rígido (sin escala ni espejo) de la cara plantar del STL sobre
esa nube de puntos:

1. Escala: el STL se pasa a mm si viene en otras unidades (mismo criterio que la aplicación).
2. Arranque: ejes principales del STL frente a los del CSV (largo ↔ Y, ancho ↔ X, espesor ↔ Z),
   probando las cuatro combinaciones de sentido que son rotaciones propias.
3. ICP punto-plano recortado, con la condición de que la normal de la superficie emparejada mire
   hacia el suelo (la piel es la cara inferior del sólido): así no se confunde con la base.
4. Se elige el arranque con menor error y se informa del error residual (RMS, mm).

El marco de postura (``x_mm``, ``y_mm``) se obtiene ajustando, fila a fila, la transformación
plana exacta entre las dos parejas de columnas del CSV.
"""
from __future__ import annotations

import csv
import io

import numpy as np
from scipy.spatial import cKDTree

from .mesh import Mesh
from .mesh_analysis import detect_unit_scale

SIDE_KEYS = {"left": "left", "right": "right", "izquierdo": "left", "derecho": "right", "l": "left", "r": "right"}


class AlignError(RuntimeError):
    pass


def read_pressure_csv(data: bytes | str) -> dict:
    """Columnas del CSV de presiones por pie (acepta cabeceras en inglés o en español)."""
    text = data.decode("utf-8") if isinstance(data, (bytes, bytearray)) else data
    rows = list(csv.reader(io.StringIO(text)))
    head = [h.strip() for h in rows[0]]
    alias = {"pie": "side", "presion_kPa": "pressure_kPa", "altura_sin_carga_mm": "unloaded_height_mm"}
    head = [alias.get(h, h) for h in head]
    need = ("side", "x_mm", "y_mm", "x_local_mm", "y_local_mm", "unloaded_height_mm")
    missing = [k for k in need if k not in head]
    if missing:
        raise AlignError(f"Faltan columnas en el CSV: {', '.join(missing)}")
    idx = {k: head.index(k) for k in need}
    out: dict[str, dict] = {}
    for r in rows[1:]:
        if not r:
            continue
        side = SIDE_KEYS.get(r[idx["side"]].strip().lower())
        if side is None:
            continue
        d = out.setdefault(side, {k: [] for k in need[1:]})
        for k in need[1:]:
            d[k].append(float(r[idx[k]]))
    return {s: {k: np.asarray(v) for k, v in d.items()} for s, d in out.items()}


def _rigid2d(a: np.ndarray, b: np.ndarray) -> np.ndarray:
    """Transformación plana rígida (4×4) que lleva los puntos a → b (Kabsch, sin reflexión)."""
    ca, cb = a.mean(axis=0), b.mean(axis=0)
    U, _, Vt = np.linalg.svd((a - ca).T @ (b - cb))
    d = np.sign(np.linalg.det(Vt.T @ U.T)) or 1.0
    R = Vt.T @ np.diag([1.0, d]) @ U.T
    M = np.eye(4)
    M[:2, :2] = R
    M[:2, 3] = cb - R @ ca
    return M


def _pca(p: np.ndarray):
    c = p.mean(axis=0)
    w, V = np.linalg.eigh(np.cov((p - c).T))
    return c, V[:, ::-1]                          # columnas: de mayor a menor varianza


def _face_samples(mesh: Mesh):
    tri = mesh.triangles
    n = np.cross(tri[:, 1] - tri[:, 0], tri[:, 2] - tri[:, 0])
    area = 0.5 * np.linalg.norm(n, axis=1)
    ok = area > 1e-9
    n = n[ok] / (2.0 * area[ok, None])
    return tri[ok].mean(axis=1), n


def _icp(src_pts, src_n, tree, target, H0, iters=60, skin_down: bool = True):
    """ICP punto-plano. ``H`` lleva el CSV (marco del pie) al STL; devuelve H y el error."""
    H = H0.copy()
    rms, inl = np.inf, 0.0
    down = np.array([0.0, 0.0, -1.0 if skin_down else 1.0])
    for it in range(iters):
        x = target @ H[:3, :3].T + H[:3, 3]
        dist, j = tree.query(x)
        q, nq = src_pts[j], src_n[j]
        # la normal del STL, vista en el marco del pie, debe mirar al suelo (piel = cara inferior)
        n_foot = nq @ H[:3, :3]                   # Rᵀ·n
        facing = n_foot @ down > 0.3
        thr = max(2.0, 3.0 * float(np.median(dist[facing]))) if facing.any() else 2.0
        keep = facing & (dist < (thr if it > 5 else 1e9))
        if keep.sum() < 50:
            return H, np.inf, 0.0
        xk, qk, nk = x[keep], q[keep], nq[keep]
        A = np.hstack([np.cross(xk, nk), nk])
        b = np.einsum("ij,ij->i", qk - xk, nk)
        sol, *_ = np.linalg.lstsq(A, b, rcond=None)
        w, t = sol[:3], sol[3:]
        th = np.linalg.norm(w)
        if th > 1e-12:
            k = w / th
            K = np.array([[0, -k[2], k[1]], [k[2], 0, -k[0]], [-k[1], k[0], 0]])
            dR = np.eye(3) + np.sin(th) * K + (1 - np.cos(th)) * K @ K
        else:
            dR = np.eye(3)
        D = np.eye(4)
        D[:3, :3] = dR
        D[:3, 3] = t
        H = D @ H
        res = np.abs(b - A @ sol)
        rms, inl = float(np.sqrt(np.mean(res ** 2))), float(keep.mean())
        if th < 1e-7 and np.linalg.norm(t) < 1e-5:
            break
    return H, rms, inl


def align_to_csv(mesh: Mesh, side_data: dict, max_points: int = 20000) -> dict:
    """Registra un sólido limpio (marco del escáner) en el marco del pie y de la postura del CSV."""
    guess, unit = detect_unit_scale(mesh.extents)
    mm = Mesh(mesh.vertices * guess, mesh.faces)
    target = np.stack([side_data["x_local_mm"], side_data["y_local_mm"], side_data["unloaded_height_mm"]], axis=1)
    if len(target) < 200:
        raise AlignError("El CSV tiene muy pocas celdas de este pie para alinear.")
    rng = np.random.default_rng(0)
    tsub = target if len(target) <= max_points else target[rng.choice(len(target), max_points, replace=False)]
    src_pts, src_n = _face_samples(mm)
    tree = cKDTree(src_pts)
    cs, Vs = _pca(mm.vertices)
    ct, _ = _pca(tsub)
    best = None
    for skin_down, s1, s2 in [(d, a, b) for d in (True, False) for a in (1.0, -1.0) for b in (1.0, -1.0)]:
        # marco del pie: largo = Y, ancho = X, espesor = Z
        A = np.stack([s2 * Vs[:, 1], s1 * Vs[:, 0], np.cross(s2 * Vs[:, 1], s1 * Vs[:, 0])])  # STL → pie
        G = np.eye(4)
        G[:3, :3] = A
        p = (mm.vertices - cs) @ A.T
        G[:3, 3] = -A @ cs + np.array([ct[0], ct[1], tsub[:, 2].min() - p[:, 2].min()])
        H, rms, inl = _icp(src_pts, src_n, tree, tsub, np.linalg.inv(G), skin_down=skin_down)
        score = rms / max(inl, 1e-3) ** 2
        if best is None or score < best[0]:
            best = (score, H, rms, inl, skin_down)
    _, H, rms, inl, skin_down = best
    H, rms, inl = _icp(src_pts, src_n, tree, target, H, iters=40, skin_down=skin_down)   # con todas las celdas
    G = np.linalg.inv(H)                                                # STL (mm) → pie
    f2s = _rigid2d(np.stack([side_data["x_local_mm"], side_data["y_local_mm"]], 1),
                   np.stack([side_data["x_mm"], side_data["y_mm"]], 1))
    S = np.diag([guess, guess, guess, 1.0])
    return {
        "unit_guess": unit, "unit_scale_to_mm": float(guess),
        "scan_mm_to_foot": G, "raw_file_to_foot": G @ S, "foot_to_stance": f2s,
        "scan_mm_to_stance": f2s @ G, "rms_mm": rms, "inlier_fraction": inl, "skin_faces_down": skin_down,
        "foot_mesh": Mesh(mm.vertices @ G[:3, :3].T + G[:3, 3], mm.faces.copy()),
    }
