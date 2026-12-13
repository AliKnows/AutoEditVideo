"""Estado de trabajos y cola de un solo worker (sin base de datos).

Cada trabajo vive en ``JOBS_DIR/<job_id>/`` con un ``status.json`` (``job_id`` =
uuid4). Un único worker consume la cola, de modo que se renderiza **un solo
video a la vez**. Este módulo no conoce FastAPI.
"""

from __future__ import annotations

import json
import os
import queue
import threading
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable

from app.config import get_settings

JOBS_DIR = Path(get_settings().jobs_dir)

VALID_STATES = ("queued", "processing", "done", "error")


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def job_dir(job_id: str) -> Path:
    """Carpeta de un trabajo."""
    return JOBS_DIR / job_id


def status_path(job_id: str) -> Path:
    """Ruta del status.json de un trabajo."""
    return job_dir(job_id) / "status.json"


def create_job(fields: dict[str, Any] | None = None) -> str:
    """Crea un trabajo nuevo con estado inicial ``queued`` y devuelve su id."""
    job_id = str(uuid.uuid4())
    (job_dir(job_id) / "input").mkdir(parents=True, exist_ok=True)
    write_status(
        job_id,
        {
            "id": job_id,
            "status": "queued",
            "created_at": _now(),
            "error": None,
            "video": None,
            "files": [],
            "fields": fields or {},
        },
    )
    return job_id


def write_status(job_id: str, status: dict[str, Any]) -> None:
    """Escribe ``status.json`` de forma atómica."""
    status["updated_at"] = _now()
    path = status_path(job_id)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(json.dumps(status, ensure_ascii=False, indent=2), encoding="utf-8")
    os.replace(tmp, path)


def read_status(job_id: str) -> dict[str, Any]:
    """Lee el estado de un trabajo; lanza ``FileNotFoundError`` si no existe."""
    path = status_path(job_id)
    if not path.exists():
        raise FileNotFoundError(job_id)
    return json.loads(path.read_text(encoding="utf-8"))


def update_status(job_id: str, **fields: Any) -> dict[str, Any]:
    """Actualiza campos del estado y lo persiste."""
    status = read_status(job_id)
    status.update(fields)
    write_status(job_id, status)
    return status


def run_job(job_id: str, handler: Callable[[str], Any | None]) -> None:
    """Marca ``processing``, ejecuta ``handler`` y marca ``done``/``error``.

    El resultado del handler (si no es ``None``) se guarda en ``video``.
    """
    update_status(job_id, status="processing")
    try:
        result = handler(job_id)
    except Exception as exc:  # noqa: BLE001 - el mensaje se persiste para la UI
        update_status(job_id, status="error", error=str(exc))
        return

    fields: dict[str, Any] = {"status": "done"}
    if result is not None:
        fields["video"] = result
    update_status(job_id, **fields)


def recover_interrupted_jobs() -> None:
    """Busca trabajos en estado ``processing`` y los marca como ``error``.

    Debe llamarse al arrancar la aplicación (L4).
    """
    if not JOBS_DIR.exists():
        return

    for entry in JOBS_DIR.iterdir():
        if not entry.is_dir():
            continue
        try:
            status = read_status(entry.name)
            if status.get("status") == "processing":
                update_status(
                    entry.name,
                    status="error",
                    error="Trabajo interrumpido por reinicio del servidor.",
                )
        except (FileNotFoundError, json.JSONDecodeError):
            continue


class JobQueue:
    """Cola FIFO con un único worker: garantiza un solo render a la vez."""

    def __init__(self, handler: Callable[[str], Any]) -> None:
        self._handler = handler
        self._q: queue.Queue[str | None] = queue.Queue()
        self._thread: threading.Thread | None = None
        self._lock = threading.Lock()
        self._stop_event = threading.Event()

    def start(self) -> None:
        """Arranca el worker (idempotente)."""
        with self._lock:
            if self._thread and self._thread.is_alive():
                return
            self._stop_event.clear()
            self._thread = threading.Thread(
                target=self._run, name="job-worker", daemon=True
            )
            self._thread.start()

    def submit(self, job_id: str) -> None:
        """Encola un trabajo para su procesamiento."""
        self._q.put(job_id)

    def stop(self) -> None:
        """Solicita el cierre ordenado del worker."""
        self._stop_event.set()
        self._q.put(None)

    def join(self) -> None:
        """Bloquea hasta que la cola quede vacía (para tests)."""
        self._q.join()

    def _run(self) -> None:
        while True:
            if self._stop_event.is_set():
                # Conserva una cola ya vacía; los elementos pendientes deben
                # marcarse en tests o recuperarse al reiniciar.
                try:
                    job_id = self._q.get_nowait()
                except queue.Empty:
                    return
                if job_id is None:
                    self._q.task_done()
                    return
            else:
                job_id = self._q.get()
                if job_id is None:
                    self._q.task_done()
                    return
            try:
                self._handler(job_id)
            finally:
                self._q.task_done()
