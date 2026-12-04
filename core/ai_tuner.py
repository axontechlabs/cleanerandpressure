"""Revisión por IA: Claude mira el resultado, lo juzga y reajusta los parámetros para repetirlo.

Dos bucles independientes:

* ``tune_cut``: corte de plantilla de un pie. En cada ronda se envían a Claude las vistas del
  corte (``ai_views.render_cut_views``), la cobertura medida (``insole.coverage_report``) y los
  parámetros actuales con sus límites. Claude responde en JSON si el corte es correcto o qué
  parámetros cambiar; se vuelve a cortar y se repite. Nunca se aceptan valores fuera de los
  límites, y si un cambio empeora claramente la cobertura medida se deshace.
* ``tune_pressure``: simulación bilateral. Se envía el mapa de presión y las cifras por región y
  por dedo, junto con los rangos de referencia de la baropodometría estática; Claude propone
  parámetros del modelo (dedos, tejido, reparto lateral…) y se vuelve a simular.

En cada ronda la IA pone una **nota de 0 a 10** (con subnotas por zona) y el programa la combina con
su propia medida de cobertura. Se guarda el mejor estado: si las rondas se agotan o se detiene la
revisión sin que la IA dé el resultado por bueno, se recupera el de mejor nota, no el último. Cada
ronda se emite en directo (``emit``) con la imagen que ha visto la IA, para seguirla en la interfaz,
y se puede detener entre rondas (``should_stop``) quedándose con el mejor resultado.

En el corte, la IA juzga la superficie ya suavizada (la que se fabricará) y puede ajustar también
el suavizado, para quitar puntos y texturas del escaneo sin perder forma.

La IA solo elige parámetros dentro de rangos acotados: la geometría y la física las calcula
siempre el código. Todo queda registrado en el historial (qué vio, qué dijo, qué cambió).
"""
from __future__ import annotations

import base64
import copy
import io
import json

import numpy as np

from .ai_client import AIError, ClaudeClient
from .ai_views import render_cut_views
from .pipeline import TUNE_LIMITS, Pipeline, clamp_segment_params

CUT_LIMITS = {"contour_close": (0.0, 8.0), "contour_open": (0.0, 5.0), "contour_smooth": (0.0, 6.0),
              "contour_inset": (0.0, 5.0)}

SEG_DOC = {
    "max_angle": "º de pendiente hasta la que crece la planta (subir = conserva más arco y bordes; bajar si se cuela pared ajena)",
    "seed_angle": "º de pendiente de las caras semilla (bajar si una superficie inclinada ajena se toma por planta)",
    "crease_angle": "º de ángulo diedro que corta la continuidad (bajar si se cuela una lámina unida por un pliegue; subir si surcos reales parten la planta)",
    "layer_tol": "mm de separación entre capas superpuestas",
    "gap_tol": "mm: distancia máxima isla–planta para conservar una isla (dedos separados por un surco)",
    "join_dz": "mm: salto de altura máximo isla–planta (dedos levantados)",
    "bridge_gap": "mm: huecos entre regiones conservadas que se rellenan con caras reales",
    "min_island_area": "mm²: islas menores se descartan",
    "normal_radius": "mm: suavizado de normales antes de medir pendientes (subir con mucho ruido)",
    "heel_cup": "mm sobre el suelo: altura de la copa del talón",
    "medial_flange": "mm sobre el suelo: pestaña medial bajo el arco (0 = automática: altura del arco + 6)",
    "lateral_flange": "mm sobre el suelo: pared lateral del mediopié",
    "forefoot_wall": "mm sobre el suelo: borde del antepié",
    "toe_wall": "mm sobre el suelo: borde de los dedos",
    "wall_min": "mm: pared mínima por encima del borde de la planta en todo el contorno",
    "wall_max_angle": "º: pendiente máxima de pared que se acepta (más vertical no es representable)",
    "wall_max_reach": "mm: distancia máxima en planta de la pared a la planta",
}
SMOOTH_LIMITS = {"intensity": (0.3, 1.0), "texture_scale": (8.0, 40.0), "detail_protection": (0.0, 0.9),
                 "min_scale": (2.0, 8.0), "max_deviation": (0.5, 4.0),
                 "toe_fidelity": (0.85, 1.0), "toe_grain": (0.8, 2.0)}
