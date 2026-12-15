"""Simulación FEA de la compresión de una suela desde la línea de órdenes.

Ejemplos::

    # cualquier STL de suela, pie genérico, 70 kg, rápida
    python cli_sole_fea.py mi_suela.stl --pie derecho --peso 70

    # con el CSV de presiones del modo bilateral y la simulación detallada (barras reales)
    python cli_sole_fea.py sole_right_printable.stl --csv bilateral_pressures.csv --detallada --voxel 0.5

Compara la suela con la suela normal (la inyectada de referencia, maciza) y dice, por zonas, si el
lattice cede lo que pide la ley de diseño. Salidas en inglés: informe JSON, tabla por zonas (CSV)
y un PNG de mapas por caso.
"""
from __future__ import annotations

import argparse
from pathlib import Path

from core.mesh_io import load_stl
from core.sole import foot_from_csv
from core.sole_fea import CASE_EN, CASES, SOLES, ZONE_NAMES, FEAParams, comparison_png, report_json, run, zones_csv

VERD = {"stiffer": "MÁS RÍGIDO que el diseño", "on_target": "según el diseño", "softer": "MÁS BLANDO que el diseño"}


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="FEA de la compresión de una suela (lattice frente a suela maciza)")
    ap.add_argument("stl", help="STL de la suela (de la herramienta o de cualquier CAD)")
    ap.add_argument("--pie", choices=("derecho", "izquierdo"), default="derecho")
    ap.add_argument("--csv", help="CSV de presiones del modo bilateral (si no, pie genérico)")
    ap.add_argument("--peso", type=float, default=70.0, help="kg")
    ap.add_argument("--reparto", type=float, default=50.0, help="%% del peso sobre este pie de pie")
    ap.add_argument("--casos", default="bipedestacion,talon,despegue")
    ap.add_argument("--tejido", action="store_true", help="pie con tejido blando (reparto) en vez de presión impuesta")
    ap.add_argument("--detallada", action="store_true", help="añade la simulación con las barras reales")
    ap.add_argument("--voxel", type=float, default=0.5, help="vóxel de la simulación detallada (mm)")
    ap.add_argument("--invertir", action="store_true", help="usar la cara opuesta como cara de apoyo")
    ap.add_argument("--param", action="append", default=[], metavar="CLAVE=VALOR",
                    help="cualquier parámetro de FEAParams (p. ej. shore_a=70, ref_material=caucho)")
    ap.add_argument("--salida", default="salida_fea")
    a = ap.parse_args(argv)
    extra = dict(p.split("=", 1) for p in a.param)
    prm = FEAParams.from_dict({**extra, "mass_kg": a.peso, "share_pct": a.reparto, "cases": a.casos,
                               "load_mode": "tejido" if a.tejido else "presion", "flip": a.invertir,
                               "detail": "detallada" if a.detallada else "rapida", "voxel_detail_mm": a.voxel})
    foot = foot_from_csv(Path(a.csv).read_bytes(), a.pie) if a.csv else None
    res = run(load_stl(a.stl), a.pie, foot, prm, name=Path(a.stl).name)
    out = Path(a.salida)
    out.mkdir(parents=True, exist_ok=True)
    (out / "sole_fea_report.json").write_bytes(report_json(res))
    (out / "sole_fea_zones.csv").write_bytes(zones_csv(res))
    for (k, lvl, case) in res.cases:
        if k == "lattice":
            (out / f"sole_fea_{CASE_EN[case]}_{lvl}.png").write_bytes(comparison_png(res, case, lvl))
    rep = res.report
    for lvl, block in (("rápida", rep["quick"]), ("detallada", rep["detailed"])):
        lat = block.get("lattice") or {}
        for case in CASES:
            r = lat.get(case)
            if not isinstance(r, dict):
                continue
            print(f"\n{CASES[case]} · {lvl} · {rep['forces_N'][case]:.0f} N")
            for z, d in r["zones"].items():
                n = (block.get("normal") or {}).get(case, {}).get("zones", {}).get(z, {})
                v = VERD.get(d.get("verdict"), "—")
                s = (f"  {ZONE_NAMES[z]:<24} lattice ε {d.get('lattice_strain_mean_pct', float('nan')):5.1f} % "
                     f"(diseño {d.get('design_strain_pct', float('nan')):5.1f} %) → {v}; compresión "
                     f"{d['compression_mean_mm']:.2f} mm")
                if n:
                    s += f" (suela normal {n['compression_mean_mm']:.2f} mm)"
                print(s)
    for w in rep["warnings"]:
        print("⚠", w)
    print(f"\nResultados en {out}  ({', '.join(SOLES)})")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
