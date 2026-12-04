"""Sesión bilateral: dos escaneos, dos limpiezas independientes y una simulación conjunta.

Cada pie se limpia con el mismo ``Pipeline`` que la aplicación de un pie (mismos criterios de
segmentación, suavizado, reparación y sólido).

Exportación con marcos alineados (ver ``core/frames.py``): por defecto los STL limpios salen en el
marco de cada pie, el mismo de las columnas ``x_local_mm``/``y_local_mm`` del CSV; también en el
marco de la postura (``x_mm``/``y_mm`` del CSV y de los PNG) y, para trazabilidad, en el del archivo
original. Todo en milímetros. Las mallas limpias del pipeline no se modifican nunca.
"""
from __future__ import annotations

import io
import json
import time
import zipfile
from dataclasses import asdict
from pathlib import Path

import numpy as np

from .bilateral import (SIDES, BilateralError, Placement, SimParams, StanceParams, face_pressure,
                        place_feet, prepare_foot, pressure_csv, result_json, simulate)
from . import frames as FR
from .mesh import Mesh, merge_meshes
from .mesh_io import export_bytes
from .pipeline import Pipeline, PipelineError

EN_SIDE = {"izquierdo": "left", "derecho": "right"}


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
        self._side_check = {}
        self.reset_results()
        return rep

    def swap(self) -> dict:
        """Intercambia los escaneos izquierdo y derecho SIN reprocesarlos.

        La limpieza de cada escaneo no depende del lado declarado (el lado medial se deduce de la
        geometría), así que los sólidos ya procesados, su validación y la revisión por IA se
        conservan. Si ya había colocación o simulación, se rehacen al momento con los mismos
        parámetros (segundos, sin IA).
        """
        had_place = bool(self.placements)
        prev_sim = dict(self.result["params"]) if self.result is not None else None
        stance = asdict(self.stance)
        self.pipes["izquierdo"], self.pipes["derecho"] = self.pipes["derecho"], self.pipes["izquierdo"]
        a, b = self.process_reports.get("izquierdo"), self.process_reports.get("derecho")
        self.process_reports = {k: v for k, v in (("izquierdo", b), ("derecho", a)) if v is not None}
        self.reset_results()
        self.stance = StanceParams.from_dict(stance)
        redo = None
        if (had_place or prev_sim is not None) and self._valid_both():
            self.place(stance)
            redo = "colocacion"
            if prev_sim is not None:
                self.simulate(prev_sim, None)
                redo = "simulacion"
        self._side_check = self._safe_side_check()
        return {"swapped": True, "reprocessed": False, "redone": redo}

    def _valid_both(self) -> bool:
        return all("solido" in self.pipes[s].stages and self.process_reports.get(s, {}).get("valid") for s in SIDES)

    def side_check(self) -> dict:
        """Lado detectado por la geometría frente al declarado, para avisar (y ofrecer el intercambio)."""
        if not self._valid_both():
            return {}
        out = {}
        for s in SIDES:
            p = self.pipes[s]
            f = prepare_foot(p.stages["suavizado"], p.stages["solido"], s, self.stance.load_point)
            out[s] = {"declared": s, "detected": f.detected_side, "confidence": f.side_confidence}
        both = all(out[s]["detected"] != s for s in SIDES)
        sure = all(out[s]["confidence"] in ("alta", "media") for s in SIDES)
        out["swap_suggested"] = bool(both and sure)
        return out

    def process(self, params: dict | None = None, ai_client=None, ai_rounds: int = 6, emit=None,
                should_stop=None, lang: str = "es") -> dict:
        """Limpia ambos escaneos por separado con el pipeline existente y valida los sólidos.

        Con ``ai_client``, el corte de cada pie lo revisa y reajusta la IA dentro del proceso; cada
        ronda se emite en directo por ``emit`` y ``should_stop`` la detiene (quedándose con el mejor).
        """
        for s in SIDES:
            if self.pipes[s].work is None:
                raise BilateralError(f"Falta el escaneo del pie {s}.")
        out = {}
        for s in SIDES:
            t0 = time.time()
            if emit:
                emit({"type": "stage", "label": s, "text": "limpieza del escaneo"})
            if ai_client is not None:
                from .ai_tuner import auto_with_ai
                r = auto_with_ai(self.pipes[s], ai_client, params, rounds=ai_rounds, emit=emit,
                                 should_stop=should_stop, label=s, lang=lang)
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
                "ia": ({"history": r["ia"]["history"], "model": r["ia"]["model"], "usage": r["ia"]["usage"],
                        "grade": r["ia"].get("grade"), "approved": r["ia"].get("approved"),
                        "restored_round": r["ia"].get("restored_round")}
                       if r.get("ia") else None),
            }
        self.process_reports = out
        self.reset_results()
        self._side_check = self._safe_side_check()
        return out

    def _safe_side_check(self) -> dict:
        try:
            return self.side_check()
        except Exception:  # noqa: BLE001 - es solo un aviso
            return {}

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

    def face_pressures(self, side: str, corners: bool = False) -> np.ndarray:
        if self.result is None:
            raise BilateralError("Ejecute primero la simulación.")
        m, n = self.positioned(side)
        sole = Mesh(m.vertices, m.faces[:n])
        return face_pressure(self.result, sole, side, corners)

    # ------------------------------------------------------------------ exportación
    def _check_clean(self, side: str):
        p = self.pipes[self._slot(side)]
        if "solido" not in p.stages:
            raise BilateralError(f"No hay STL limpio del pie {side}: procese los escaneos.")
        if not self.process_reports.get(side, {}).get("valid"):
            raise BilateralError(f"El sólido del pie {side} no es válido: no se exporta.")
        return p

    def _ensure_placed(self):
        """Marcos de pie y de postura disponibles (los de la última colocación o simulación)."""
        if not self.feet or not self.placements:
            self.place(asdict(self.stance))

    def clean_solid(self, side: str, frame: str = "foot") -> Mesh:
        """Sólido limpio en mm en el marco pedido: «foot», «stance» o «scan» (archivo original)."""
        if frame not in FR.FRAMES:
            raise BilateralError(f"Marco desconocido: {frame}. Use foot, stance o scan.")
        p = self._check_clean(side)
        if frame == "scan":
            return p.mesh("solido", "original")
        self._ensure_placed()
        m = self.feet[side].solid_local
        if frame == "stance":
            m = self.placements[side].apply(m)
        return Mesh(m.vertices.copy(), m.faces.copy())

    def export_stl(self, side: str, fmt: str = "stl", frame: str = "foot") -> bytes:
        if frame == "scan":
            return self._check_clean(side).export("solido", fmt)
        return export_bytes(self.clean_solid(side, frame), fmt)

    def export_clean_stance(self, fmt: str = "stl") -> bytes:
        """Los dos sólidos limpios en un solo archivo, en el marco de la postura (x_mm, y_mm)."""
        return export_bytes(merge_meshes([self.clean_solid(s, "stance") for s in SIDES]), fmt)

    def frames_report(self) -> dict:
        """Definición de los marcos y matrices 4×4 por pie (en inglés: va en las exportaciones)."""
        for s in SIDES:
            self._check_clean(s)
        self._ensure_placed()
        feet = {}
        for s in SIDES:
            p, f = self.pipes[s], self.feet[s]
            M = FR.foot_transforms(p, f, self.placements[s])
            feet[EN_SIDE[s]] = {
                "source_file": p.name, "unit_scale_to_mm": float(p.unit_scale),
                "foot_length_mm": round(float(f.length), 2), "foot_width_mm": round(float(f.width), 2),
                "ground_tilt_deg": round(float(f.ground_tilt_deg), 3),
                "heel_centre_in_stance_mm": [round(float(v), 3) for v in self.placements[s].offset],
                "toe_out_deg": float(self.placements[s].angle_deg) * (1 if s == "izquierdo" else -1),
                **{k: np.round(v, 9).tolist() for k, v in M.items()},
            }
        res = None
        if self.result is not None:
            res = float(self.result["grid"]["res"])
        return {
            "units": "mm",
            "convention": "4x4 homogeneous, column vectors: p_dest = M @ [x, y, z, 1]",
            "frames": {
                "foot": "origin at the heel centre on the ground; +X right, +Y heel to toes, +Z up. "
                        "CSV x_local_mm, y_local_mm (unloaded_height_mm is Z of the skin).",
                "stance": "origin at the midpoint between both heel centres on the ground; same axes. "
                          "CSV x_mm, y_mm and PNG maps.",
                "scan": "original scanner file frame, in mm (raw files may be in other units: see unit_scale_to_mm).",
            },
            "resolution_mm": res,
            "feet": feet,
        }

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
                 "files": {s: self.pipes[s].name for s in SIDES},
                 "coordinate_frames": self.frames_report()}
        from .report_en import json_to_english
        return json_to_english(result_json(self.result, extra))

    def map_png(self, which: str = "bilateral", lang: str = "en") -> bytes:
        """Mapa en PNG. Las exportaciones van en inglés; la vista de la interfaz, en su idioma."""
        if self.result is None:
            raise BilateralError("Ejecute primero la simulación.")
        from .pressure_maps import render_map
        return render_map(self.result, which, lang="es" if lang == "es" else "en")

    def export_package(self) -> bytes:
        """ZIP con todo alineado: STL limpios (pie y postura), en carga, CSV, PNG, JSON y marcos."""
        if self.result is None:
            raise BilateralError("Ejecute primero la simulación.")
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
            z.writestr("README_coordinate_frames.md", FR.FRAMES_README)
            z.writestr("coordinate_frames.json", json.dumps(self.frames_report(), indent=1))
            for s in SIDES:
                e = EN_SIDE[s]
                z.writestr(f"foot_{e}_clean_foot_frame.stl", self.export_stl(s, "stl", "foot"))
                z.writestr(f"foot_{e}_clean_scan_frame.stl", self.export_stl(s, "stl", "scan"))
                z.writestr(f"pressure_map_{e}.png", self.map_png(s))
            z.writestr("feet_clean_stance_frame.stl", self.export_clean_stance())
            z.writestr("pressure_map_bilateral.png", self.map_png("bilateral"))
            z.writestr("bilateral_pressures.csv", self.export_csv())
            z.writestr("bilateral_results.json", self.export_json())
            if getattr(self, "_loaded", None):
                for s in SIDES:
                    z.writestr(f"loaded_foot_{EN_SIDE[s]}_stance_frame.stl", self.export_loaded(s))
        return buf.getvalue()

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

    def state(self) -> dict:
        return {
            "files": {s: self.pipes[s].name for s in SIDES},
            "processed": {s: self.process_reports.get(s) for s in SIDES},
            "placed": bool(self.placements),
            "simulated": self.result is not None,
            "side_check": getattr(self, "_side_check", {}),
            "soles": sorted(getattr(self, "soles", {}).keys()),
        }


__all__ = ["BilateralSession", "BilateralError", "PipelineError", "Placement"]