SMOOTH_DOC = {
    "intensity": "0–1: nivel de alisado (subir si quedan puntos, granos o textura del escaneo)",
    "texture_scale": "mm: tamaño máximo de las irregularidades a eliminar (subir si quedan ondas o bultos amplios)",
    "detail_protection": "0–1: relieve localizado que se conserva (subir si se pierde forma real: arco, dedos)",
    "min_scale": "mm: todo detalle menor se elimina siempre",
    "max_deviation": "mm: desviación máxima respecto al escaneo (bajar si el alisado se come forma real)",
    "toe_fidelity": "0,85–1: fidelidad al escaneo en la zona de los dedos (1 = solo se quita el grano del sensor)",
    "toe_grain": "mm: en los dedos solo se elimina el detalle menor que esto; subir si se ven facetas, "
                 "no subir si se pierden comisuras",
}
CUT_DOC = {
    "contour_close": "mm: radio de cierre del contorno (une grietas entre dedos)",
    "contour_open": "mm: radio de apertura (elimina picos y lenguas finas del borde)",
    "contour_smooth": "mm: suavidad del trazado del contorno",
    "contour_inset": "mm: retranqueo del borde hacia dentro",
}

CUT_SYSTEM = """Eres un técnico experto en ortopedia y CAD de plantillas personalizadas, y en procesado de \
escaneos 3D de pies (sensores de profundidad tipo iPhone TrueDepth: ruido, huecos, calcetín, capas duplicadas).

Revisas el corte automático de UN escaneo de pie. El objetivo es la superficie que necesita una plantilla \
personalizada: TODA la planta (talón completo, arco/puente, antepié con las cabezas metatarsianas y los cinco \
dedos) más algo de pared: copa del talón, pestaña medial bajo el arco y pared lateral, hasta la línea de recorte \
indicada (alturas sobre el suelo). No debe incluir geometría ajena (suelo, cristal, fragmentos, pierna, empeine, \
capas duplicadas) ni perder anatomía real. Es preferible conservar una zona dudosa a perder planta.

Recibes una imagen con 5 paneles sobre fondo negro (marco anatómico: talón abajo, dedos arriba; medial a la derecha):
1) el escaneo visto desde el suelo en gris y lo conservado en color (verde planta, azul pared, amarillo dudoso);
2) la superficie resultante coloreada por altura sobre el suelo, con relieve sombreado (deja ver escalones, ondas, \
bultos o dientes en la superficie y en el borde), el contorno y las zonas;
3) perfil de altura frente a longitud: gris = escaneo, verde = borde medial del resultado, azul = borde lateral; \
las líneas discontinuas son la línea de recorte objetivo;
4) cortes transversales en talón, arco, antepié y dedos (gris = escaneo, color = resultado);
5) zoom de la zona de los dedos: el resultado con relieve sombreado y, en línea blanca discontinua, el contorno \
de lo que el escaneo tiene de planta, para comparar muescas, comisuras y la forma de cada dedo.
También recibes la cobertura medida por el programa (fracción de lo que el escaneo permite conservar en cada zona, \
milímetros que faltan por la punta o el talón, altura de pared alcanzada) y los parámetros actuales con sus límites.

El panel 2 muestra la superficie YA SUAVIZADA con los parámetros de suavizado actuales: es la que se \
fabricará. Los escaneos TrueDepth dejan puntos, granos y texturas: la superficie final debe quedar totalmente \
lisa SIN perder forma (arco, talón, dedos). Puedes ajustar también el suavizado (smooth).

ZONA DE LOS DEDOS — FIDELIDAD ANTE TODO. En los dedos el resultado debe ser fiel al escaneo: la misma \
profundidad de las comisuras (los surcos entre dedos), las mismas muescas del contorno entre los dedos y el \
mismo relieve de cada dedo, aunque el borde quede ondulado. El programa ya no cierra muescas, no rellena huecos \
(salvo poros de pocos mm²) y no alisa las comisuras en esa zona; la tabla «dedos» dice cuánta superficie se \
ha interpolado ahí y cuánto relieve se conserva. Un contorno de dedos «redondeado», una comisura rellenada o un \
dedo «mejorado» son ERRORES, no mejoras: nunca pidas cambios para alisar o redondear los dedos. Valora su \
fidelidad con la subnota «fidelidad_dedos».

FIEL A LOS PUNTOS MEDIDOS, NO A LOS TRIÁNGULOS. Fidelidad es pasar por los puntos que midió el escáner, no copiar \
las caras planas que los unen. Si el escaneo es de baja resolución («separacion_puntos_escaneo_mm» de 3 mm o más), \
sus triángulos dan un aspecto facetado («low poly»: caras planas, aristas marcadas, contorno poligonal) que NO es \
anatomía. El programa ya ciñe la superficie a los puntos medidos y la interpola de forma suave entre ellos. Si \
aun así ves facetas en el panel 2 o en el 5, es un defecto de SUPERFICIE: bájale la subnota «superficie» y corrígelo \
subiendo «toe_grain» (hasta 2 mm) sin perder las comisuras; no lo arregles redondeando el contorno ni rellenando.

Sé exigente: este corte se usa directamente para fabricar la plantilla, sin revisión humana. Responde "correcto" \
solo si no queda nada que mejorar (talón entero, arco, los cinco dedos, paredes a la altura objetivo, contorno \
limpio y suave, superficie lisa sin escalones, puntos ni bultos, nada ajeno). Si no, propone cambios CONCRETOS de \
parámetros (solo los de la lista, dentro de sus límites, pocos cada vez y razonados por lo que ves). No cambies lo \
que ya está bien.

Pon una nota de 0 a 10 al resultado actual (10 = listo para fabricar sin tocar nada; 8 = detalles menores; \
5 = problemas claros; menos de 3 = inservible) y una subnota de 0 a 10 por aspecto. Sé coherente entre rondas: \
la nota debe subir solo si el resultado mejora de verdad.

Responde SOLO con un objeto JSON, sin texto adicional:
{"veredicto": "correcto" | "ajustar",
 "nota": 0-10,
 "subnotas": {"talon": 0-10, "arco": 0-10, "antepie": 0-10, "dedos": 0-10, "paredes": 0-10, "contorno": 0-10, \
"superficie": 0-10, "limpieza": 0-10, "fidelidad_dedos": 0-10},
 "diagnostico": "frase breve de lo que ves",
 "problemas": ["…"],
 "cambios": {"segment": {"parametro": valor, …}, "cut": {"parametro": valor, …}, "smooth": {"parametro": valor, …}},
 "confianza": 0.0-1.0}"""

