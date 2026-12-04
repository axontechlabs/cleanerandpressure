"""Zona de los dedos: el corte y el suavizado son fieles al escaneo (comisuras, muescas, relieve).

Escaneo sintético con comisuras interdigitales estrechas y hondas, con ruido de sensor. La verdad
es la misma geometría sin ruido. Se mide, en perfiles transversales por los dedos, la profundidad de
cada comisura en el resultado frente a la del escaneo, y la superficie añadida donde el escaneo no
tiene nada.
"""
from __future__ import annotations

import io

import numpy as np
import pytest
from scipy import ndimage
from scipy.signal import find_peaks, peak_prominences

from core import synthetic as S
from core.insole import frame_view
from core.mesh import Mesh
from core.mesh_io import stl_bytes
from core.pipeline import Pipeline
from core.raster import make_grid, rasterize


def _heights(mesh: Mesh, fr, grid) -> np.ndarray:
    v = mesh.vertices.copy()
    v[:, 2] = fr.height(mesh.vertices)
    r = rasterize(Mesh(v, mesh.faces).triangles, grid)
    return np.where(r["count"] > 0, r["zmin"], np.nan)


def _plantar_part(p: Pipeline, stage: str) -> Mesh:
    plantar = p._plantar[0]
    if stage == "recortado":
        return plantar
    full, n = p.stages["suavizado"], plantar.n_vertices
    keep = (full.faces < n).all(axis=1)
    return Mesh(full.vertices[:n], full.faces[keep])


def _cleft_retention(fr, grid, ref, out) -> np.ndarray:
    q = np.arange(-55.0, 55.0, 0.25)
    ratios = []
    for sn in (0.89, 0.91, 0.93, 0.95):
        c = fr.center + fr.e1 * (fr.s0 + sn * fr.length)
        P = c[None, :] + q[:, None] * fr.e2[None, :]
        r = grid.sample_bilinear(np.nan_to_num(ref, nan=-99), P)
        o = grid.sample_bilinear(np.nan_to_num(out, nan=-99), P)
        r[r < -50] = np.nan
        o[o < -50] = np.nan
        pk, pr = find_peaks(np.where(np.isfinite(r), r, -10.0), prominence=2.0, width=(2, 60))
        for k, prom in zip(pk, pr["prominences"]):
            if prom > 30 or not np.isfinite(o[k]):     # el borde exterior del pie o una muesca abierta
                continue
            oo = np.where(np.isfinite(o), o, -10.0)
            lo, hi = max(k - 4, 0), min(k + 5, len(q))
            kk = lo + int(np.argmax(oo[lo:hi]))
            ratios.append(peak_prominences(oo, [kk])[0][0] / prom)
    return np.asarray(ratios)


def _run(depth: float, protect: bool = True, monkeypatch=None):
    clean = S.base_scan(360, 190, toe_pads=True, toe_flatten=0.8, toe_clefts=depth)
    noisy = S.add_noise(clean, 0.12, np.random.default_rng(1))
    if not protect:
        import core.pipeline as P
        monkeypatch.setattr(P, "toe_weight", lambda fr, xy: np.zeros(len(xy)))
    p = Pipeline()
    p.load(stl_bytes(noisy), "dedos.stl")
    p.analyze()
    p.auto({})
    fr = frame_view(p.reports["segmentacion"]["insole"]["frame"])
    ref_mesh = Mesh(p.frame.to_canonical(clean.vertices * p.unit_scale), clean.faces)
    xy = p._plantar[0].vertices[:, :2]
    grid = make_grid(xy.min(0) - 2, xy.max(0) + 2, 0.25, pad=2)
    ref = _heights(ref_mesh, fr, grid)
    gx, gy = grid.node_xy()
    X, Y = np.meshgrid(gx, gy, indexing="ij")
    toe = (fr.sn(np.stack([X.ravel(), Y.ravel()], 1)) >= 0.80).reshape(X.shape)
    near = ndimage.binary_dilation(np.isfinite(ref), iterations=3)
    out = {}
    for st in ("recortado", "suavizado"):
        h = _heights(_plantar_part(p, st), fr, grid)
        out[st] = {"retention": _cleft_retention(fr, grid, ref, h),
                   "invented_mm2": float((toe & np.isfinite(h) & ~near).sum() * 0.25 ** 2)}
    return p, out


