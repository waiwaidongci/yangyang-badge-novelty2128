from fastapi import HTTPException
from sqlalchemy import select

from src.constants.workflow import Decision, ReservationState, RunStatus
from src.models.quota import Reservation
from src.models.review import Review
from src.models.run import Run
from src.services import ledger
from src.services.audit import record
from src.utils.time import utc_stamp


def review_info(review):
    return {'run_id': review.run_id, 'decision': review.decision, 'note': review.note, 'created_at': review.created_at}


def submit(session, run_id, payload, actor):
    run = session.get(Run, run_id)
    if not run:
        raise LookupError('找不到运行')
    # The shift lock serializes publishing against a concurrent cancel so a
    # part is never both refunded and issued.
    with ledger.shift_lock(run.shift):
        session.expire_all()
        run = session.scalar(select(Run).where(Run.id == run_id).with_for_update())
        if run.status == RunStatus.CANCELLED:
            raise HTTPException(409, '该运行已撤单，不得再出单')
        if run.status != RunStatus.COMPLETED or session.get(Review, run_id):
            raise HTTPException(409, '仅可复核一次，且计算必须成功完成')
        shift_row = ledger.ensure_shift(session, run.shift,
                                        run.settings.get('false_recall_budget', 0.20))
        if payload.decision == Decision.APPROVED:
            # Publishing is the point of no return: deductions become permanent.
            ledger.release(session, run)
        else:
            ledger.refund_held(session, run, shift_row)
        review = Review(run_id=run_id, reviewer_id=actor.id, decision=payload.decision,
                        note=payload.note, created_at=utc_stamp())
        session.add(review)
        record(session, 'review.' + payload.decision, run_id, actor.id)
        session.commit()
    return review_info(review)


def settlement(session, run_id):
    rows = list(session.scalars(select(Reservation).where(Reservation.run_id == run_id)
                                .order_by(Reservation.part_id)))
    counts = {state.value: 0 for state in ReservationState}
    for row in rows:
        counts[row.state] += 1
    return {'states': counts, 'retained': round(sum(row.amount for row in rows
                                                     if row.state == ReservationState.PUBLISHED), 8),
            'parts': [{'part_id': row.part_id, 'bench_lot': row.bench_lot,
                       'amount': row.amount, 'state': row.state} for row in rows]}