PRESSURE_SYSTEM = """Eres un experto en biomecánica del pie y baropodometría (plataformas de presión en \
bipedestación estática). Revisas una SIMULACIÓN de presión plantar bilateral obtenida a partir de dos escaneos 3D \
sin carga y un modelo físico (tejido blando no lineal por regiones, arco que desciende, cinco dedos articulados \
que giran en su articulación metatarsofalángica hasta apoyar y se aprietan con el momento flexor).

Referencias de bipedestación estática en adultos sanos (orientativas):
- reparto del pie: retropié ~55–66 %, antepié (metatarsos + dedos) ~33–45 %, mediopié bajo (~5–15 %), unido el \
talón con el antepié por una banda lateral del mediopié; huella normal: índice del arco 0,21–0,26;
- los cinco dedos suelen tocar el suelo y verse como manchas separadas (pulpejos), no como una franja continua;
- presión en los dedos respecto a la máxima del pie: hallux ~20–26 %, 2.º dedo ~18–24 %, dedos 3.º–5.º ~13–16 %;
- presión máxima del pie en estática típicamente del orden de 100–200 kPa, en el talón o en las cabezas \
metatarsianas; reparto izquierdo/derecho ~50/50.
Los valores exactos dependen del sensor y de la persona: busca un mapa plausible, no forzar números.

Recibes la imagen del mapa bilateral (escala común en kPa), las cifras por región y por dedo, los avisos del \
modelo y los parámetros ajustables con sus límites. Decide si el mapa es realista; si no, propone cambios \
CONCRETOS (solo parámetros de la lista, dentro de sus límites, pocos cada vez, explicando la razón física). \
Responde "correcto" solo si el mapa es plausible en todo (reparto, dedos, banda lateral, picos).

Pon una nota de 0 a 10 al mapa actual (10 = indistinguible de una baropodometría real plausible; 8 = detalles \
menores; 5 = problemas claros; menos de 3 = inverosímil) y una subnota de 0 a 10 por aspecto. Sé coherente entre \
rondas: la nota debe subir solo si el mapa mejora de verdad.

Responde SOLO con un objeto JSON, sin texto adicional:
{"veredicto": "correcto" | "ajustar",
 "nota": 0-10,
 "subnotas": {"reparto": 0-10, "talon": 0-10, "mediopie": 0-10, "antepie": 0-10, "dedos": 0-10, "picos": 0-10, \
"simetria": 0-10},
 "diagnostico": "frase breve",
 "problemas": ["…"],
 "cambios": {"simulacion": {"parametro": valor, …}, "tejido": {"region": {"e0": v, "thickness": v, "beta": v}}},
 "confianza": 0.0-1.0}"""

