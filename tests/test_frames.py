"""Alineación entre los STL limpios, el CSV de presiones y los PNG (mismas unidades y ejes).

Comprueba con números, no a ojo, que lo exportado se superpone sin reescalar:

* el STL en marco de pie reproduce, celda a celda, la altura sin carga del CSV en
  (x_local_mm, y_local_mm); el STL en marco de postura, en (x_mm, y_mm);
* las matrices del JSON llevan el STL del archivo original exactamente a esos marcos;
* el escaneo en metros se exporta en milímetros y su matriz incluye la escala;
* los metadatos del PNG sitúan cada centro de presiones en su píxel.
"""
from __future__ import annotations

import csv
import io
import json
import zipfile

import numpy as np
import pytest

from core import frames as FR
from core import synthetic as S
from core.bilateral import SIDES
from core.bilateral_session import BilateralSession
from core.mesh import Mesh
from core.mesh_io import load_stl_bytes, stl_bytes
from core.raster import Grid, rasterize

EN = {"izquierdo": "left", "derecho": "right"}


@pytest.fixture(scope="module")
def pair():
    return S.make_foot_pair(ns=160, nt=80)


@pytest.fixture(scope="module")
def sim(pair):
    s = BilateralSession()
    # el pie izquierdo llega en metros y con una orientación arbitraria del escáner
    R = _rot(np.radians([23.0, -41.0, 117.0]))
    left_m = Mesh((pair[0].vertices @ R.T + np.array([311.0, -57.0, 902.0])) / 1000.0, pair[0].faces)
    s.load("izquierdo", stl_bytes(left_m), "C900-S01-L-BF.stl")
    s.load("derecho", stl_bytes(pair[1]), "C900-S01-R-BF.stl")
    rep = s.process()
    assert all(rep[x]["valid"] for x in SIDES)
    s.simulate({"mass": 70.0})
    return s


def _rot(a):
    cx, cy, cz = np.cos(a)
    sx, sy, sz = np.sin(a)
    Rx = np.array([[1, 0, 0], [0, cx, -sx], [0, sx, cx]])
    Ry = np.array([[cy, 0, sy], [0, 1, 0], [-sy, 0, cy]])
    Rz = np.array([[cz, -sz, 0], [sz, cz, 0], [0, 0, 1]])
    return Rz @ Ry @ Rx


def _csv(s):
    rows = list(csv.DictReader(io.StringIO(s.export_csv().decode())))
    out = {}
    for side in ("left", "right"):
        r = [x for x in rows if x["side"] == side]
        out[side] = {k: np.array([float(x[k]) for x in r]) for k in
                     ("x_mm", "y_mm", "x_local_mm", "y_local_mm", "unloaded_height_mm", "pressure_kPa")}
    return out


def _underside(mesh: Mesh, xy: np.ndarray) -> np.ndarray:
    """Altura mínima de la malla en cada punto (x, y) (la piel plantar es la cara inferior)."""
    lo, hi = xy.min(axis=0) - 3, xy.max(axis=0) + 3
    res = 0.5
    n = np.ceil((hi - lo) / res).astype(int) + 1
    g = Grid(float(lo[0]), float(lo[1]), res, int(n[0]), int(n[1]))
    tri = mesh.triangles.copy()
    tri[..., 2] *= -1.0
    r = rasterize(tri, g)
    zmin = np.where(r["count"] > 0, -r["zmax"], np.nan)
    i, j = g.index(xy)
    return zmin[i, j]


@pytest.mark.parametrize("frame,cx,cy", [("foot", "x_local_mm", "y_local_mm"), ("stance", "x_mm", "y_mm")])
def test_clean_stl_overlays_csv(sim, frame, cx, cy):
    data = _csv(sim)
    for s in SIDES:
        m = load_stl_bytes(sim.export_stl(s, "stl", frame))
        d = data[EN[s]]
        z = _underside(m, np.stack([d[cx], d[cy]], axis=1))
        ok = np.isfinite(z)
        assert ok.mean() > 0.97                                   # la huella del CSV cae sobre el STL
        err = np.abs(z[ok] - d["unloaded_height_mm"][ok])
        assert np.median(err) < 0.15 and np.percentile(err, 95) < 1.0, (s, frame, np.percentile(err, [50, 95]))


def test_foot_frame_is_metric_and_upright(sim):
    rep = sim.frames_report()
    for s in SIDES:
        m = load_stl_bytes(sim.export_stl(s, "stl", "foot"))
        L = rep["feet"][EN[s]]["foot_length_mm"]
        ext = m.vertices.max(axis=0) - m.vertices.min(axis=0)
        assert 200 < L < 300 and ext[1] == pytest.approx(L, abs=12)   # el largo va en +Y, en mm
        assert ext[0] < ext[1]
        assert abs(m.vertices[:, 2].min()) < 3.0                      # la planta apoya en Z = 0
        heel = m.vertices[m.vertices[:, 1] < 0.15 * L]
        assert abs(np.median(heel[:, 0])) < 15                         # talón centrado en el origen


