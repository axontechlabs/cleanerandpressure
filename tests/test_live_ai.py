"""Revisión por IA en directo (nota por ronda, mejor estado, detener), trabajos e intercambio de pies.

La IA se prueba sin red, con un ``transport`` falso.
"""
from __future__ import annotations

import json
import time

import pytest

from core import synthetic as S
from core.ai_client import ClaudeClient
from core.bilateral import SIDES
from core.bilateral_session import BilateralSession
from core.mesh_io import stl_bytes
from core.pipeline import Pipeline


def _fake(responses):
    calls = []

    def transport(body):
        calls.append(body)
        txt = responses[min(len(calls) - 1, len(responses) - 1)]
        return {"content": [{"type": "text", "text": txt}], "usage": {"input_tokens": 10, "output_tokens": 5}}
    return transport, calls


def _r(verdict, nota, changes=None):
    return json.dumps({"veredicto": verdict, "nota": nota, "subnotas": {"talon": nota, "dedos": nota - 1},
                       "diagnostico": f"nota {nota}", "problemas": [], "cambios": changes or {}})


@pytest.fixture(scope="module")
def scan():
    return S.make_scenario("limpio", ns=140, nt=70).mesh


def _pipe(scan):
    p = Pipeline()
    p.load(stl_bytes(scan), "x.stl")
    p.analyze()
    p.autotune_cut({"mode": "plantilla"})
    return p


def test_cut_rounds_are_graded_streamed_and_best_is_restored(scan):
    from core.ai_tuner import tune_cut
    pipe = _pipe(scan)
    start = pipe.reports["segmentacion"]["params"]["heel_cup"]
    transport, calls = _fake([
        _r("ajustar", 7.5, {"segment": {"heel_cup": 25}, "smooth": {"intensity": 0.95}}),
        _r("ajustar", 4.0, {"segment": {"heel_cup": 30}}),
        _r("ajustar", 5.0, {"segment": {"heel_cup": 33}}),
    ])
    events = []
    out = tune_cut(pipe, ClaudeClient(transport=transport), rounds=3, emit=events.append)
    assert len(calls) == 3
    rounds = [e for e in events if e["type"] == "round"]
    assert [e["ai_grade"] for e in rounds] == [7.5, 4.0, 5.0]
    assert all(e["image"].startswith("data:image/jpeg;base64,") for e in rounds)        # lo que vio la IA
    assert rounds[0]["subscores"]["talon"] == 7.5
    assert 0 <= rounds[0]["grade"] <= 10
    # sin aprobación de la IA: se recupera la ronda con mejor nota (la 1.ª), no la última
    assert any(e["type"] == "restore_best" and e["round"] == 1 for e in events)
    assert out["restored_round"] == 1 and not out["approved"]
    assert pipe.reports["segmentacion"]["params"]["heel_cup"] == start
    assert out["final_params"]["segment"]["heel_cup"] == start
    assert out["validacion"]["valid"]
    # la IA ve las mismas notas de rondas anteriores y el suavizado es ajustable
    assert "smooth" in calls[1]["messages"][0]["content"][1]["text"]
    assert '"grade"' in calls[1]["messages"][0]["content"][1]["text"]


def test_approved_state_is_kept_and_smoothing_changes_apply(scan):
    from core.ai_tuner import tune_cut
    pipe = _pipe(scan)
    transport, _ = _fake([_r("ajustar", 6.0, {"smooth": {"intensity": 0.95, "texture_scale": 99}}),
                          _r("correcto", 9.4)])
    out = tune_cut(pipe, ClaudeClient(transport=transport), rounds=5)
    assert out["approved"] and out["restored_round"] is None and out["grade"] >= 6
    assert out["final_params"]["smooth"]["intensity"] == 0.95
    assert out["final_params"]["smooth"]["texture_scale"] == 40.0                       # dentro de sus límites


def test_stop_keeps_best_so_far(scan):
    from core.ai_tuner import tune_cut
    pipe = _pipe(scan)
    transport, calls = _fake([_r("ajustar", 6.0, {"segment": {"heel_cup": 25}})])
    seen = []
    out = tune_cut(pipe, ClaudeClient(transport=transport), rounds=6, emit=seen.append,
                   should_stop=lambda: any(e["type"] == "round" for e in seen))
    assert len(calls) == 1 and out["stopped"] and out["validacion"]["valid"]