SIM_LIMITS = {
    "toe_flexor": (100.0, 2000.0), "toe_definition": (0.0, 1.5), "toe_pulp_lift": (0.0, 5.0),
    "toe_spread": (0.5, 5.0), "spread": (1.5, 8.0), "nonlinearity_scale": (0.5, 2.0),
    "toe_max_flexion": (10.0, 80.0), "arch_drop": (0.0, 15.0), "load_point": (0.25, 0.45),
}
SIM_DOC = {
    "toe_flexor": "N·mm por pie (con medio peso): momento flexor de los dedos; más = más carga en los dedos",
    "toe_definition": "0–1,5: relieve redondeado de cada dedo; más = pulpejos más separados y concentrados",
    "toe_pulp_lift": "mm: elevación de la falange proximal; más = el dedo apoya solo con el pulpejo distal",
    "toe_spread": "mm: reparto lateral del tejido en los dedos; más = manchas de los dedos más difusas y menos picudas",
    "spread": "mm: reparto lateral del tejido en la planta",
    "nonlinearity_scale": "factor sobre la rigidización del tejido; más = picos más altos y zonas de contacto más pequeñas",
    "toe_max_flexion": "º: giro máximo de un dedo hasta apoyar",
    "arch_drop": "mm: descenso del arco con medio peso (null = según la longitud del pie)",
    "load_point": "fracción de la longitud desde el talón donde cae la línea de carga (más = más carga delante)",
}
TISSUE_LIMITS = {"e0": (10.0, 120.0), "thickness": (3.0, 30.0), "beta": (1.0, 15.0)}


def _clamp(d: dict, limits: dict) -> dict:
    out = {}
    for k, v in (d or {}).items():
        if k not in limits:
            continue
        if v is None:
            if k == "arch_drop":
                out[k] = None
            continue
        try:
            out[k] = float(np.clip(float(v), *limits[k]))
        except (TypeError, ValueError):
            continue
    return out


def _param_table(current: dict, limits: dict, doc: dict) -> str:
    rows = []
    for k, (lo, hi) in limits.items():
        rows.append(f"- {k} = {current.get(k)!r}  [{lo:g} … {hi:g}]  {doc.get(k, '')}")
    return "\n".join(rows)


def _jdump(o) -> str:
    def clean(x):
        if isinstance(x, dict):
            return {str(k): clean(v) for k, v in x.items()}
        if isinstance(x, (list, tuple)):
            return [clean(v) for v in x]
        if isinstance(x, np.ndarray):
            return clean(x.tolist())
        if isinstance(x, (np.floating, float)):
            return round(float(x), 3) if np.isfinite(float(x)) else None
        if isinstance(x, np.integer):
            return int(x)
        if isinstance(x, np.bool_):
            return bool(x)
        return x
    return json.dumps(clean(o), ensure_ascii=False)


LANG_NOTE = {"es": "Escribe «diagnostico» y «problemas» en español.",
             "en": "Write «diagnostico» and «problemas» in English (keep the JSON keys as they are)."}
TARGET_GRADE = 9.0              # nota a partir de la cual la interfaz muestra el resultado como «listo»


def _grade(v):
    try:
        g = float(v)
    except (TypeError, ValueError):
        return None
    return float(np.clip(g, 0.0, 10.0)) if np.isfinite(g) else None


def _subscores(d) -> dict:
    out = {}
    for k, v in (d or {}).items() if isinstance(d, dict) else []:
        g = _grade(v)
        if g is not None:
            out[str(k)] = round(g, 1)
    return out


def cut_grade(ai_grade, coverage_score, toe_interpolated_mm2: float = 0.0) -> float:
    """Nota combinada 0–10: la de la IA (70 %) y la cobertura medida por el programa (30 %).

    Se resta hasta 1,5 puntos por superficie interpolada (no medida) en la zona de los dedos.
    """
    cov = None if coverage_score is None else 10.0 * float(np.clip(coverage_score, 0.0, 1.0))
    if ai_grade is None:
        g = cov if cov is not None else 0.0
    else:
        g = 0.7 * ai_grade + 0.3 * cov if cov is not None else ai_grade
    g -= min(1.5, max(float(toe_interpolated_mm2 or 0.0) - 10.0, 0.0) / 30.0)
    return round(float(np.clip(g, 0.0, 10.0)), 2)


def toe_report(pipe: Pipeline) -> dict:
    """Lo que el programa mide en la zona de los dedos (para la IA y para el informe)."""
    out = {}
    rc = (pipe.reports.get("recortado") or {}).get("dedos") or {}
    sm = (pipe.reports.get("suavizado") or {}).get("dedos") or {}
    if rc:
        out["superficie_interpolada_mm2"] = round(float(rc.get("interpolated_area", 0.0)), 1)
        out["poros_rellenados_con_escaneo_mm2"] = round(float(rc.get("from_scan_context_area", 0.0)), 1)
        out["muescas_no_cerradas_mm2"] = round(float(rc.get("invented_area_avoided", 0.0)), 1)
    if sm:
        out["relieve_conservado_pct"] = sm.get("relief_retained_pct")
        out["relieve_que_quedaria_sin_proteccion_pct"] = sm.get("relief_retained_without_protection_pct")
        out["desviacion_p95_mm"] = round(float(sm.get("deviation_from_scan_p95_mm", 0.0)), 3)
        out["picos_aislados_quitados"] = sm.get("spikes_removed")
        out["separacion_puntos_escaneo_mm"] = sm.get("scan_point_spacing_mm")
        out["superficie_entre_puntos_medidos_pct"] = sm.get("between_scan_points_pct")
        out["desviacion_en_puntos_medidos_p95_mm"] = sm.get("deviation_at_scan_points_p95_mm")
    return out


