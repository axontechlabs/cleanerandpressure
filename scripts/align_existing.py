"""Alinea STL limpios ya exportados (marco del escáner) con su CSV de presiones.

Para los datos exportados antes de que la aplicación guardara los STL en el marco del pie
(por ejemplo, C001–C004 de la base de datos). No cambia la geometría: solo la mueve (rotación y
traslación, y paso a mm si el archivo venía en metros).

Uso:

    python scripts/align_existing.py --csv C001-S01-BF-PM.csv \
        --left C001-S01-L-BF-CL.stl --right C001-S01-R-BF-CL.stl --out alineados/

Genera, por pie, ``<nombre>-FOOTFRAME.stl`` (= x_local_mm, y_local_mm del CSV),
``<nombre>-STANCEFRAME.stl`` (= x_mm, y_mm del CSV y de los PNG) y ``coordinate_frames.json``
con las matrices y el error residual. Si el error RMS supera 0,5 mm, lo avisa.
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from core import frames as FR  # noqa: E402
from core.align import align_to_csv, read_pressure_csv  # noqa: E402
from core.mesh_io import load_stl, save  # noqa: E402


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--csv", required=True, help="CSV de presiones bilateral (…-PM.csv)")
    ap.add_argument("--left", help="STL limpio del pie izquierdo (marco del escáner)")
    ap.add_argument("--right", help="STL limpio del pie derecho (marco del escáner)")
    ap.add_argument("--out", default=None, help="carpeta de salida (por defecto, la del CSV)")
    a = ap.parse_args(argv)
    csv_path = Path(a.csv)
    out = Path(a.out) if a.out else csv_path.parent
    out.mkdir(parents=True, exist_ok=True)
    data = read_pressure_csv(csv_path.read_bytes())
    report = {"units": "mm", "csv": csv_path.name,
              "frames": {"foot": "CSV x_local_mm, y_local_mm (Z = height above ground)",
                         "stance": "CSV x_mm, y_mm and PNG maps"},
              "convention": "4x4 homogeneous, column vectors: p_dest = M @ [x, y, z, 1]", "feet": {}}
    status = 0
    for side, path in (("left", a.left), ("right", a.right)):
        if not path:
            continue
        if side not in data:
            print(f"[{side}] el CSV no tiene filas de este pie", file=sys.stderr)
            status = 1
            continue
        p = Path(path)
        res = align_to_csv(load_stl(p), data[side])
        foot = res["foot_mesh"]
        stance = FR.apply(res["foot_to_stance"], foot)
        save(foot, out / f"{p.stem}-FOOTFRAME.stl")
        save(stance, out / f"{p.stem}-STANCEFRAME.stl")
        report["feet"][side] = {
            "source_file": p.name, "unit_scale_to_mm": res["unit_scale_to_mm"],
            "rms_mm": round(res["rms_mm"], 4), "inlier_fraction": round(res["inlier_fraction"], 4),
            **{k: res[k].round(9).tolist() for k in ("scan_mm_to_foot", "raw_file_to_foot", "foot_to_stance",
                                                      "scan_mm_to_stance")},
        }
        flag = "OK" if res["rms_mm"] <= 0.5 and res["inlier_fraction"] > 0.9 else "REVISAR"
        if flag != "OK":
            status = 2
        print(f"[{side}] {p.name}: RMS {res['rms_mm']:.3f} mm · {100 * res['inlier_fraction']:.1f} % de celdas "
              f"emparejadas · escala ×{res['unit_scale_to_mm']:g} · {flag}")
    (out / f"{csv_path.stem}-coordinate_frames.json").write_text(json.dumps(report, indent=1))
    return status


if __name__ == "__main__":
    raise SystemExit(main())