def test_language_of_ai_text_follows_interface(scan):
    from core.ai_tuner import tune_cut
    pipe = _pipe(scan)
    transport, calls = _fake([_r("correcto", 9.5)])
    tune_cut(pipe, ClaudeClient(transport=transport), rounds=1, lang="en", finish=False)
    assert "in English" in calls[0]["messages"][0]["content"][1]["text"]


@pytest.fixture(scope="module")
def crossed():
    """Pareja cargada al revés (el izquierdo en el campo del derecho), ya procesada y simulada."""
    left, right = S.make_foot_pair(ns=140, nt=70)
    s = BilateralSession()
    s.load("izquierdo", stl_bytes(right), "derecho_real.stl")
    s.load("derecho", stl_bytes(left), "izquierdo_real.stl")
    assert all(r["valid"] for r in s.process().values())
    s.simulate({"mass": 70.0, "split_left": 45.0})
    return s


def test_side_check_suggests_swap(crossed):
    sc = crossed.state()["side_check"]
    assert sc["swap_suggested"] and sc["izquierdo"]["detected"] == "derecho"


def test_swap_after_processing_does_not_reprocess(crossed):
    s = crossed
    solids = {x: s.pipes[x].stages["solido"] for x in SIDES}
    reports = {x: s.process_reports[x] for x in SIDES}
    res = s.swap()
    assert res == {"swapped": True, "reprocessed": False, "redone": "simulacion"}
    assert s.pipes["izquierdo"].stages["solido"] is solids["derecho"]               # mismo objeto: no se rehízo
    assert s.pipes["derecho"].stages["solido"] is solids["izquierdo"]
    assert s.process_reports["izquierdo"] is reports["derecho"]
    assert s.state()["files"]["izquierdo"] == "izquierdo_real.stl"
    assert s.result is not None and s.result["params"]["split_left"] == 45.0       # misma simulación, rehecha
    assert not s.state()["side_check"]["swap_suggested"]
    assert all(s.feet[x].detected_side == x for x in SIDES)


def test_jobs_api_streams_progress_and_translates():
    pytest.importorskip("starlette")
    uvicorn = pytest.importorskip("uvicorn")
    import socket
    import threading
    import urllib.request

    from app.server import app

    with socket.socket() as sk:
        sk.bind(("127.0.0.1", 0))
        port = sk.getsockname()[1]
    server = uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port=port, log_level="error"))
    threading.Thread(target=server.run, daemon=True).start()
    base = f"http://127.0.0.1:{port}"
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))

    def call(path, data=None):
        req = urllib.request.Request(base + path, data=data, method="POST" if data is not None else "GET",
                                     headers={"Content-Type": "application/json"})
        with opener.open(req, timeout=240) as r:
            return json.loads(r.read())

    for _ in range(100):
        try:
            call("/api/bi/state")
            break
        except OSError:
            time.sleep(0.1)
    try:
        call("/api/bi/sample", b"")
        job = call("/api/bi/job/process", json.dumps({"sin_ia": True}).encode())["job"]
        since, events, snap = 0, [], None
        for _ in range(600):
            snap = call(f"/api/jobs/{job}?since={since}")
            events += snap["events"]
            since = snap["next"]
            if snap["status"] != "running":
                break
            time.sleep(0.2)
        assert snap["status"] == "done", snap.get("error")
        assert [e["label"] for e in events if e["type"] == "stage"] == ["izquierdo", "derecho"]
        assert all(snap["result"]["report"][x]["valid"] for x in SIDES)
        sw = call("/api/bi/swap", b"")
        assert sw["report"]["reprocessed"] is False and sw["state"]["processed"]["izquierdo"]["valid"]
        tr = call("/api/i18n", json.dumps({"texts": ["Talón medial", "Antepié"]}).encode())["translations"]
        assert tr == {"Talón medial": "Medial heel", "Antepié": "Forefoot"}
    finally:
        server.should_exit = True