def _thumb(png: bytes, width: int = 1600) -> str:
    """Miniatura (data URL) de la imagen que ha visto la IA, para mostrarla en directo."""
    try:
        from PIL import Image
        im = Image.open(io.BytesIO(png))
        if im.width > width:
            im = im.resize((width, max(1, round(im.height * width / im.width))), Image.LANCZOS)
        buf = io.BytesIO()
        im.convert("RGB").save(buf, format="JPEG", quality=82)
        return "data:image/jpeg;base64," + base64.b64encode(buf.getvalue()).decode("ascii")
    except Exception:  # noqa: BLE001 - sin miniatura no se pierde nada
        return ""


def _emit(emit, ev: dict):
    if emit:
        try:
            emit(ev)
        except Exception:  # noqa: BLE001 - la vista en directo nunca interrumpe el cálculo
            pass


def _stop(should_stop) -> bool:
    try:
        return bool(should_stop and should_stop())
    except Exception:  # noqa: BLE001
        return False


def smooth_defaults(smooth: dict | None = None) -> dict:
    from .smoothing import SmoothParams
    base = SmoothParams.from_dict(smooth)
    return {k: float(getattr(base, k)) for k in SMOOTH_LIMITS}


# ============================================================================ corte
def cut_snapshot(pipe: Pipeline) -> dict:
    seg = pipe.reports.get("segmentacion") or {}
    rec = pipe.reports.get("recortado") or {}
    return {"segment": {k: v for k, v in (seg.get("params") or {}).items() if k in TUNE_LIMITS or k == "mode"},
            "cut": {k: v for k, v in (rec.get("params") or {}).items() if k in CUT_LIMITS},
            "coverage": rec.get("cobertura") or {}}


def cut_views_png(pipe: Pipeline, title: str = "") -> bytes:
    seg = pipe.reports["segmentacion"]
    ins = seg.get("insole")
    if not ins:
        raise AIError("La revisión por IA necesita el corte en modo «plantilla».")
    surf = pipe.stages.get("suavizado") or pipe.stages.get("recortado")
    return render_cut_views(pipe.work_c, pipe.labels, surf, ins["frame"], ins["targets"], title=title,
                            reason=pipe.reason)


