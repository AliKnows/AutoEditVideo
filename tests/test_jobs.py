"""Tests deterministas de app.jobs: estado de trabajos y cola de un solo worker."""

import json
import threading
import time
import uuid

import pytest

from app import jobs


@pytest.fixture()
def jobs_dir(tmp_path, monkeypatch):
    """Redirige JOBS_DIR a un directorio temporal aislado por test."""
    target = tmp_path / "jobs"
    monkeypatch.setattr(jobs, "JOBS_DIR", target)
    return target


def test_create_job_writes_status_queued(jobs_dir):
    job_id = jobs.create_job({"titulo": "Casa frente al mar"})
    status_file = jobs_dir / job_id / "status.json"
    assert status_file.exists()

    status = json.loads(status_file.read_text(encoding="utf-8"))
    assert status["id"] == job_id
    assert status["status"] == "queued"
    assert status["error"] is None
    assert status["video"] is None
    # job_id es un uuid4 válido
    uuid.UUID(job_id, version=4)
    # existe la carpeta de entrada
    assert (jobs_dir / job_id / "input").is_dir()


def test_update_status_persists(jobs_dir):
    job_id = jobs.create_job()

    jobs.update_status(job_id, status="processing")
    assert jobs.read_status(job_id)["status"] == "processing"

    jobs.update_status(job_id, status="done", video="video.mp4")
    status = jobs.read_status(job_id)
    assert status["status"] == "done"
    assert status["video"] == "video.mp4"
    assert "updated_at" in status


def test_read_missing_job_raises(jobs_dir):
    with pytest.raises(FileNotFoundError):
        jobs.read_status("no-existe")


def test_run_job_sets_done_with_result(jobs_dir):
    job_id = jobs.create_job()

    def handler(_job_id):
        assert jobs.read_status(_job_id)["status"] == "processing"
        return "salida.mp4"

    jobs.run_job(job_id, handler)
    status = jobs.read_status(job_id)
    assert status["status"] == "done"
    assert status["video"] == "salida.mp4"


def test_run_job_sets_error_on_exception(jobs_dir):
    job_id = jobs.create_job()

    def handler(_job_id):
        raise RuntimeError("ffmpeg falló")

    jobs.run_job(job_id, handler)
    status = jobs.read_status(job_id)
    assert status["status"] == "error"
    assert "ffmpeg falló" in status["error"]


def test_recover_processing_jobs(jobs_dir):
    """S1.8 / L4: los trabajos en 'processing' pasan a 'error' al recuperar."""
    # Creamos uno en queued y otro en processing
    j1 = jobs.create_job()
    j2 = jobs.create_job()
    jobs.update_status(j2, status="processing")

    jobs.recover_interrupted_jobs()

    assert jobs.read_status(j1)["status"] == "queued"
    assert jobs.read_status(j2)["status"] == "error"
    assert "interrumpido por reinicio" in jobs.read_status(j2)["error"]


def test_queue_processes_one_at_a_time_in_order(jobs_dir):
    """A10 / S6: un solo render a la vez (worker único, FIFO)."""
    state = {"active": 0, "max_active": 0}
    order = []
    lock = threading.Lock()

    def handler(job_id):
        with lock:
            state["active"] += 1
            state["max_active"] = max(state["max_active"], state["active"])
        time.sleep(0.03)
        with lock:
            state["active"] -= 1
        order.append(job_id)

    job_ids = [jobs.create_job() for _ in range(5)]

    q = jobs.JobQueue(handler)
    q.start()
    for job_id in job_ids:
        q.submit(job_id)
    q.join()

    assert state["max_active"] == 1  # nunca hay dos trabajos a la vez
    assert order == job_ids  # orden FIFO respetado