@pytest.mark.parametrize("depth", [8.0, 24.0])
def test_clefts_survive_cut_and_smoothing(depth):
    p, out = _run(depth)
    assert p.reports["validacion"]["valid"], [c["name"] for c in p.reports["validacion"]["checks"] if not c["ok"]]
    for st in ("recortado", "suavizado"):
        ret = out[st]["retention"]
        assert len(ret) >= 6
        assert np.median(ret) > 0.9 and ret.min() > 0.5, (st, np.round(ret, 2))
        assert out[st]["invented_mm2"] < 5.0                  # nada de superficie donde el escaneo no tiene
    d = p.reports["suavizado"]["dedos"]
    assert d["relief_retained_pct"] > 95 and d["relief_retained_without_protection_pct"] < d["relief_retained_pct"]
    assert p.reports["recortado"]["dedos"]["interpolated_area"] < 15.0


def test_without_protection_clefts_were_lost(monkeypatch):
    """Referencia: el suavizado general (sin la protección de los dedos) se come las comisuras."""
    _, out = _run(8.0, protect=False, monkeypatch=monkeypatch)
    assert np.median(out["suavizado"]["retention"]) < 0.7


def test_isolated_sensor_spikes_are_removed_but_clefts_kept():
    from core.smoothing import PlateSpline, isolated_spikes
    clean = S.base_scan(200, 100, toe_pads=True, toe_clefts=8.0)
    p = Pipeline()
    p.load(stl_bytes(S.add_noise(clean, 0.05, np.random.default_rng(0))), "x.stl")
    p.analyze()
    p.autotune_cut({"mode": "plantilla"})
    pl = p._plantar[0]
    sp = PlateSpline(pl)
    z = pl.vertices[:, 2].copy()
    rng = np.random.default_rng(3)
    idx = rng.choice(len(z), 40, replace=False)
    z[idx] += rng.choice([-1, 1], 40) * 2.5
    spikes = isolated_spikes(sp, z)
    assert spikes[idx].mean() > 0.85 and spikes.mean() < 0.01


def test_cut_views_are_dark_and_include_toe_zoom():
    from PIL import Image
    from core.ai_tuner import cut_views_png
    p = Pipeline()
    p.load(stl_bytes(S.base_scan(160, 80, toe_pads=True, toe_clefts=6.0)), "x.stl")
    p.analyze()
    p.auto({})
    im = Image.open(io.BytesIO(cut_views_png(p))).convert("RGB")
    assert im.width / im.height > 2.8                              # cinco paneles en fila
    assert im.getpixel((3, 3)) == (0, 0, 0)                        # fondo negro


def test_grade_penalises_interpolated_toe_surface():
    from core.ai_tuner import cut_grade
    assert cut_grade(9.0, 1.0, 0.0) == pytest.approx(9.3)
    assert cut_grade(9.0, 1.0, 40.0) == pytest.approx(8.3)
    assert cut_grade(9.0, 1.0, 400.0) == pytest.approx(7.8)