def tune_cut(pipe: Pipeline, client: ClaudeClient, rounds: int = 3, planes=None, log=None,
             finish: bool = True, smooth: dict | None = None, emit=None, should_stop=None,
             label: str = "", lang: str = "es") -> dict:
    """Bucle de revisión del corte por IA, con nota por ronda y recuperación del mejor estado.

    Si ``finish``, termina con suavizado, sólido y validación. ``emit(evento)`` recibe cada ronda en
    directo (con la imagen que vio la IA); ``should_stop()`` permite detenerlo entre rondas.
    """
    if "recortado" not in pipe.stages:
        pipe.autotune_cut({}, None, planes)
    snap = cut_snapshot(pipe)
    seg, cut = dict(snap["segment"]), dict(snap["cut"])
    seg.setdefault("mode", "plantilla")
    sm = {**smooth_defaults(smooth), **_clamp(smooth or {}, SMOOTH_LIMITS)}
    best_cov = snap["coverage"].get("score", 0.0)
    history: list[dict] = []
    best = None                    # (nota, seg, cut, smooth, ronda)
    approved = False
    for r in range(max(int(rounds), 1)):
        if _stop(should_stop):
            break
        pipe.smooth(sm)                            # la IA juzga la superficie final, ya suavizada
        cov = pipe.reports["recortado"].get("cobertura") or {}
        png = cut_views_png(pipe, title=f"{pipe.name or 'escaneo'} · ronda {r + 1}")
        img = _thumb(png)
        _emit(emit, {"type": "thinking", "stage": "cut", "label": label, "round": r + 1, "rounds": rounds,
                     "image": img})
        toes = toe_report(pipe)
        text = (f"Escaneo: {pipe.name}. Ronda {r + 1} de {rounds}.\n\n"
                f"Cobertura medida por el programa:\n{_jdump(cov)}\n\n"
                f"Zona de los dedos (dedos):\n{_jdump(toes)}\n\n"
                f"Marco anatómico y línea de recorte objetivo:\n"
                f"{_jdump({k: v for k, v in pipe.reports['segmentacion']['insole'].items() if k != 'frame'})}\n"
                f"Altura del arco medida: {pipe.reports['segmentacion']['insole']['frame'].get('arch_height_mm', 0):.1f} mm; "
                f"longitud del pie: {pipe.reports['segmentacion']['insole']['frame'].get('length_mm', 0):.0f} mm.\n\n"
                f"Parámetros de segmentación (segment):\n{_param_table(seg, TUNE_LIMITS, SEG_DOC)}\n\n"
                f"Parámetros de contorno (cut):\n{_param_table(cut, CUT_LIMITS, CUT_DOC)}\n\n"
                f"Parámetros de suavizado (smooth):\n{_param_table(sm, SMOOTH_LIMITS, SMOOTH_DOC)}\n\n"
                + (f"Rondas anteriores (con su nota):\n{_jdump(_brief(history))}\n\n" if history else "")
                + f"{LANG_NOTE.get(lang, LANG_NOTE['es'])} Devuelve el JSON.")
        resp = client.ask_json(CUT_SYSTEM, text, [png])
        ch = resp.get("cambios") or {}
        new_seg = {**seg, **clamp_segment_params(ch.get("segment") or {})}
        new_cut = {**cut, **_clamp(ch.get("cut") or {}, CUT_LIMITS)}
        new_sm = {**sm, **_clamp(ch.get("smooth") or {}, SMOOTH_LIMITS)}
        ai_grade = _grade(resp.get("nota"))
        grade = cut_grade(ai_grade, cov.get("score"), toes.get("superficie_interpolada_mm2", 0.0))
        entry = {"round": r + 1, "source": "ia", "verdict": resp.get("veredicto"),
                 "diagnosis": resp.get("diagnostico"), "problems": resp.get("problemas") or [],
                 "confidence": resp.get("confianza"), "score_before": cov.get("score"),
                 "grade": grade, "ai_grade": ai_grade, "subscores": _subscores(resp.get("subnotas")),
                 "toes": toes,
                 "changes": {"segment": {k: v for k, v in new_seg.items() if seg.get(k) != v},
                             "cut": {k: v for k, v in new_cut.items() if cut.get(k) != v},
                             "smooth": {k: v for k, v in new_sm.items() if sm.get(k) != v}}}
        history.append(entry)
        if log:
            log(entry)
        if best is None or grade >= best[0]:
            best = (grade, dict(seg), dict(cut), dict(sm), r + 1)
        no_changes = not any(entry["changes"].values())
        approved = resp.get("veredicto") == "correcto"
        last = approved or no_changes or r == max(int(rounds), 1) - 1 or _stop(should_stop)
        _emit(emit, {"type": "round", "stage": "cut", "label": label, "rounds": rounds, "image": img,
                     "best_round": best[4], "best_grade": best[0], **entry})
        if last:
            break
        prev = (dict(seg), dict(cut), dict(sm))
        seg, cut, sm = new_seg, new_cut, new_sm
        cov2 = pipe.run_cut(seg, cut, planes)
        entry["score_after"] = cov2.get("score")
        # salvaguarda: un cambio que empeora claramente la cobertura medida se deshace
        if cov2.get("score", 0) < best_cov - 0.04:
            entry["reverted"] = True
            seg, cut, _ = prev
            pipe.run_cut(seg, cut, planes)
            _emit(emit, {"type": "reverted", "stage": "cut", "label": label, "round": r + 1})
        else:
            best_cov = max(best_cov, cov2.get("score", 0))
    # Si la IA no ha dado por bueno el último estado, se recupera el de mejor nota.
    restored = None
    if best is not None and not approved and (best[1], best[2], best[3]) != (seg, cut, sm):
        seg, cut, sm = dict(best[1]), dict(best[2]), dict(best[3])
        pipe.run_cut(seg, cut, planes)
        restored = best[4]
        _emit(emit, {"type": "restore_best", "stage": "cut", "label": label, "round": best[4], "grade": best[0]})
    final_grade = (history[-1]["grade"] if history and restored is None else (best[0] if best else None))
    out = {"history": history, "final_params": {"segment": seg, "cut": cut, "smooth": sm},
           "coverage": pipe.reports["recortado"].get("cobertura"), "usage": dict(client.usage),
           "model": client.model, "grade": final_grade, "approved": approved, "restored_round": restored,
           "stopped": _stop(should_stop)}
    pipe.tuning = list(pipe.tuning) + history
    pipe.reports["recortado"]["ia"] = out
    pipe.smooth(sm)
    if finish:
        pipe.solid()
        out["validacion"] = pipe.validate()
    _emit(emit, {"type": "done", "stage": "cut", "label": label, "grade": final_grade, "approved": approved})
    return out


