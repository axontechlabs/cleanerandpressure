"""API del modo bilateral (dos pies). Independiente de la sesión de un pie de ``server.py``."""
from __future__ import annotations

import json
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
from core.frames import FRAMES

EN_NAME = {"izquierdo": "left", "derecho": "right", "bilateral": "bilateral", "ambos": "both"}
from core.bilateral_session import BilateralSession
from core.mesh_io import stl_bytes
from core.pipeline import PipelineError
from core.sole import LAYERS as SOLE_LAYERS, SoleError


def make_routes(static_dir, workspace, json_response, body_json, jobs=None):
    session = BilateralSession(workspace)
    lock = threading.Lock()

    async def run(fn, *a, **k):
        def locked():
            with lock:
                return fn(*a, **k)
        try:
            return await run_in_threadpool(locked), None
        except (BilateralError, PipelineError, AIError, SoleError) as e:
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
        return err or json_response({"report": res, "full": session.report(), "state": session.state(),
                                     "placement": session.placement_report()})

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
        corners = bool(request.query_params.get("corners"))
        res, err = await run(lambda: session.face_pressures(side, corners).astype("<f4").tobytes())
        return err or Response(res, media_type="application/octet-stream", headers={"Cache-Control": "no-store"})

    async def png(request: Request):
        which = request.path_params["which"]
        if which not in ("bilateral",) + SIDES:
            return json_response({"error": "Mapa desconocido."}, 404)
        lang = "en" if request.query_params.get("download") else request.query_params.get("lang", "en")
        res, err = await run(session.map_png, which, lang)
        if err:
            return err
        headers = {"Cache-Control": "no-store"}
        if request.query_params.get("download"):
            headers["Content-Disposition"] = f'attachment; filename="pressure_map_{EN_NAME[which]}.png"'
        return Response(res, media_type="image/png", headers=headers)

    async def export(request: Request):
        what = request.path_params["what"]
        fmt = request.query_params.get("fmt", "stl")
        frame = request.query_params.get("frame", "foot")
        if what in SIDES or what == "clean_stance":
            if fmt not in ("stl", "obj", "ply"):
                return json_response({"error": "Formato no admitido."}, 400)
            if what == "clean_stance":
                res, err = await run(session.export_clean_stance, fmt)
                fname = f"feet_clean_stance_frame.{fmt}"
            else:
                if frame not in FRAMES:
                    return json_response({"error": "Marco no admitido: foot, stance o scan."}, 400)
                res, err = await run(session.export_stl, what, fmt, frame)
                fname = f"foot_{EN_NAME[what]}_clean_{frame}_frame.{fmt}"
            mt = "application/octet-stream"
        elif what == "package":
            res, err = await run(session.export_package)
            fname, mt = "axontech_bilateral_package.zip", "application/zip"
        elif what == "frames":
            res, err = await run(lambda: json.dumps(session.frames_report(), indent=1).encode())
            fname, mt = "coordinate_frames.json", "application/json"
        elif what.startswith("loaded_") and what[7:] in SIDES + ("ambos",):
            if fmt not in ("stl", "obj", "ply"):
                return json_response({"error": "Formato no admitido."}, 400)
            res, err = await run(session.export_loaded, what[7:], fmt)
            fname, mt = f"loaded_foot_{EN_NAME[what[7:]]}_stance_frame.{fmt}", "application/octet-stream"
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

    # ---------------------------------------------------------------- trabajos en directo
    def _job(kind, fn):
        async def start(request: Request):
            body = await body_json(request)
            job = jobs.start(kind, lambda j: fn(j, body), lock)
            return json_response({"job": job.id})
        return start

    def _stop(job):
        return lambda: job.cancel_requested

    def job_process(job, body):
        res = session.process(body.get("params"), _client(body), int(body.get("rounds", 6)), emit=job.emit,
                              should_stop=_stop(job), lang=body.get("lang", "es"))
        return with_state(res)

    def job_simulate(job, body):
        client = _client(body)
        job.emit({"type": "stage", "label": "", "text": "simulación bilateral"})
        rep = session.simulate(body.get("sim"), body.get("stance"))
        if client is not None:
            from core.ai_tuner import tune_pressure
            ia = tune_pressure(session, client, rounds=int(body.get("rounds", 6)), sim=body.get("sim"),
                               emit=job.emit, should_stop=_stop(job), lang=body.get("lang", "es"))
            rep = {**session.report(), "ia": ia}
        return with_state(rep)

    def job_ai_cut(job, body):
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
            out[s] = tune_cut(p, client, rounds=int(body.get("rounds", 3)), emit=job.emit, should_stop=_stop(job),
                              label=s, lang=body.get("lang", "es"))
            v = out[s]["validacion"]
            session.process_reports[s] = {**session.process_reports.get(s, {}), "file": p.name,
                                          "valid": bool(v["valid"]),
                                          "failed_checks": [c["name"] for c in v["checks"] if not c["ok"]]}
        session.reset_results()
        session._side_check = session._safe_side_check()
        return with_state(out)

    def job_ai_pressure(job, body):
        from core.ai_tuner import tune_pressure
        client = ai_client.ClaudeClient(model=body.get("model") or None)
        out = tune_pressure(session, client, rounds=int(body.get("rounds", 3)), sim=body.get("sim"),
                            stance=body.get("stance"), emit=job.emit, should_stop=_stop(job),
                            lang=body.get("lang", "es"))
        return with_state({"ia": out, **session.report()})

    job_routes = [] if jobs is None else [
        Route("/api/bi/job/process", _job("bi_process", job_process), methods=["POST"]),
        Route("/api/bi/job/simulate", _job("bi_simulate", job_simulate), methods=["POST"]),
        Route("/api/bi/job/ai_cut", _job("bi_ai_cut", job_ai_cut), methods=["POST"]),
        Route("/api/bi/job/ai_pressure", _job("bi_ai_pressure", job_ai_pressure), methods=["POST"]),
    ]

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

    return job_routes + [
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
