"""Claim queued runs, score them, and settle each shift's allowance atomically."""

import json
import logging

from sqlalchemy import select, update

from src.config.database import Session
from src.constants.workflow import RunStatus
from src.domain.project import Allowance, finalize, prepare
from src.models.dataset import Dataset
from src.models.run import Run
from src.services import ledger
from src.services.audit import record


def recover_jobs():
    """Requeue runs whose worker died mid-flight; their reservations are idempotent."""
    with Session.begin() as session:
        session.execute(update(Run).where(Run.status == RunStatus.RUNNING).values(status=RunStatus.QUEUED))


def claim():
    with Session.begin() as session:
        run = session.scalar(select(Run).where(Run.status == RunStatus.QUEUED)
                             .order_by(Run.id).limit(1).with_for_update(skip_locked=True))
        if run is None:
            return None
        run.status = RunStatus.RUNNING
        dataset = session.get(Dataset, run.dataset_id)
        record(session, 'run.started', run.id)
        return run.id, dataset.rows, run.settings


def run_next():
    """Claim and execute one queued run; returns the run id or None."""
    job = claim()
    if job is None:
        return None
    execute(job)
    return job[0]


def execute(job):
    run_id, rows, settings = job
    result = None
    error_message = None
    try:
        prepared = prepare(rows, settings)
        with ledger.shift_lock(_shift_of(run_id)):
            with Session.begin() as session:
                session.expire_all()
                run = session.scalar(select(Run).where(Run.id == run_id).with_for_update())
                if run is None or run.status == RunStatus.CANCELLED:
                    # A cancel that arrived before the scan wins: nothing is issued.
                    return
                shift_row = ledger.ensure_shift(session, run.shift,
                                                run.settings.get('false_recall_budget', 0.20))
                # A retried trial restarts from a clean ledger: hand back its own
                # unpublished deduction before drawing on the shift again.
                ledger.clear_unpublished(session, run, shift_row)
                allowance = Allowance(remaining=max(0.0, shift_row.limit - shift_row.used),
                                      limit=shift_row.limit)
                result = finalize(prepared, allowance)
                json.dumps(result, ensure_ascii=False, allow_nan=False)
                ledger.record_scan(session, run, result['tables'][0]['rows'], shift_row)
                run.status = RunStatus.COMPLETED
                run.result = result
                run.error = None
                record(session, 'run.completed', run.id)
    except ValueError as error:
        error_message = str(error)
    except Exception:
        logging.getLogger(__name__).exception('计算运行 %s 失败', run_id)
        error_message = '计算遇到内部错误，请检查台账后重试。'
    if error_message is not None:
        with Session.begin() as session:
            run = session.get(Run, run_id)
            if run is None or run.status == RunStatus.CANCELLED:
                return
            run.status = RunStatus.FAILED
            run.result = None
            run.error = error_message
            record(session, 'run.failed', run.id)


def _shift_of(run_id):
    with Session() as session:
        run = session.get(Run, run_id)
        return run.shift if run is not None else ''
