"""Persist each shift's false-recall allowance and the per-part reservations.

Every mutation runs under a per-shift lock so a batch release and a cancel can
never interleave: on PostgreSQL the DB row locks do it across processes, and an
in-process lock does it on SQLite (which has no ``SELECT ... FOR UPDATE``).  The
invariant is that ``ShiftBudget.used`` always equals the sum of deductions still
held or published.
"""

import threading
from contextlib import contextmanager

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError

from src.constants.workflow import ReservationState, RunStatus
from src.domain.quota import Allowance
from src.models.quota import Reservation, ShiftBudget
from src.utils.time import utc_stamp

LOCKS = {}
_LOCKS_GUARD = threading.Lock()


@contextmanager
def shift_lock(shift):
    """Serialize ledger work for one shift within this process."""
    with _LOCKS_GUARD:
        lock = LOCKS.setdefault(shift, threading.RLock())
    with lock:
        yield


def ensure_shift(session, shift, limit):
    """Return the locked shift row, creating it with ``limit`` on first use."""
    row = session.scalar(select(ShiftBudget).where(ShiftBudget.shift == shift).with_for_update())
    if row is None:
        try:
            with session.begin_nested():
                row = ShiftBudget(shift=shift, limit=limit, used=0.0)
                session.add(row)
                session.flush()
        except IntegrityError:
            row = session.scalar(
                select(ShiftBudget).where(ShiftBudget.shift == shift).with_for_update())
    return row


def allowance_for(session, run):
    """Lock the run's shift and expose what is left as a domain allowance."""
    limit = run.settings.get('false_recall_budget', 0.20)
    row = ensure_shift(session, run.shift, limit)
    return Allowance(remaining=max(0.0, row.limit - row.used), limit=row.limit), row


def reservations_for(session, run_id, states=None, lock=False):
    statement = select(Reservation).where(Reservation.run_id == run_id)
    if states is not None:
        statement = statement.where(Reservation.state.in_(states))
    if lock:
        statement = statement.with_for_update()
    return list(session.scalars(statement.order_by(Reservation.part_id)))


def clear_unpublished(session, run, shift_row):
    """Drop a run's own not-yet-published reservations and return their deduction.

    A retry or requeue must start from a clean slate so its old deductions do
    not shrink the allowance it is about to draw on.  Published rows are final
    and left untouched (the caller must not re-scan such a run).
    """
    cleared = 0.0
    for row in reservations_for(session, run.id, lock=True):
        if row.state == ReservationState.PUBLISHED:
            continue
        if row.state == ReservationState.HELD:
            cleared += row.amount
        session.delete(row)
    if cleared:
        shift_row.used = max(0.0, shift_row.used - cleared)
    session.flush()
    return cleared


def record_scan(session, run, items, shift_row):
    """Store the run's recall reservations; charge the shift exactly once.

    The caller clears any previous unpublished rows first (see
    ``clear_unpublished``), so this only inserts.  Only ``retest`` rows hold a
    deduction.
    """
    retained = 0.0
    for item in items:
        held = item['action'] == 'retest' and item['quota_used'] > 0
        if held:
            retained += item['quota_used']
        session.add(Reservation(run_id=run.id, shift=run.shift, part_id=item['part_id'],
                                bench_lot=item['bench_lot'], amount=item['quota_used'],
                                state=ReservationState.HELD if held else ReservationState.CLOSED))
    shift_row.used = min(shift_row.limit, max(0.0, shift_row.used) + retained)
    run.reserved = retained


def release(session, run):
    """Publish the run's held parts; their deductions are retained for good."""
    rows = reservations_for(session, run.id, [ReservationState.HELD], lock=True)
    for row in rows:
        row.state = ReservationState.PUBLISHED
    if rows:
        run.published_at = utc_stamp()
    return rows


def refund_held(session, run, shift_row):
    """Return every still-held deduction to the shift.  Returns the amount."""
    rows = reservations_for(session, run.id, [ReservationState.HELD], lock=True)
    returned = 0.0
    for row in rows:
        returned += row.amount
        row.state = ReservationState.REFUNDED
    if returned:
        shift_row.used = max(0.0, shift_row.used - returned)
        run.refunded = (run.refunded or 0.0) + returned
    return returned


def cancel(session, run, shift_row):
    """Withdraw a run; only never-published parts are returned.

    A withdrawn run is always terminated so it can never issue new orders,
    even if it had completed with some parts already published.  Published
    scores and deductions remain visible and spent.
    """
    refunded = refund_held(session, run, shift_row)
    run.status = RunStatus.CANCELLED
    run.cancelled_at = utc_stamp()
    return refunded