def test_matrices_map_scan_and_raw_files(sim, pair):
    rep = sim.frames_report()
    left = rep["feet"]["left"]
    assert left["unit_scale_to_mm"] == 1000.0 and rep["feet"]["right"]["unit_scale_to_mm"] == 1.0
    for s in SIDES:
        f = rep["feet"][EN[s]]
        for k in ("scan_mm_to_foot", "scan_mm_to_stance", "foot_to_stance"):
            assert FR.is_rigid(np.array(f[k]), 1e-6)                    # rígidas: sin escala ni espejo
        scan = load_stl_bytes(sim.export_stl(s, "stl", "scan"))
        foot = load_stl_bytes(sim.export_stl(s, "stl", "foot"))
        stance = load_stl_bytes(sim.export_stl(s, "stl", "stance"))
        assert np.allclose(FR.apply(np.array(f["scan_mm_to_foot"]), scan).vertices, foot.vertices, atol=1e-3)
        assert np.allclose(FR.apply(np.array(f["scan_mm_to_stance"]), scan).vertices, stance.vertices, atol=1e-3)
    # el escaneo bruto en metros: su matriz incluye ×1000 y lo lleva al mismo sitio
    raw = sim.pipes["izquierdo"]._raw_scaled
    raw_file = Mesh(raw.vertices / 1000.0, raw.faces)
    M = np.array(left["raw_file_to_foot"])
    assert np.linalg.det(M[:3, :3]) == pytest.approx(1e9, rel=1e-6)
    a = FR.apply(M, raw_file).vertices
    b = FR.apply(np.array(left["scan_mm_to_foot"]), raw).vertices
    assert np.allclose(a, b, atol=1e-3)


def test_png_pixels_are_millimetres(sim):
    from PIL import Image
    for which in ("bilateral", "izquierdo"):
        img = Image.open(io.BytesIO(sim.map_png(which)))
        meta = json.loads(img.text["axontech:frame"])
        assert meta["mm_per_px"] == pytest.approx(meta["mm_per_px_y"], rel=1e-6)   # aspecto 1:1
        px = np.asarray(img.convert("RGB")).astype(int)
        for s in (SIDES if which == "bilateral" else (which,)):
            cx, cy = sim.result["feet"][s]["cop_world_mm"]
            u = (cx - meta["x0_mm"]) / meta["mm_per_px"]
            v = (meta["y0_mm"] - cy) / meta["mm_per_px"]
            patch = px[int(round(v)) - 1:int(round(v)) + 2, int(round(u)) - 1:int(round(u)) + 2]
            assert (patch.min(axis=2) > 200).any()                      # la cruz blanca del CdP está ahí


def test_package_contains_aligned_set(sim):
    z = zipfile.ZipFile(io.BytesIO(sim.export_package()))
    names = set(z.namelist())
    assert {"README_coordinate_frames.md", "coordinate_frames.json", "bilateral_pressures.csv",
            "pressure_map_bilateral.png", "feet_clean_stance_frame.stl", "foot_left_clean_foot_frame.stl",
            "foot_right_clean_foot_frame.stl", "bilateral_results.json"} <= names
    res = json.loads(z.read("bilateral_results.json"))
    assert res["coordinate_frames"]["units"] == "mm"
    both = load_stl_bytes(z.read("feet_clean_stance_frame.stl"))
    assert both.n_faces == sum(load_stl_bytes(sim.export_stl(s, "stl", "stance")).n_faces for s in SIDES)


def test_align_existing_scan_frame_files(sim):
    """Datos antiguos: STL limpio en marco del escáner + CSV → mismo resultado que la exportación nueva."""
    from core.align import align_to_csv, read_pressure_csv
    data = read_pressure_csv(sim.export_csv())
    for s in SIDES:
        scan = load_stl_bytes(sim.export_stl(s, "stl", "scan"))
        if s == "izquierdo":
            scan = Mesh(scan.vertices / 1000.0, scan.faces)          # como si viniera en metros
        out = align_to_csv(scan, data[EN[s]])
        ref = load_stl_bytes(sim.export_stl(s, "stl", "foot"))
        err = np.linalg.norm(out["foot_mesh"].vertices - ref.vertices, axis=1)
        assert out["rms_mm"] < 0.3 and err.max() < 1.0, (s, out["rms_mm"], err.max())
        assert FR.is_rigid(out["scan_mm_to_foot"], 1e-6)
        st = FR.apply(out["scan_mm_to_stance"], Mesh(scan.vertices * out["unit_scale_to_mm"], scan.faces))
        ref_st = load_stl_bytes(sim.export_stl(s, "stl", "stance"))
        assert np.abs(st.vertices - ref_st.vertices).max() < 1.0
