"""Trabajos largos en segundo plano con progreso en directo (revisión por IA, procesado, simulación).

La interfaz arranca un trabajo, recibe su identificador y consulta ``/api/jobs/{id}?since=n`` cada
segundo: obtiene los eventos nuevos (cada ronda de la IA con su nota y la imagen que ha visto) y,
al terminar, el resultado o el error. ``/api/jobs/{id}/cancel`` pide detenerlo entre rondas: la
revisión se queda con el mejor resultado obtenido hasta ese momento.
"""
from __future__ import annotations

import threading
import time
import traceback
import uuid

from starlette.requests import Request
from starlette.routing import Route

MAX_JOBS = 30


class Job:
    def __init__(self, kind: str):
        self.id = uuid.uuid4().hex[:12]
        self.kind = kind
        self.status = "running"            # running | done | error
        self.events: list[dict] = []
        self.result = None
        self.error: str | None = None
        self.created = time.time()
        self.finished: float | None = None
        self._cancel = threading.Event()
        self._lock = threading.Lock()

    def emit(self, ev: dict) -> None:
        with self._lock:
            self.events.append({**ev, "seq": len(self.events), "t": round(time.time() - self.created, 1)})

    @property
    def cancel_requested(self) -> bool:
        return self._cancel.is_set()

    def cancel(self) -> None:
        self._cancel.set()
        self.emit({"type": "stopping"})

    def snapshot(self, since: int = 0) -> dict:
        with self._lock:
            evs = self.events[since:]
            n = len(self.events)
        out = {"id": self.id, "kind": self.kind, "status": self.status, "events": evs, "next": n,
               "elapsed_s": round((self.finished or time.time()) - self.created, 1),
               "cancel_requested": self.cancel_requested}
        if self.status == "done":
            out["result"] = self.result
        elif self.status == "error":
            out["error"] = self.error
        return out


class JobManager:
    def __init__(self, clean=lambda o: o, expected_errors: tuple = ()):
        self.jobs: dict[str, Job] = {}
        self.clean = clean
        self.expected = expected_errors

    def start(self, kind: str, fn, lock: threading.Lock | None = None) -> Job:
        """Ejecuta ``fn(job)`` en un hilo (con ``lock`` si se indica). Devuelve el trabajo."""
        job = Job(kind)
        self.jobs[job.id] = job
        if len(self.jobs) > MAX_JOBS:
            for k in sorted(self.jobs, key=lambda k: self.jobs[k].created)[:len(self.jobs) - MAX_JOBS]:
                if self.jobs[k].status != "running":
                    self.jobs.pop(k, None)

        def run():
            try:
                if lock is not None:
                    with lock:
                        res = fn(job)
                else:
                    res = fn(job)
                job.result = self.clean(res)
                job.status = "done"
            except self.expected as e:
                job.error, job.status = str(e), "error"
            except Exception as e:  # noqa: BLE001 - se muestra en la interfaz
                traceback.print_exc()
                job.error, job.status = f"Error interno: {type(e).__name__}: {e}", "error"
            finally:
                job.finished = time.time()
        threading.Thread(target=run, name=f"job-{kind}-{job.id}", daemon=True).start()
        return job

    def routes(self, json_response) -> list[Route]:
        async def get(request: Request):
            job = self.jobs.get(request.path_params["id"])
            if job is None:
                return json_response({"error": "Trabajo desconocido."}, 404)
            try:
                since = max(int(request.query_params.get("since", 0)), 0)
            except ValueError:
                since = 0
            return json_response(job.snapshot(since))

        async def cancel(request: Request):
            job = self.jobs.get(request.path_params["id"])
            if job is None:
                return json_response({"error": "Trabajo desconocido."}, 404)
            job.cancel()
            return json_response({"ok": True})

        return [Route("/api/jobs/{id}", get), Route("/api/jobs/{id}/cancel", cancel, methods=["POST"])]