def _brief(history: list[dict]) -> list[dict]:
    keep = ("round", "verdict", "grade", "ai_grade", "diagnosis", "problems", "changes", "reverted")
    return [{k: h[k] for k in keep if k in h} for h in history]


DEFAULT_ROUNDS = 6


def require_client(model: str | None = None) -> ClaudeClient:
    """Cliente para el proceso por defecto: sin clave no se procesa (la IA forma parte del proceso)."""
    from .ai_client import get_api_key
    if not get_api_key():
        raise AIError("La revisión por IA forma parte del proceso y no hay clave de la API de Claude. "
                      "Introdúzcala en «Revisión por IA» (o defina ANTHROPIC_API_KEY). Para probar sin IA, "
                      "marque «Sin IA».")
    return ClaudeClient(model=model)


def auto_with_ai(pipe: Pipeline, client: ClaudeClient, params: dict | None = None,
                 rounds: int = DEFAULT_ROUNDS, log=None, emit=None, should_stop=None, label: str = "",
                 lang: str = "es") -> dict:
    """Proceso completo de un pie con la IA dentro: corte por reglas → revisión por IA hasta que lo
    da por bueno (o se agotan las rondas) → suavizado → sólido → validación."""
    params = params or {}
    out = {}
    if "analisis" not in pipe.reports:
        out["analisis"] = pipe.analyze()
    seg = dict(params.get("segment") or {})
    seg.setdefault("mode", "plantilla")
    if seg["mode"] != "plantilla":
        raise AIError("La revisión por IA del corte necesita el tipo de corte «plantilla».")
    _emit(emit, {"type": "stage", "label": label, "text": "corte automático por reglas"})
    pipe.autotune_cut(seg, params.get("cut"), params.get("planes"))
    ia = tune_cut(pipe, client, rounds=rounds, planes=params.get("planes"), log=log, finish=False,
                  smooth=params.get("smooth"), emit=emit, should_stop=should_stop, label=label, lang=lang)
    out["segmentacion"] = pipe.reports["segmentacion"]
    out["segmentado"] = pipe.reports["segmentado"]
    out["recortado"] = pipe.reports["recortado"]
    _emit(emit, {"type": "stage", "label": label, "text": "suavizado, sólido y validación"})
    out["suavizado"] = pipe.smooth({**(params.get("smooth") or {}), **ia["final_params"]["smooth"]})
    out["solido"] = pipe.solid(params.get("solid"))
    out["validacion"] = pipe.validate()
    out["ia"] = ia
    return out


# ============================================================================ presión
def pressure_summary(rep: dict) -> dict:
    feet = {}
    for s, f in rep["feet"].items():
        feet[s] = {
            "peso_%": f["pct_body"], "pico_kPa": f["peak_kPa"], "area_contacto_cm2": f["contact_area_cm2"],
            "retropie_%": f["rearfoot_pct"], "mediopie_%": f["midfoot_pct"], "antepie_metatarsos_%": f["forefoot_pct"],
            "dedos_%": f["toes_pct"], "indice_arco": f["arch_index"], "huella_continua": f["footprint_continuous"],
            "banda_mediopie_min_mm": f["midfoot_band_min_width_mm"], "dedos_en_contacto": f["toes_in_contact"],
            "regiones": {r["key"]: {"%pie": r["pct_foot"], "pico_kPa": r["peak_kPa"], "area_cm2": r["contact_area_cm2"]}
                         for r in f["regions"]},
            "dedos": [{"dedo": t["name"], "pico_kPa": t["peak_kPa"], "pico_%_del_max": 100 * t["peak_kPa"] / max(f["peak_kPa"], 1e-9),
                       "fuerza_N": t["force_N"], "area_cm2": t["contact_area_cm2"], "toca": t["touches"],
                       "giro_asentamiento_deg": t["rest_deg"]} for t in f["toes"]],
            "deformacion_max_tejido_%": f["region_strain_pct"],
        }
    return {"global": {k: rep["global"][k] for k in ("mass_kg", "split_left_pct", "split_right_pct", "peak_kPa",
                                                     "contact_area_cm2")},
            "pies": feet, "avisos": rep.get("warnings", [])}


