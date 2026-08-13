"""Background execution for a DecisionAnalysis.

Mirrors `app.jobs.runner.dispatch_run` but drives `run_analysis` instead of a
single Monte Carlo run.  Job state lives in the database so progress survives a
page refresh and can be polled by any client, exactly like a simulation run.
"""

from __future__ import annotations

import threading
import traceback
from datetime import datetime, timezone

from app.db import session_scope
from app.decide.analysis import run_analysis
from app.jobs.runner import clear_cancel, is_cancelled
from app.logging_conf import get_logger
from app.models import DecisionAnalysis

log = get_logger(__name__)

_active: dict[str, threading.Thread] = {}


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


def execute_analysis(analysis_id: str) -> None:
    from app.decide.analysis import run_analysis as _run

    try:
        _run(analysis_id)
    except Exception:
        log.exception("Analysis %s failed", analysis_id)
        try:
            with session_scope() as db:
                a = db.get(DecisionAnalysis, analysis_id)
                if a is not None and a.status not in ("cancelled", "completed"):
                    a.status = "failed"
                    a.stage = "failed"
                    a.error = traceback.format_exc(limit=4)[-4000:]
                    a.completed_at = _utcnow()
        except Exception:  # pragma: no cover
            log.exception("Could not record failure for analysis %s", analysis_id)
    finally:
        clear_cancel(analysis_id)
        _active.pop(analysis_id, None)


def dispatch_analysis(analysis_id: str) -> None:
    """Start an analysis job in a background thread."""
    if analysis_id in _active and _active[analysis_id].is_alive():
        return

    clear_cancel(analysis_id)

    thread = threading.Thread(
        target=execute_analysis, args=(analysis_id,), name=f"analysis-{analysis_id[:8]}", daemon=True
    )
    _active[analysis_id] = thread
    thread.start()
