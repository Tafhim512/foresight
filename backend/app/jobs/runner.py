"""Background simulation jobs.

Runs execute in a process pool so the API stays responsive and the browser is
never asked to do numerical work.  Job state lives in the database, so progress
survives a page refresh and can be polled by any client.

The pool is deliberately in-process: it needs no Redis, no broker and no extra
service to run the product locally.  `dispatch_run` is the single seam that a
distributed backend (Celery, RQ, Ray) would replace later.
"""

from __future__ import annotations

import threading
import traceback
from concurrent.futures import ProcessPoolExecutor
from datetime import datetime, timezone
from typing import Any

from app.config import settings
from app.db import session_scope
from app.logging_conf import get_logger
from app.models import SimulationRun

log = get_logger(__name__)

_executor: ProcessPoolExecutor | None = None
_executor_lock = threading.Lock()
_cancelled: set[str] = set()
_cancel_lock = threading.Lock()
_active: dict[str, threading.Thread] = {}


def get_executor() -> ProcessPoolExecutor:
    global _executor
    with _executor_lock:
        if _executor is None:
            log.info("Starting simulation process pool with %d workers", settings.sim_workers)
            _executor = ProcessPoolExecutor(max_workers=settings.sim_workers)
        return _executor


def shutdown_executor() -> None:
    global _executor
    with _executor_lock:
        if _executor is not None:
            _executor.shutdown(wait=False, cancel_futures=True)
            _executor = None


def request_cancel(run_id: str) -> None:
    with _cancel_lock:
        _cancelled.add(run_id)


def is_cancelled(run_id: str) -> bool:
    with _cancel_lock:
        return run_id in _cancelled


def clear_cancel(run_id: str) -> None:
    with _cancel_lock:
        _cancelled.discard(run_id)


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


def set_progress(run_id: str, completed: int) -> None:
    """Persist progress so any client polling the API sees it."""
    try:
        with session_scope() as db:
            run = db.get(SimulationRun, run_id)
            if run is not None and run.status == "running":
                run.completed_runs = completed
    except Exception:  # pragma: no cover - progress must never kill a job
        log.warning("Failed to persist progress for run %s", run_id, exc_info=True)


def recover_orphaned_runs() -> int:
    """Mark runs left 'running' by a previous process as failed.

    Without this, a server restart leaves jobs spinning forever in the UI.
    """
    with session_scope() as db:
        orphans = (
            db.query(SimulationRun)
            .filter(SimulationRun.status.in_(["running", "queued"]))
            .all()
        )
        for run in orphans:
            run.status = "failed"
            run.error = "Interrupted by a server restart. Please run the simulation again."
            run.completed_at = _utcnow()
        return len(orphans)


def dispatch_run(run_id: str) -> None:
    """Start a simulation job in a background thread.

    The thread orchestrates chunk submission to the process pool and writes
    results back; the heavy numerical work happens in worker processes.
    """
    from app.jobs.execute import execute_run

    def _target() -> None:
        try:
            execute_run(run_id)
        except Exception:
            log.exception("Simulation run %s failed", run_id)
            try:
                with session_scope() as db:
                    run = db.get(SimulationRun, run_id)
                    if run is not None and run.status not in ("cancelled", "completed"):
                        run.status = "failed"
                        run.error = traceback.format_exc(limit=3)[-2000:]
                        run.completed_at = _utcnow()
            except Exception:  # pragma: no cover
                log.exception("Could not record failure for run %s", run_id)
        finally:
            clear_cancel(run_id)
            _active.pop(run_id, None)

    thread = threading.Thread(target=_target, name=f"sim-{run_id[:8]}", daemon=True)
    _active[run_id] = thread
    thread.start()


def active_run_count() -> int:
    return len([t for t in _active.values() if t.is_alive()])


def job_status() -> dict[str, Any]:
    return {
        "workers": settings.sim_workers,
        "active_jobs": active_run_count(),
        "pool_started": _executor is not None,
    }