def test_wall_never_folds_at_sharp_contour_corners():
    """Regresión (pie izquierdo real): en una esquina muy cerrada del contorno de los dedos, la dirección
    suavizada hacia fuera quedaba casi paralela al borde, la pared se plegaba vista desde el suelo y el
    sólido se autointersectaba. Ahora cada dirección sale hacia fuera de sus dos tramos de borde."""
    from core.insole import _outward_safe
    # contorno antihorario con una punta muy cerrada (como la punta de un dedo pequeño)
    t = np.linspace(0, 2 * np.pi, 400, endpoint=False)
    xy = np.stack([40 * np.cos(t), 20 * np.sin(t)], 1)
    xy[195:205] += np.stack([np.zeros(10), np.r_[np.linspace(0, 6, 5), np.linspace(6, 0, 5)]], 1)
    seg = np.roll(xy, -1, 0) - xy
    seg /= np.linalg.norm(seg, axis=1, keepdims=True)
    tang = np.roll(xy, -3, 0) - np.roll(xy, 3, 0)
    tang /= np.linalg.norm(tang, axis=1, keepdims=True)
    out = np.stack([tang[:, 1], -tang[:, 0]], 1)
    from scipy import ndimage as nd
    out = nd.gaussian_filter1d(out, 3.0, axis=0, mode="wrap")
    out /= np.linalg.norm(out, axis=1, keepdims=True)
    safe = _outward_safe(xy, out, 1.0)
    n_next = np.stack([seg[:, 1], -seg[:, 0]], 1)
    n_prev = np.roll(n_next, 1, 0)
    assert (np.einsum("ij,ij->i", safe, n_next) > 0).all() and (np.einsum("ij,ij->i", safe, n_prev) > 0).all()


def _crease_angles(mesh: Mesh, keep_face: np.ndarray) -> np.ndarray:
    """Ángulo (grados) entre las normales de cada par de caras vecinas (aristas de faceta = ángulos grandes)."""
    n, _ = mesh.face_normals()
    f = mesh.faces
    e = np.sort(np.concatenate([f[:, [0, 1]], f[:, [1, 2]], f[:, [2, 0]]]), axis=1)
    fid = np.tile(np.arange(len(f)), 3)
    order = np.lexsort((e[:, 1], e[:, 0]))
    e, fid = e[order], fid[order]
    same = (e[1:] == e[:-1]).all(axis=1)
    a, b = fid[:-1][same], fid[1:][same]
    ok = keep_face[a] & keep_face[b]
    c = np.clip(np.einsum("ij,ij->i", n[a[ok]], n[b[ok]]), -1, 1)
    return np.degrees(np.arccos(c))


def test_low_resolution_scan_is_not_copied_as_facets():
    """Escaneo de baja resolución (aristas de ~5 mm, como el pie izquierdo real de prueba): en los dedos la
    superficie pasa por los puntos medidos pero se interpola suave entre ellos, sin copiar las caras planas
    (que dan el aspecto «low poly»). Misma malla antes y después (solo cambia la altura): se comparan los
    pliegues entre caras vecinas en la zona de los dedos."""
    coarse = S.base_scan(50, 26)
    p = Pipeline()
    p.load(stl_bytes(coarse), "baja.stl")
    p.analyze()
    p.auto({})
    assert p.reports["validacion"]["valid"]
    d = p.reports["suavizado"]["dedos"]
    assert d["scan_point_spacing_mm"] > 3.0 and d["between_scan_points_pct"] > 50
    assert d["deviation_at_scan_points_p95_mm"] < 0.1                 # pasa por los puntos medidos
    fr = frame_view(p.reports["segmentacion"]["insole"]["frame"])
    before = p._plantar[0]
    after = _plantar_part(p, "suavizado")
    assert after.n_faces == before.n_faces
    f = before.faces
    e = np.sort(np.concatenate([f[:, [0, 1]], f[:, [1, 2]], f[:, [2, 0]]]), axis=1)
    u, c = np.unique(e, axis=0, return_counts=True)
    near_border = np.zeros(before.n_vertices, bool)
    near_border[u[c == 1].ravel()] = True
    for _ in range(3):                                                   # tres anillos desde el borde
        near_border[f[near_border[f].any(axis=1)].ravel()] = True
    keep = (fr.sn(before.centroids[:, :2]) >= 0.82) & ~near_border[f].any(axis=1)
    a0, a1 = _crease_angles(before, keep), _crease_angles(after, keep)
    for q in (95, 99):
        assert np.percentile(a1, q) < 0.75 * np.percentile(a0, q), (q, np.percentile(a0, q), np.percentile(a1, q))
