"""Pruebas de la simulación FEA de la suela (solver de vóxeles, cara de apoyo y comparación)."""
from __future__ import annotations

import numpy as np
import pytest

from core import sole_fea as SF
from core.mesh import Mesh
from core.voxel_fea import VoxelFEA


def _block_load(f: VoxelFEA, p: float, top_z: float):
    xyz = f.node_xyz
    n = len(xyz)
    s = np.zeros(3 * n)
    bot = np.flatnonzero(xyz[:, 2] < 1e-9)
    s[3 * bot + 2] = 1e3 * f.fine.Ee.max() * f.h
    s[0::3] += 1e-8
    s[1::3] += 1e-8
    f.set_springs(s)
    top = np.flatnonzero(xyz[:, 2] > top_z - 1e-9)
    F = np.zeros(3 * n)
    nx, ny = f.fine.shape[0], f.fine.shape[1]
    ix = np.round((xyz[top, 0] - f.origin[0]) / f.h).astype(int)
    iy = np.round((xyz[top, 1] - f.origin[1]) / f.h).astype(int)
    w = np.where((ix == 0) | (ix == nx), 0.5, 1.0) * np.where((iy == 0) | (iy == ny), 0.5, 1.0)
    F[3 * top + 2] = -p * f.h * f.h * w
    return F, top


@pytest.mark.parametrize("nu", [0.3, 0.45])
def test_voxel_block_uniaxial_matches_theory(nu):
    """Bloque sobre un suelo sin rozamiento, presión uniforme: u = p·t/E (exacto en elasticidad lineal)."""
    E0, p, h = 4.4, 0.1, 1.0
    f = VoxelFEA(np.full((24, 12, 10), E0), h, (0, 0, 0), nu=nu, coarse_dofs=800, log=lambda *a: None)
    assert len(f.levels) >= 2                         # usa de verdad la multimalla
    F, top = _block_load(f, p, 10.0)
    u, info = f.solve(F, rtol=1e-8)
    assert info["converged"]
    assert u[3 * top + 2].mean() == pytest.approx(-p * 10.0 / E0, rel=2e-3)


def test_two_materials_add_up():
    """Dos materiales en los mismos vóxeles con el mismo ν equivalen a uno con la suma de módulos."""
    E = np.full((12, 8, 6), 2.0)
    a = VoxelFEA(E, 1.0, (0, 0, 0), nu=0.3, log=lambda *x: None, E2=np.full_like(E, 1.0), nu2=0.3)
    b = VoxelFEA(3.0 * np.ones_like(E), 1.0, (0, 0, 0), nu=0.3, log=lambda *x: None)
    x = np.random.default_rng(0).random(a.fine.ndof)
    assert np.allclose(a.fine.matvec(x), b.fine.matvec(x), rtol=1e-5, atol=1e-6)


def _box(lo, hi) -> Mesh:
    x0, y0, z0 = lo
    x1, y1, z1 = hi
    v = np.array([[x0, y0, z0], [x1, y0, z0], [x1, y1, z0], [x0, y1, z0],
                  [x0, y0, z1], [x1, y0, z1], [x1, y1, z1], [x0, y1, z1]], float)
    f = np.array([[0, 2, 1], [0, 3, 2], [4, 5, 6], [4, 6, 7], [0, 1, 5], [0, 5, 4],
                  [2, 3, 7], [2, 7, 6], [1, 2, 6], [1, 6, 5], [0, 4, 7], [0, 7, 3]])
    return Mesh(v, f)


def _sole_like() -> Mesh:
    """Suela de juguete: losa con tacos debajo, más ancha delante; tumbada y girada en el espacio."""
    parts = [_box((-30, 0, 4), (30, 250, 20))]          # losa
    for y in range(10, 245, 20):
        w = 25 if y > 150 else 18                         # antepié más ancho
        parts.append(_box((-w, y, 0), (w, y + 12, 4.5)))   # tacos que tocan el suelo
    parts.append(_box((-45, 160, 4), (45, 220, 20)))      # el antepié más ancho
    V, F, off = [], [], 0
    for m in parts:
        V.append(m.vertices)
        F.append(m.faces + off)
        off += len(m.vertices)
    m = Mesh(np.vstack(V), np.vstack(F))
    # al revés (cara de apoyo arriba) y girada 30° en planta, como un STL cualquiera
    a = np.radians(30)
    R = np.array([[np.cos(a), -np.sin(a), 0], [np.sin(a), np.cos(a), 0], [0, 0, 1]]) @ np.diag([1, -1, -1])
    return Mesh(m.vertices @ R.T + np.array([12, -40, 70]), m.faces)


def test_align_detects_tread_face_and_axis():
    m, info = SF.align_sole(_sole_like())
    v = m.vertices
    assert v[:, 2].min() == pytest.approx(0.0, abs=1e-6)
    assert info["length_mm"] == pytest.approx(250, abs=1.5)        # eje largo en Y
    # los tacos quedan abajo: la losa empieza a 4 mm del suelo
    assert np.ptp(v[:, 2]) == pytest.approx(20, abs=0.6)
    top = v[v[:, 2] > 19.5]
    assert len(top) > 0
    # el extremo ancho (antepié) está en +Y
    wide = v[np.abs(v[:, 0]) > 40]
    assert wide[:, 1].mean() > 0.5 * info["length_mm"]


def test_design_strain_law_matches_sole_design():
    """La deformación esperada usa la misma ley que la suela paramétrica (ε = ε_ref·(P/P_ref)^β)."""
    n = 40
    fr = SF.FootRaster(np.arange(n, dtype=float), np.arange(n, dtype=float), np.full((n, n), 100.0),
                       np.zeros((n, n), int), np.zeros((n, n)), np.ones((n, n), bool),
                       np.zeros((n, n)), {})
    standing = float(fr.p0.sum()) * 1e-3              # la presión ya corresponde a esta fuerza
    t = SF.design_targets(fr, np.full((n, n), 150.0), standing, None)
    Pd = 1.5 * 100.0
    eps_d = 0.15 * (Pd / 150.0) ** 0.5
    assert np.allclose(t, 150.0 / (Pd / eps_d))


def test_quick_run_on_sole_like():
    prm = SF.FEAParams(cases="bipedestacion", voxel_quick_mm=2.0, size_eu=39)
    res = SF.run(_sole_like(), "derecho", None, prm, log=lambda *a: None)
    rep = res.report
    for key in SF.SOLES:
        r = rep["quick"][key]["bipedestacion"]
        assert r["force_N"] == pytest.approx(70 * 9.81 * 0.5, rel=1e-6)
        assert r["compression_max_mm"] > 0
    assert "bipedestacion" in rep["comparison"]
    png = SF.comparison_png(res, "bipedestacion")
    assert png[:4] == b"\x89PNG"
    v, f, val = SF.display_mesh(res, "lattice", "quick", "bipedestacion")
    assert len(f) == len(val) and np.isfinite(val).all()
