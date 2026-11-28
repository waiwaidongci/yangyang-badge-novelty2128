import hashlib

from fastapi import HTTPException
from sqlalchemy import select

from src.constants.workflow import Decision, Role, RunStatus
from src.domain.project import SPEC, parse_options
from src.models.review import Review
from src.models.run import Run
from src.services import ledger
from src.services.audit import record
from src.services.catalog import get_dataset
from src.services.queue import notify_worker
from src.utils.time import utc_stamp


def run_info(run, review):
    fields = ('id', 'label', 'dataset_id', 'created_at', 'status', 'settings', 'shift')
    return {**{key: getattr(run, key) for key in fields},
            'decision': review.decision if review else None,
            'reserved': run.reserved, 'refunded': run.refunded,
            'published_at': run.published_at, 'cancelled_at': run.cancelled_at}


def list_runs(session, actor):
    statement = select(Run, Review).outerjoin(Review, Run.id == Review.run_id).order_by(Run.id.desc()).limit(100)
    if actor.role == Role.VIEWER:
        statement = statement.where(Review.decision == Decision.APPROVED)
    return [run_info(run, review) for run, review in session.execute(statement)]


def get_run(session, run_id, actor):
    run = session.get(Run, run_id)
    review = session.get(Review, run_id)
    if run is None or (actor.role == Role.VIEWER and (not review or review.decision != Decision.APPROVED)):
        raise LookupError('找不到可查看的运行')
    return run, review


def validate_settings(settings):
    defined = {param['key'] for param in SPEC['settings']}
    retired = {'reference_quantile'}
    unknown = settings.keys() - defined - retired
    if unknown:
        raise ValueError('存在本项目未定义的运行参数')
    checked = {param['key']: settings.get(param['key'], param['default'])
               for param in SPEC['settings']}
    # Domain validation enforces numeric ranges on the resolved values.
    parse_options({**{key: value for key, value in settings.items() if key in retired}, **checked})
    return checked


def trial_key(dataset_id, label, settings, shift):
    # Label distinguishes separate batches; an identical retry keeps the same key.
    payload = f'{dataset_id}:{shift}:{label}:{sorted(settings.items())}'.encode()
    return hashlib.sha256(payload).hexdigest()


def create_run(session, payload, actor):
    get_dataset(session, payload.dataset_id)
    checked = validate_settings(payload.settings)
    shift = payload.shift
    key = trial_key(payload.dataset_id, payload.label, checked, shift)
    # Retrying an identical trial reuses the original run, so its deductions
    # are never taken twice.
    existing = session.scalar(select(Run).where(Run.trial_key == key, Run.created_by == actor.id))
    if existing is not None:
        return run_info(existing, session.get(Review, existing.id))
    run = Run(label=payload.label, dataset_id=payload.dataset_id, created_by=actor.id,
              created_at=utc_stamp(), status=RunStatus.QUEUED, settings=checked,
              shift=shift, trial_key=key)
    session.add(run)
    session.flush()
    record(session, 'run.queued', run.id, actor.id)
    session.commit()
    notify_worker()
    return run_info(run, None)


def cancel_run(session, run_id, actor):
    run = session.get(Run, run_id)
    if run is None:
        raise LookupError('找不到运行')
    with ledger.shift_lock(run.shift):
        session.expire_all()
        run = session.scalar(select(Run).where(Run.id == run_id).with_for_update())
        if run.status == RunStatus.CANCELLED:
            raise HTTPException(409, '该运行已撤销')
        shift_row = ledger.ensure_shift(session, run.shift,
                                        run.settings.get('false_recall_budget', 0.20))
        refunded = ledger.cancel(session, run, shift_row)
        record(session, 'run.cancelled', run.id, actor.id)
        session.commit()
    return {**run_info(run, session.get(Review, run.id)), 'refunded_now': round(refunded, 8)}


def export_table(session, run_id, key, actor):
    run, review = get_run(session, run_id, actor)
    if review is None or review.decision != Decision.APPROVED:
        raise HTTPException(409, '复核通过后可下载正式 CSV')
    for table in run.result['tables']:
        if table['key'] == key:
            return table
    raise LookupError('找不到结果表')