def tune_pressure(session, client: ClaudeClient, rounds: int = 3, sim: dict | None = None,
                  stance: dict | None = None, log=None, emit=None, should_stop=None, lang: str = "es") -> dict:
    """Bucle de revisión del mapa de presión por IA (sesión bilateral), con nota y mejor estado."""
    sim = copy.deepcopy(sim or {})
    if session.result is None:
        session.simulate(sim, stance)
    history: list[dict] = []
    best = None                    # (nota, sim, ronda)
    approved = False
    for r in range(max(int(rounds), 1)):
        if _stop(should_stop):
            break
        rep = session.report()
        png = session.map_png("bilateral")
        img = _thumb(png)
        _emit(emit, {"type": "thinking", "stage": "pressure", "label": "", "round": r + 1, "rounds": rounds,
                     "image": img})
        cur = {**{k: rep["params"].get(k) for k in SIM_LIMITS}, **{k: v for k, v in sim.items() if k in SIM_LIMITS}}
        tissue = rep.get("tissue", {}).get("izquierdo", {})
        text = (f"Ronda {r + 1} de {rounds}.\n\nResultados de la simulación:\n{_jdump(pressure_summary(rep))}\n\n"
                f"Parámetros ajustables (simulacion):\n{_param_table(cur, SIM_LIMITS, SIM_DOC)}\n\n"
                f"Tejido por región (tejido: e0 kPa [{TISSUE_LIMITS['e0'][0]:g}…{TISSUE_LIMITS['e0'][1]:g}], "
                f"thickness mm [{TISSUE_LIMITS['thickness'][0]:g}…{TISSUE_LIMITS['thickness'][1]:g}], "
                f"beta [{TISSUE_LIMITS['beta'][0]:g}…{TISSUE_LIMITS['beta'][1]:g}]); se aplica a los dos pies:\n"
                f"{_jdump(tissue)}\n\n"
                + (f"Rondas anteriores (con su nota):\n{_jdump(_brief(history))}\n\n" if history else "")
                + f"{LANG_NOTE.get(lang, LANG_NOTE['es'])} Devuelve el JSON.")
        resp = client.ask_json(PRESSURE_SYSTEM, text, [png])
        ch = resp.get("cambios") or {}
        new_sim = _clamp(ch.get("simulacion") or {}, SIM_LIMITS)
        tch = {}
        for reg, vals in (ch.get("tejido") or {}).items():
            if reg in tissue and isinstance(vals, dict):
                c = _clamp(vals, TISSUE_LIMITS)
                if c:
                    tch[reg] = c
        grade = _grade(resp.get("nota"))
        entry = {"round": r + 1, "source": "ia", "verdict": resp.get("veredicto"),
                 "diagnosis": resp.get("diagnostico"), "problems": resp.get("problemas") or [],
                 "confidence": resp.get("confianza"), "grade": grade, "ai_grade": grade,
                 "subscores": _subscores(resp.get("subnotas")),
                 "changes": {"simulacion": {k: v for k, v in new_sim.items() if cur.get(k) != v}, "tejido": tch}}
        history.append(entry)
        if log:
            log(entry)
        g = grade if grade is not None else -1.0
        if best is None or g >= best[0]:
            best = (g, copy.deepcopy(sim), r + 1)
        approved = resp.get("veredicto") == "correcto"
        last = approved or (not entry["changes"]["simulacion"] and not tch) or r == max(int(rounds), 1) - 1 \
            or _stop(should_stop)
        _emit(emit, {"type": "round", "stage": "pressure", "label": "", "rounds": rounds, "image": img,
                     "best_round": best[2], "best_grade": best[0] if best[0] >= 0 else None, **entry})
        if last:
            break
        sim.update(new_sim)
        if tch:
            t = sim.setdefault("tissue", {})
            for side in ("izquierdo", "derecho"):
                ts = t.setdefault(side, {})
                for reg, vals in tch.items():
                    ts.setdefault(reg, {}).update(vals)
        _emit(emit, {"type": "stage", "label": "", "text": "nueva simulación con los cambios"})
        session.simulate(sim, None)
    restored = None
    if best is not None and not approved and best[0] >= 0 and best[1] != sim:
        sim = copy.deepcopy(best[1])
        session.simulate(sim, None)
        restored = best[2]
        _emit(emit, {"type": "restore_best", "stage": "pressure", "label": "", "round": best[2], "grade": best[0]})
    final_grade = history[-1]["grade"] if history and restored is None else (best[0] if best and best[0] >= 0 else None)
    out = {"history": history, "final_params": sim, "usage": dict(client.usage), "model": client.model,
           "grade": final_grade, "approved": approved, "restored_round": restored, "stopped": _stop(should_stop)}
    if session.result is not None:
        session.result["ia"] = out
    _emit(emit, {"type": "done", "stage": "pressure", "label": "", "grade": final_grade, "approved": approved})
    return out
