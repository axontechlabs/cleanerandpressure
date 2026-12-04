"""Suela paramétrica desde la línea de órdenes.

Ejemplos::

    # pie genérico (sin escaneo), talla 41, los dos pies
    python cli_sole.py --talla 41 --salida salida_suela

    # con el CSV de presiones exportado por el modo bilateral
    python cli_sole.py --talla 41 --csv bilateral_pressures.csv --pies derecho --resolucion fino

Si no se indica la talla, se pregunta (es la talla que suele usar la persona).
Genera, por pie: STL imprimible, una STL por capa, el mapa de diseño (PNG) y el informe (JSON),
con nombres en inglés.
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path

from core.mesh_io import save
from core.sole import LAYER_EN, LAYERS, SoleParams, design_png, foot_from_csv, generate

EN = {"izquierdo": "left", "derecho": "right"}


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="Suela paramétrica con relleno lattice zonificado")
    ap.add_argument("--talla", type=float, help="talla de calzado (EU) que suele usar la persona")
    ap.add_argument("--pies", choices=("ambos", "izquierdo", "derecho"), default="ambos")
    ap.add_argument("--csv", help="CSV de presiones del modo bilateral (si no, pie genérico)")
    ap.add_argument("--resolucion", choices=("borrador", "normal", "fino"), default="normal")
    ap.add_argument("--cubierta", choices=("perforada", "abierta", "cerrada"), default="perforada")
    ap.add_argument("--param", action="append", default=[], metavar="CLAVE=VALOR",
                    help="cualquier parámetro de SoleParams (p. ej. shore_a=70, glue_ring_mm=20)")
    ap.add_argument("--salida", default="salida_suela")
    a = ap.parse_args(argv)
    size = a.talla
    while size is None:
        try:
            size = float(input("¿Qué talla de calzado (EU) suele usar esta persona? ").replace(",", "."))
        except ValueError:
            print("Talla no válida.")
    extra = dict(p.split("=", 1) for p in a.param)
    prm = SoleParams.from_dict({**extra, "size_eu": size, "resolution": a.resolucion, "top_mode": a.cubierta})
    out = Path(a.salida)
    out.mkdir(parents=True, exist_ok=True)
    sides = ("izquierdo", "derecho") if a.pies == "ambos" else (a.pies,)
    for s in sides:
        foot = foot_from_csv(Path(a.csv).read_bytes(), s) if a.csv else None
        r = generate(foot, s, prm)
        sn = EN[s]
        save(r.printable, out / f"sole_{sn}_printable.stl")
        for k in LAYERS:
            save(r.layers[k], out / f"sole_{sn}_{LAYER_EN[k]}.stl")
        (out / f"sole_{sn}_design.png").write_bytes(design_png(r))
        (out / f"sole_{sn}_report.json").write_text(json.dumps({"sole": r.report, "parameters": r.params},
                                                               indent=2, default=float, ensure_ascii=False))
        for w in r.report["warnings"]:
            print("  ⚠", w)
    print(f"Resultados en {out.resolve()}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
