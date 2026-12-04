"""Pruebas de la suela paramétrica (talla, lattice, ley de rigidez y malla imprimible)."""
from __future__ import annotations

import csv
import io

import numpy as np
import pytest

from core import sole as SO
from core import sole_lattice as SL
from core.sole_template import footbed_width, last_length_mm, load_template, size_from_foot_length, sized_template


def test_shore_to_modulus_gent():
    # Resione F39 (Shore 60–75 A): Es ≈ 3,6–6,3 MPa por la relación de Gent
    assert 4.2 < SL.shore_a_to_modulus(65) < 4.7
    assert SL.shore_a_to_modulus(75) > SL.shore_a_to_modulus(60)


@pytest.mark.parametrize("kind", SL.CELL_TYPES)
def test_density_and_gibson_ashby_inverse(kind):
    t = SL.density_table(kind, 9.0, 7.5, n=24)
    assert np.all(np.diff(t["rho"]) >= 0)
    rho = np.array([0.2, 0.3, 0.4])
    par = SL.param_for_density(kind, rho, 9.0, 7.5)
    assert np.all(np.isfinite(par))
    e = SL.modulus_ratio(kind, rho)
    assert np.all(np.diff(e) > 0)                       # más densidad, más rígida
    assert np.allclose(SL.density_for_modulus(kind, e), rho, rtol=1e-6)


def test_calibration_file_present():
    ga = SL.load_calibration()
    assert set(ga) == set(SL.CELL_TYPES)
    for C, n in ga.values():
        assert 0.1 < C < 5 and 1.0 < n < 3.5


def test_sizing_paris_point_and_mirror():
    base = load_template()
    m40, info = sized_template(40, "derecho")
    assert info["length_scale"] == pytest.approx(40 / 39)
    assert np.ptp(m40.vertices[:, 1]) == pytest.approx(np.ptp(base.vertices[:, 1]) * 40 / 39, rel=1e-6)
    assert footbed_width(m40) == pytest.approx(footbed_width(base) + 1.6, abs=0.05)
    assert np.ptp(m40.vertices[:, 2]) == pytest.approx(np.ptp(base.vertices[:, 2]))   # el espesor no cambia
    ml, _ = sized_template(40, "izquierdo")
    assert np.allclose(np.sort(ml.vertices[:, 0]), np.sort(-m40.vertices[:, 0]))
    assert ml.volume > 0 and m40.volume > 0                                        # normales hacia fuera
    assert last_length_mm(39) == pytest.approx(260.0)
    assert size_from_foot_length(245, 15) == pytest.approx(39.0)


def test_design_law_redistributes_load():
    """Con β > 0: más presión → suela más rígida en valor absoluto, pero con más deformación."""
    prm = SO.SoleParams()
    P = np.array([40.0, 120.0])
    eps = np.clip(prm.strain_ref * (P / prm.p_ref_kpa) ** prm.beta, prm.strain_min, prm.strain_max)
    E = P / eps
    assert E[1] > E[0] and eps[1] > eps[0]


@pytest.fixture(scope="module")
def coarse():
    prm = SO.SoleParams(voxel_mm=1.0, size_eu=40)
    return SO.generate(None, "derecho", prm, log=lambda *a: None, preview_step=1)


def test_generate_printable_watertight(coarse):
    r = coarse
    assert r.report["mesh"]["watertight"]
    assert r.printable.volume > 0
    assert 50 < r.report["resin_ml"] < 450
    assert set(r.layers) == set(SO.LAYERS)
    for k in SO.LAYERS:
        assert r.layers[k].n_faces > 0, k
    # cada zona del pie tiene su celda y una densidad dentro de los límites
    for k, z in r.report["zones"].items():
        assert z["cell"] == SO.ZONE_CELL[k]
        assert SO.SoleParams().rho_min - 1e-6 <= z["rho_min"] <= z["rho_max"] <= SO.SoleParams().rho_max + 1e-6


def test_exports(coarse):
    assert SO.design_png(coarse)[:8] == b"\x89PNG\r\n\x1a\n"


def test_foot_from_csv_english():
    foot = SO.generic_foot("izquierdo", 40)
    rev = {v: k for k, v in SO.EN_REGION.items()}
    out = io.StringIO()
    w = csv.writer(out)
    w.writerow(["side", "x_mm", "y_mm", "x_local_mm", "y_local_mm", "pressure_kPa", "contact", "region", "unloaded_height_mm"])
    for (x, y), p, r, h in zip(foot.xy, foot.pressure, foot.region, foot.height):
        key = SO.REGION_KEYS[r]
        w.writerow(["left", x, y, x, y, p, int(p > 2), rev.get(key, key), h])
    f2 = SO.foot_from_csv(out.getvalue().encode(), "izquierdo")
    assert len(f2.xy) == len(foot.xy)
    assert np.array_equal(f2.region, foot.region)
    assert f2.medial_sign == 1.0


def test_session_flow_cleaning_pressure_then_sole():
    """Limpieza + mapa de presión de la sesión bilateral -> suela, y la misma desde el CSV exportado."""
    from core import synthetic
    from core.bilateral_session import BilateralSession
    from core.mesh_io import stl_bytes
    s = BilateralSession()
    left, right = synthetic.make_foot_pair()
    s.load("izquierdo", stl_bytes(left), "l.stl")
    s.load("derecho", stl_bytes(right), "r.stl")
    s.process()
    s.simulate()
    rep = s.generate_soles(40, ["derecho"], {"voxel_mm": 1.0}, "auto")
    r = rep["derecho"]
    assert r["foot_source"] == "simulación bilateral"
    assert r["mesh"]["watertight"]
    assert r["registration"]["foot_length_loaded_mm"] > r["registration"]["foot_length_mm"]   # pie en carga
    assert "soles" in s.state() and s.state()["soles"] == ["derecho"]
    # el CSV exportado basta para generar la suela sin repetir la simulación
    s2 = BilateralSession()
    info = s2.load_sole_csv(s.export_csv())
    assert info["sides"] == ["izquierdo", "derecho"]
    rep2 = s2.generate_soles(40, ["izquierdo"], {"voxel_mm": 1.0}, "csv")
    assert rep2["izquierdo"]["foot_source"] == "CSV de presiones"
    assert rep2["izquierdo"]["mesh"]["watertight"]
    assert s2.export_sole("izquierdo", "printable")[:5] != b""
    import zipfile
    z = zipfile.ZipFile(io.BytesIO(s2.export_sole_zip("ambos")))
    assert "sole_left_printable.stl" in z.namelist() and "sole_left_lattice_infill.stl" in z.namelist()
    assert s2.sole_state()["csv_sides"] == ["derecho", "izquierdo"]
