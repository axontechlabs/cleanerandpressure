"""API del modo bilateral (dos pies). Independiente de la sesión de un pie de ``server.py``."""
from __future__ import annotations

import threading
import traceback

import numpy as np
from starlette.concurrency import run_in_threadpool
from starlette.requests import Request
from starlette.responses import FileResponse, Response
from starlette.routing import Route

from core import synthetic
from core import ai_client
from core.ai_client import AIError
from core.bilateral import SIDES, BilateralError

EN_NAME = {"izquierdo": "left", "derecho": "right", "bilateral": "bilateral", "ambos": "both"}
from core.bilateral_session import BilateralSession
from core.mesh_io import stl_bytes
from core.pipeline import PipelineError
from core.sole import LAYERS as SOLE_LAYERS, SoleError
from core.sole_fea import FEAError


def make_routes(static_dir, workspace, json_response, body_json):
    session = BilateralSession(workspace)
    lock = threading.Lock()

    async def run(fn, *a, **k):
        def locked():
            with lock:
                return fn(*a, **k)
        try:
            return await run_in_threadpool(locked), None
        except (BilateralError, PipelineError, AIError, SoleError, FEAError) as e:
            return None, json_response({"error": str(e)}, 400)
        except Exception as e:  # noqa: BLE001
            traceback.print_exc()
            return None, json_response({"error": f"Error interno: {type(e).__name__}: {e}"}, 500)

    def with_state(rep):
        return {"report": rep, "state": session.state()}

    async def page(request: Request):
        from app.server import html_page
        return html_page(static_dir / "bilateral.html")

    async def upload(request: Request):
        side = request.path_params["side"]
        data = await request.body()
        name = request.query_params.get("name", f"pie_{side}.stl")
        res, err = await run(session.load, side, data, name)
        return err or json_response(with_state(res))

    async def sample(request: Request):
        def do():
            left, right = synthetic.make_foot_pair()
            session.load("izquierdo", stl_bytes(left), "sintetico_izquierdo.stl")
            session.load("derecho", stl_bytes(right), "sintetico_derecho_arco_alto.stl")
            return {}
        res, err = await run(do)
        return err or json_response(with_state(res))

    async def swap(request: Request):
        res, err = await run(session.swap)
        return err or json_response(with_state({}))

    def _client(body):
        """La IA forma parte del proceso salvo que se pida expresamente «sin IA»."""
        if body.get("sin_ia"):
            return None
        from core.ai_tuner import require_client
        return require_client(body.get("model") or None)

    async def process(request: Request):
        body = await body_json(request)

        def do():
            return session.process(body.get("params"), _client(body), int(body.get("rounds", 6)))
        res, err = await run(do)
        return err or json_response(with_state(res))

    async def place(request: Request):
        body = await body_json(request)
        res, err = await run(session.place, body.get("stance"))
        return err or json_response(with_state(res))

    async def simulate(request: Request):
        body = await body_json(request)

        def do():
            client = _client(body)
            rep = session.simulate(body.get("sim"), body.get("stance"))
            if client is None:
                return rep
            from core.ai_tuner import tune_pressure
            ia = tune_pressure(session, client, rounds=int(body.get("rounds", 6)), sim=body.get("sim"))
            return {**session.report(), "ia": ia}
        res, err = await run(do)
        return err or json_response(with_state(res))

    async def state(request: Request):
        return json_response({"state": session.state(), "report": session.report(),
                              "placement": session.placement_report()})

    async def mesh(request: Request):
        side = request.path_params["side"]
        if side not in SIDES:
            return json_response({"error": "Lado desconocido."}, 404)

        def do():
            m, n_sole = session.positioned(side)
            head = np.array([m.n_vertices, m.n_faces, n_sole], dtype="<u4").tobytes()
            return head + m.vertices.astype("<f4").tobytes() + m.faces.astype("<u4").tobytes()
        res, err = await run(do)
        return err or Response(res, media_type="application/octet-stream", headers={"Cache-Control": "no-store"})

    async def face_pressure(request: Request):
        side = request.path_params["side"]
        res, err = await run(lambda: session.face_pressures(side).astype("<f4").tobytes())
        return err or Response(res, media_type="application/octet-stream", headers={"Cache-Control": "no-store"})

    async def png(request: Request):
        which = request.path_params["which"]
        if which not in ("bilateral",) + SIDES:
            return json_response({"error": "Mapa desconocido."}, 404)
        res, err = await run(session.map_png, which)
        if err:
            return err
        headers = {"Cache-Control": "no-store"}
        if request.query_params.get("download"):
            headers["Content-Disposition"] = f'attachment; filename="pressure_map_{EN_NAME[which]}.png"'
        return Response(res, media_type="image/png", headers=headers)

    async def export(request: Request):
        what = request.path_params["what"]
        fmt = request.query_params.get("fmt", "stl")
        if what in SIDES:
            if fmt not in ("stl", "obj", "ply"):
                return json_response({"error": "Formato no admitido."}, 400)
            res, err = await run(session.export_stl, what, fmt)
            fname, mt = f"foot_{EN_NAME[what]}_clean.{fmt}", "application/octet-stream"
        elif what.startswith("loaded_") and what[7:] in SIDES + ("ambos",):
            if fmt not in ("stl", "obj", "ply"):
                return json_response({"error": "Formato no admitido."}, 400)
            res, err = await run(session.export_loaded, what[7:], fmt)
            fname, mt = f"loaded_foot_{EN_NAME[what[7:]]}.{fmt}", "application/octet-stream"
        elif what == "csv":
            res, err = await run(session.export_csv)
            fname, mt = "bilateral_pressures.csv", "text/csv"
        elif what == "json":
            res, err = await run(session.export_json)
            fname, mt = "bilateral_results.json", "application/json"
        else:
            return json_response({"error": "Exportación desconocida."}, 404)
        return err or Response(res, media_type=mt, headers={"Content-Disposition": f'attachment; filename="{fname}"'})

    async def ai_cut(request: Request):
        """Revisión por IA del corte de cada pie (y nueva validación)."""
        body = await body_json(request)

        def do():
            from core.ai_tuner import tune_cut
            client = ai_client.ClaudeClient(model=body.get("model") or None)
            out = {}
            for s in SIDES:
                p = session.pipes[s]
                if p.work is None:
                    raise BilateralError(f"Falta el escaneo del pie {s}.")
                if "recortado" not in p.stages:
                    p.analyze()
                    p.autotune_cut()
                out[s] = tune_cut(p, client, rounds=int(body.get("rounds", 3)))
                v = out[s]["validacion"]
                session.process_reports[s] = {**session.process_reports.get(s, {}), "file": p.name,
                                              "valid": bool(v["valid"]),
                                              "failed_checks": [c["name"] for c in v["checks"] if not c["ok"]]}
            session.reset_results()
            return out
        res, err = await run(do)
        return err or json_response(with_state(res))

    async def ai_pressure(request: Request):
        """Revisión por IA del mapa de presión: reajusta el modelo y vuelve a simular."""
        body = await body_json(request)

        def do():
            from core.ai_tuner import tune_pressure
            client = ai_client.ClaudeClient(model=body.get("model") or None)
            out = tune_pressure(session, client, rounds=int(body.get("rounds", 3)), sim=body.get("sim"),
                                stance=body.get("stance"))
            return {"ia": out, **session.report()}
        res, err = await run(do)
        return err or json_response(with_state(res))

    # ---------------------------------------------------------------- suela paramétrica
    async def sole_generate(request: Request):
        body = await body_json(request)
        size = body.get("size_eu")
        if size in (None, ""):
            return json_response({"error": "Indique la talla de calzado (EU) que suele usar la persona."}, 400)
        sides = [s for s in (body.get("sides") or list(SIDES)) if s in SIDES] or list(SIDES)
        res, err = await run(session.generate_soles, float(size), sides, body.get("params") or {},
                             body.get("foot_source") or "auto")
        return err or json_response(with_state(res))

    async def sole_page(request: Request):
        from app.server import html_page
        return html_page(static_dir / "suela.html")

    async def sole_state(request: Request):
        res, err = await run(session.sole_state)
        return err or json_response(with_state(res))

    async def sole_csv(request: Request):
        data = await request.body()
        res, err = await run(session.load_sole_csv, data)
        return err or json_response(with_state(res))

    async def sole_mesh(request: Request):
        side, layer = request.path_params["side"], request.path_params["layer"]
        if side not in SIDES or layer not in SOLE_LAYERS + ("imprimible",):
            return json_response({"error": "Malla desconocida."}, 404)

        def do():
            r = session.sole(side)
            m = r.layers[layer] if layer in SOLE_LAYERS else r.preview
            head = np.array([m.n_vertices, m.n_faces, 0], dtype="<u4").tobytes()
            return head + m.vertices.astype("<f4").tobytes() + m.faces.astype("<u4").tobytes()
        res, err = await run(do)
        return err or Response(res, media_type="application/octet-stream", headers={"Cache-Control": "no-store"})

    async def sole_export(request: Request):
        side, what = request.path_params["side"], request.path_params["what"]
        fmt = request.query_params.get("fmt", "stl")
        if what == "zip":
            if side not in SIDES + ("ambos",):
                return json_response({"error": "Exportación desconocida."}, 404)
            res, err = await run(session.export_sole_zip, side)
            return err or Response(res, media_type="application/zip", headers={
                "Content-Disposition": f'attachment; filename="sole_{EN_NAME[side]}.zip"'})
        if side not in SIDES or fmt not in ("stl", "obj", "ply"):
            return json_response({"error": "Exportación desconocida."}, 404)
        from core.sole import LAYER_EN
        res, err = await run(session.export_sole, side, what, fmt)
        if err:
            return err
        sn = EN_NAME[side]
        if what == "design":
            return Response(res, media_type="image/png", headers={"Cache-Control": "no-store", **(
                {"Content-Disposition": f'attachment; filename="sole_{sn}_design.png"'} if request.query_params.get("download") else {})})
        if what == "json":
            fname, mt = f"sole_{sn}_report.json", "application/json"
        else:
            fname, mt = f"sole_{sn}_{'printable' if what == 'printable' else LAYER_EN.get(what, what)}.{fmt}", "application/octet-stream"
        return Response(res, media_type=mt, headers={"Content-Disposition": f'attachment; filename="{fname}"'})

    # ---------------------------------------------------------------- simulación FEA de la suela
    fea_log: list[str] = []

    def _bin(v, f, vals=None):
        head = np.array([len(v), len(f), 0 if vals is None else 1], dtype="<u4").tobytes()
        out = head + np.asarray(v, "<f4").tobytes() + np.asarray(f, "<u4").tobytes()
        if vals is not None:
            out += np.asarray(vals, "<f4").tobytes()
        return Response(out, media_type="application/octet-stream", headers={"Cache-Control": "no-store"})

    async def fea_page(request: Request):
        from app.server import html_page
        return html_page(static_dir / "fea.html")

    async def fea_state(request: Request):
        res, err = await run(session.fea_state)
        return err or json_response({"report": res, "state": session.state()})

    async def fea_upload(request: Request):
        data = await request.body()
        name = request.query_params.get("name", "sole.stl")
        res, err = await run(session.fea_load, data, name)
        return err or json_response({"report": res})

    async def fea_use_sole(request: Request):
        body = await body_json(request)
        res, err = await run(session.fea_use_sole, body.get("side") or "derecho")
        return err or json_response({"report": res})

    async def fea_preview(request: Request):
        flip = request.query_params.get("flip") in ("1", "true")
        res, err = await run(session.fea_preview, flip)
        return err or _bin(*res)

    async def fea_run(request: Request):
        body = await body_json(request)
        fea_log.clear()

        def log(*a):
            fea_log.append(" ".join(str(x) for x in a))
            del fea_log[:-200]
        res, err = await run(session.fea_run, body.get("side") or "derecho", body.get("params") or {},
                             body.get("foot_source") or "auto", log)
        return err or json_response({"report": res, "log": fea_log[-60:]})

    async def fea_progress(request: Request):
        return json_response({"log": fea_log[-8:]})

    async def fea_mesh(request: Request):
        key, level, case = (request.path_params[k] for k in ("sole", "level", "case"))
        field = request.query_params.get("field", "sink")
        scale = float(request.query_params.get("scale", "1") or 1)
        from core.sole_fea import display_mesh

        def do():
            r = session.fea()
            if (key, level, case) not in r.cases:
                raise FEAError("No hay resultados para esa suela y caso.")
            return display_mesh(r, key, level, case, scale, field)
        res, err = await run(do)
        return err or _bin(*res)

    async def fea_png(request: Request):
        level, case = request.path_params["level"], request.path_params["case"]
        from core.sole_fea import CASE_EN, comparison_png
        res, err = await run(lambda: comparison_png(session.fea(), case, level))
        if err:
            return err
        hd = {"Cache-Control": "no-store"}
        if request.query_params.get("download"):
            hd["Content-Disposition"] = f'attachment; filename="sole_fea_{CASE_EN.get(case, case)}_{level}.png"'
        return Response(res, media_type="image/png", headers=hd)

    async def fea_export(request: Request):
        what = request.path_params["what"]
        from core.sole_fea import report_json, zones_csv
        if what == "json":
            res, err = await run(lambda: report_json(session.fea()))
            return err or Response(res, media_type="application/json",
                                   headers={"Content-Disposition": 'attachment; filename="sole_fea_report.json"'})
        if what == "csv":
            res, err = await run(lambda: zones_csv(session.fea()))
            return err or Response(res, media_type="text/csv",
                                   headers={"Content-Disposition": 'attachment; filename="sole_fea_zones.csv"'})
        if what == "zip":
            res, err = await run(session.fea_zip)
            return err or Response(res, media_type="application/zip",
                                   headers={"Content-Disposition": 'attachment; filename="sole_fea.zip"'})
        return json_response({"error": "Exportación desconocida."}, 404)

    return [
        Route("/fea", fea_page),
        Route("/api/bi/fea/state", fea_state),
        Route("/api/bi/fea/upload", fea_upload, methods=["POST"]),
        Route("/api/bi/fea/use_sole", fea_use_sole, methods=["POST"]),
        Route("/api/bi/fea/preview", fea_preview),
        Route("/api/bi/fea/run", fea_run, methods=["POST"]),
        Route("/api/bi/fea/progress", fea_progress),
        Route("/api/bi/fea/mesh/{sole}/{level}/{case}", fea_mesh),
        Route("/api/bi/fea/png/{level}/{case}", fea_png),
        Route("/api/bi/fea/export/{what}", fea_export),
        Route("/bilateral", page),
        Route("/suela", sole_page),
        Route("/api/bi/sole/state", sole_state),
        Route("/api/bi/sole/generate", sole_generate, methods=["POST"]),
        Route("/api/bi/sole/csv", sole_csv, methods=["POST"]),
        Route("/api/bi/sole/mesh/{side}/{layer}", sole_mesh),
        Route("/api/bi/sole/export/{side}/{what}", sole_export),
        Route("/api/bi/ai/cut", ai_cut, methods=["POST"]),
        Route("/api/bi/ai/pressure", ai_pressure, methods=["POST"]),
        Route("/api/bi/upload/{side}", upload, methods=["POST"]),
        Route("/api/bi/sample", sample, methods=["POST"]),
        Route("/api/bi/swap", swap, methods=["POST"]),
        Route("/api/bi/process", process, methods=["POST"]),
        Route("/api/bi/place", place, methods=["POST"]),
        Route("/api/bi/simulate", simulate, methods=["POST"]),
        Route("/api/bi/state", state),
        Route("/api/bi/mesh/{side}", mesh),
        Route("/api/bi/facepressure/{side}", face_pressure),
        Route("/api/bi/map/{which}.png", png),
        Route("/api/bi/export/{what}", export),
    ]
