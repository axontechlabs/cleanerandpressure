"""Sesión bilateral: dos escaneos, dos limpiezas independientes y una simulación conjunta.

Cada pie se limpia con el mismo ``Pipeline`` que la aplicación de un pie (mismos criterios de
segmentación, suavizado, reparación y sólido). Los STL limpios se exportan en el marco de su
archivo, sin las transformaciones de colocación, que solo se aplican a la copia simulada.
"""
from __future__ import annotations

import time
from pathlib import Path

import numpy as np

from .bilateral import (SIDES, BilateralError, Placement, SimParams, StanceParams, face_pressure,
                        place_feet, prepare_foot, pressure_csv, result_json, simulate)
from .mesh import Mesh
from .pipeline import Pipeline, PipelineError


class BilateralSession:
    def __init__(self, workspace: str | Path | None = None):
        ws = Path(workspace) if workspace else None
        self.pipes = {s: Pipeline(ws / f"bilateral_{s}" if ws else None) for s in SIDES}
        self.reset_results()

    def reset_results(self, keep_processing: bool = True):
        self.feet = {}
        self.placements = None
        self.place_info = None
        self.stance = StanceParams()
        self.result = None
        self.process_reports = getattr(self, "process_reports", {}) if keep_processing else {}

    # ------------------------------------------------------------------ carga y limpieza
    def _slot(self, side: str) -> str:
        if side not in SIDES:
            raise BilateralError("Lado desconocido: use «izquierdo» o «derecho».")
        return side

    def load(self, side: str, data: bytes, name: str) -> dict:
        side = self._slot(side)
        rep = self.pipes[side].load(data, name)
        self.process_reports.pop(side, None)
        self.reset_results()
        return rep

    def swap(self) -> dict:
        self.pipes["izquierdo"], self.pipes["derecho"] = self.pipes["derecho"], self.pipes["izquierdo"]
        a, b = self.process_reports.get("izquierdo"), self.process_reports.get("derecho")
        self.process_reports = {k: v for k, v in (("izquierdo", b), ("derecho", a)) if v is not None}
        self.reset_results()
        return self.state()

    def process(self, params: dict | None = None, ai_client=None, ai_rounds: int = 6) -> dict:
        """Limpia ambos escaneos por separado con el pipeline existente y valida los sólidos.

        Con ``ai_client``, el corte de cada pie lo revisa y reajusta la IA dentro del proceso.
        """
        for s in SIDES:
            if self.pipes[s].work is None:
                raise BilateralError(f"Falta el escaneo del pie {s}.")
        out = {}
        for s in SIDES:
            t0 = time.time()
            if ai_client is not None:
                from .ai_tuner import auto_with_ai
                r = auto_with_ai(self.pipes[s], ai_client, params, rounds=ai_rounds)
            else:
                r = self.pipes[s].auto(params)
            v = r["validacion"]
            out[s] = {
                "file": self.pipes[s].name, "valid": bool(v["valid"]), "seconds": round(time.time() - t0, 1),
                "faces": v.get("faces"), "volume_cm3": (v.get("volume") or 0) / 1000.0,
                "failed_checks": [c["name"] for c in v["checks"] if not c["ok"]],
                "warnings": sum((r.get(k, {}).get("warnings", []) for k in ("segmentacion", "recortado", "suavizado")), []),
                "deviation_mean_mm": v.get("quality", {}).get("deviation", {}).get("mean"),
                "cobertura": (r.get("recortado") or {}).get("cobertura"),
                "ia": ({"history": r["ia"]["history"], "model": r["ia"]["model"], "usage": r["ia"]["usage"]}
                       if r.get("ia") else None),
            }
        self.process_reports = out
        self.reset_results()
        return out

    # ------------------------------------------------------------------ colocación
    def _ready(self):
        for s in SIDES:
            p = self.pipes[s]
            if "solido" not in p.stages or "suavizado" not in p.stages:
                raise BilateralError(f"Procese primero los dos escaneos (falta el pie {s}).")
            if not self.process_reports.get(s, {}).get("valid"):
                raise BilateralError(f"El sólido del pie {s} no ha superado la validación geométrica: "
                                     "revíselo en la aplicación de un pie antes de simular.")

    def place(self, stance: dict | None = None) -> dict:
        self._ready()
        self.stance = StanceParams.from_dict(stance)
        self.feet = {s: prepare_foot(self.pipes[s].stages["suavizado"], self.pipes[s].stages["solido"], s,
                                     self.stance.load_point) for s in SIDES}
        self.placements, self.place_info = place_feet(self.feet, self.stance)
        self.result = None
        return self.placement_report()

    def placement_report(self) -> dict:
        if not self.feet:
            return {}
        return {"stance": self.place_info, "feet": {s: self.feet[s].info for s in SIDES}}

    def positioned(self, side: str) -> tuple[Mesh, int]:
        if not self.placements:
            raise BilateralError("Coloque primero los pies.")
        f = self.feet[side]
        return self.placements[side].apply(f.solid_local), f.n_sole_faces

    # ------------------------------------------------------------------ simulación
    def simulate(self, sim: dict | None = None, stance: dict | None = None) -> dict:
        if stance is not None or not self.placements:
            self.place(stance)
        sp = SimParams.from_dict(sim)
        self.result = simulate(self.feet, self.placements, sp)
        self._loaded = {}
        try:
            self._add_loaded_feet(sp)
        except Exception as e:  # noqa: BLE001 - la expansión nunca impide la simulación
            self.result.setdefault("warnings", []).append(f"No se ha podido calcular el pie en carga: {e}")
        return self.report()

    def _add_loaded_feet(self, sp) -> None:
        """Expansión del pie al pisar y sólido del pie en carga (expandido y aplastado)."""
        from .loaded_foot import expansion, loaded_mesh, public
        for s in SIDES:
            exp = expansion(self.result, s, self.feet[s], sp)
            solid, n = self.positioned(s)
            self._loaded[s] = loaded_mesh(self.result, s, self.feet[s], self.placements[s], solid, n, exp)
            self.result["feet"][s]["loaded_foot"] = public(exp)

    def export_loaded(self, side: str, fmt: str = "stl") -> bytes:
        """STL del pie en carga (un pie, o «ambos» en un solo archivo, en el marco de la simulación)."""
        from .mesh import merge_meshes
        from .mesh_io import export_bytes
        if self.result is None or not getattr(self, "_loaded", None):
            raise BilateralError("Ejecute primero la simulación.")
        if side in ("ambos", "both"):
            return export_bytes(merge_meshes([self._loaded[s] for s in SIDES]), fmt)
        if side not in self._loaded:
            raise BilateralError(f"Pie desconocido: {side}")
        return export_bytes(self._loaded[side], fmt)

    def report(self) -> dict:
        if self.result is None:
            return {}
        r = {k: v for k, v in self.result.items() if not k.startswith("_")}
        r["placement"] = self.placement_report()
        return r

    def face_pressures(self, side: str) -> np.ndarray:
        if self.result is None:
            raise BilateralError("Ejecute primero la simulación.")
        m, n = self.positioned(side)
        sole = Mesh(m.vertices, m.faces[:n])
        return face_pressure(self.result, sole, side)

    # ------------------------------------------------------------------ exportación
    def export_stl(self, side: str, fmt: str = "stl") -> bytes:
        p = self.pipes[self._slot(side)]
        if "solido" not in p.stages:
            raise BilateralError(f"No hay STL limpio del pie {side}: procese los escaneos.")
        if not self.process_reports.get(side, {}).get("valid"):
            raise BilateralError(f"El sólido del pie {side} no es válido: no se exporta.")
        return p.export("solido", fmt)

    def export_csv(self) -> bytes:
        if self.result is None:
            raise BilateralError("Ejecute primero la simulación.")
        from .report_en import csv_to_english
        return csv_to_english(pressure_csv(self.result))

    def export_json(self) -> bytes:
        if self.result is None:
            raise BilateralError("Ejecute primero la simulación.")
        extra = {"placement": self.placement_report(),
                 "processing": self.process_reports,
                 "files": {s: self.pipes[s].name for s in SIDES}}
        from .report_en import json_to_english
        return json_to_english(result_json(self.result, extra))

    def map_png(self, which: str = "bilateral") -> bytes:
        if self.result is None:
            raise BilateralError("Ejecute primero la simulación.")
        from .pressure_maps import render_map
        return render_map(self.result, which, lang="en")

    # ------------------------------------------------------------------ suela paramétrica
    def generate_soles(self, size_eu: float, sides=SIDES, params: dict | None = None, foot_source: str = "auto",
                       log=None) -> dict:
        """Suela paramétrica de cada pie (ver ``core/sole.py``).

        ``foot_source``: «simulacion» (exige la simulación), «generico» o «auto» (la simulación si
        existe; si no, el pie genérico)."""
        from .sole import SoleError, SoleParams, foot_from_session, generate
        prm = SoleParams.from_dict({**(params or {}), "size_eu": size_eu})
        if not hasattr(self, "soles"):
            self.soles = {}
        csv_feet = getattr(self, "sole_csv_feet", {})
        out = {}
        for s in sides:
            if foot_source == "csv":
                if s not in csv_feet:
                    raise SoleError(f"El CSV cargado no tiene el pie {s}.")
                foot = csv_feet[s]
            elif foot_source == "generico":
                foot = None
            elif self.result is not None:
                foot = foot_from_session(self, s)         # limpieza + mapa de presión de esta sesión
            elif foot_source == "auto" and s in csv_feet:
                foot = csv_feet[s]
            elif foot_source == "auto":
                foot = None
            else:
                raise SoleError("Simule primero la bipedestación (o cargue un CSV de presiones).")
            res = generate(foot, s, prm, log=log or (lambda *a: None))
            self.soles[s] = res
            out[s] = res.report
        return out

    def load_sole_csv(self, data: bytes) -> dict:
        """CSV de presiones exportado antes: permite generar la suela sin repetir la simulación."""
        from .sole import SoleError, foot_from_csv
        feet = {}
        for s in SIDES:
            try:
                feet[s] = foot_from_csv(data, s)
            except SoleError:
                pass
            except (KeyError, ValueError) as e:
                raise SoleError(f"El CSV no tiene el formato de «Presiones (CSV)»: {e}") from e
        if not feet:
            raise SoleError("El CSV no contiene celdas de ningún pie.")
        self.sole_csv_feet = feet
        return {"sides": [s for s in SIDES if s in feet], "cells": {s: int(len(f.xy)) for s, f in feet.items()}}

    def sole_state(self) -> dict:
        return {"reports": {s: r.report for s, r in getattr(self, "soles", {}).items()},
                "csv_sides": sorted(getattr(self, "sole_csv_feet", {}).keys())}

    def export_sole_zip(self, side: str) -> bytes:
        """Todo lo de la suela (STL imprimible, STL de cada capa, mapa de diseño e informe) en un ZIP."""
        import io
        import zipfile
        from .sole import LAYER_EN, LAYERS, SoleError
        sides = [s for s in SIDES if s in getattr(self, "soles", {})] if side in ("ambos", "both") else [side]
        if not sides:
            raise SoleError("Genere primero la suela.")
        en = {"izquierdo": "left", "derecho": "right"}
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
            for s in sides:
                self.sole(s)
                n = en[s]
                z.writestr(f"sole_{n}_printable.stl", self.export_sole(s, "printable"))
                for k in LAYERS:
                    z.writestr(f"sole_{n}_{LAYER_EN[k]}.stl", self.export_sole(s, k))
                z.writestr(f"sole_{n}_design.png", self.export_sole(s, "design"))
                z.writestr(f"sole_{n}_report.json", self.export_sole(s, "json"))
        return buf.getvalue()

    def sole(self, side: str):
        from .sole import SoleError
        r = getattr(self, "soles", {}).get(side)
        if r is None:
            raise SoleError(f"Genere primero la suela del pie {side}.")
        return r

    def export_sole(self, side: str, what: str = "printable", fmt: str = "stl") -> bytes:
        from .mesh_io import export_bytes
        from .sole import LAYERS, SoleError, design_png
        r = self.sole(side)
        if what == "printable":
            return export_bytes(r.printable, fmt)
        if what in LAYERS:
            return export_bytes(r.layers[what], fmt)
        if what == "design":
            return design_png(r)
        if what == "json":
            from .bilateral import result_json
            return result_json({"sole": r.report, "parameters": r.params})
        raise SoleError("Exportación de suela desconocida.")

    # ------------------------------------------------------------------ simulación FEA de la suela
    def fea_load(self, data: bytes, name: str) -> dict:
        """STL de suela subido por el usuario (cualquier origen)."""
        from .mesh_io import load_stl_bytes
        from .sole_fea import FEAError, align_sole
        try:
            mesh = load_stl_bytes(data)
        except ValueError as e:
            raise FEAError(str(e)) from e
        self.fea_src = {"mesh": mesh, "name": name, "cell_maps": None, "design": None, "side": None}
        self.fea_result = None
        _, info = align_sole(mesh)
        self.fea_src["align"] = info
        return {"name": name, "faces": int(mesh.n_faces), "align": info}

    def fea_use_sole(self, side: str) -> dict:
        """La suela generada en esta sesión (sabe qué celda hay en cada zona y su ley de diseño)."""
        from .sole_fea import align_sole
        r = self.sole(side)
        m = r.maps
        self.fea_src = {"mesh": r.printable, "name": f"sole_{'right' if side == 'derecho' else 'left'}_printable.stl",
                        "cell_maps": {"X": m["X"], "Y": m["Y"], "cells": m["cells"]}, "design": r.params, "side": side}
        self.fea_result = None
        _, info = align_sole(r.printable)
        self.fea_src["align"] = info
        return {"name": self.fea_src["name"], "faces": int(r.printable.n_faces), "align": info, "side": side}

    def fea_preview(self, flip: bool = False):
        """Suela colocada sobre el suelo (malla ligera para la vista) y caras que tocan el suelo."""
        from .sole_fea import FEAError, align_sole, light_surface
        src = getattr(self, "fea_src", None)
        if not src:
            raise FEAError("Suba primero el STL de la suela (o use la suela generada).")
        m, info = align_sole(src["mesh"], flip)
        src["align"] = info
        return light_surface(m)

    def fea_foot(self, side: str, source: str):
        from .sole import foot_from_session
        csv_feet = getattr(self, "sole_csv_feet", {})
        if source == "csv" and side in csv_feet:
            return csv_feet[side]
        if source == "generico":
            return None
        if self.result is not None:
            return foot_from_session(self, side)
        if source == "auto" and side in csv_feet:
            return csv_feet[side]
        if source in ("simulacion", "csv"):
            from .sole_fea import FEAError
            raise FEAError("No hay simulación (ni CSV de ese pie) en esta sesión: use el pie genérico.")
        return None

    def fea_defaults(self) -> dict:
        """Peso y reparto de la simulación bilateral, si la hay."""
        if self.result is None:
            return {}
        g = self.result.get("global", {})
        return {"mass_kg": g.get("mass_kg"), "split": {"izquierdo": g.get("split_left_pct"), "derecho": g.get("split_right_pct")}}

    def fea_run(self, side: str, params: dict | None, foot_source: str = "auto", log=None) -> dict:
        from .sole_fea import FEAError, FEAParams, run
        src = getattr(self, "fea_src", None)
        if not src:
            raise FEAError("Suba primero el STL de la suela (o use la suela generada).")
        d = dict(params or {})
        dflt = self.fea_defaults()
        if not d.get("mass_kg") and dflt.get("mass_kg"):
            d["mass_kg"] = dflt["mass_kg"]
        if not d.get("share_pct") and (dflt.get("split") or {}).get(side):
            d["share_pct"] = dflt["split"][side]
        prm = FEAParams.from_dict(d)
        foot = self.fea_foot(side, foot_source)
        res = run(src["mesh"], side, foot, prm, cell_maps=src.get("cell_maps"), name=src["name"],
                  log=log or (lambda *a: None), design=src.get("design"))
        res.report["source_file"] = src["name"]
        self.fea_result = res
        return res.report

    def fea(self):
        from .sole_fea import FEAError
        r = getattr(self, "fea_result", None)
        if r is None:
            raise FEAError("Ejecute primero la simulación FEA.")
        return r

    def fea_state(self) -> dict:
        src = getattr(self, "fea_src", None)
        r = getattr(self, "fea_result", None)
        return {"source": None if not src else {"name": src["name"], "side": src.get("side"), "align": src.get("align"),
                                                "generated": src.get("cell_maps") is not None},
                "report": None if r is None else r.report, "defaults": self.fea_defaults(),
                "soles": sorted(getattr(self, "soles", {}).keys()), "simulated": self.result is not None,
                "csv_sides": sorted(getattr(self, "sole_csv_feet", {}).keys())}

    def fea_zip(self) -> bytes:
        import io
        import zipfile
        from .sole_fea import CASE_EN, comparison_png, report_json, zones_csv
        r = self.fea()
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
            z.writestr("sole_fea_report.json", report_json(r))
            z.writestr("sole_fea_zones.csv", zones_csv(r))
            for (k, lvl, case) in r.cases:
                if k == "lattice":
                    z.writestr(f"sole_fea_{CASE_EN[case]}_{'quick' if lvl == 'quick' else 'detailed'}.png",
                               comparison_png(r, case, lvl))
        return buf.getvalue()

    def state(self) -> dict:
        return {
            "files": {s: self.pipes[s].name for s in SIDES},
            "processed": {s: self.process_reports.get(s) for s in SIDES},
            "placed": bool(self.placements),
            "simulated": self.result is not None,
            "soles": sorted(getattr(self, "soles", {}).keys()),
        }


__all__ = ["BilateralSession", "BilateralError", "PipelineError", "Placement"]
