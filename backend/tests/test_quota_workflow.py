"""Regression tests for the conformal-share quota workflow.

Run with:  cd backend && python -I -m pytest tests -q
"""

import os
import tempfile

import pytest

os.environ.setdefault('DATABASE_URL', f"sqlite:///{tempfile.mktemp(suffix='.db')}")
os.environ.setdefault('SEED_DEMO', 'false')

from sqlalchemy import select  # noqa: E402

from migrations.bootstrap import bootstrap  # noqa: E402
from src.config.database import Session  # noqa: E402
from src.constants.workflow import Decision, ReservationState, RunStatus  # noqa: E402
from src.domain.calibration import Calibration  # noqa: E402
from src.domain.project import analyze, demo_rows  # noqa: E402
from src.domain.quota import Allowance  # noqa: E402
from src.models.account import Account  # noqa: E402
from src.models.quota import Reservation, ShiftBudget  # noqa: E402
from src.models.review import Review  # noqa: E402
from src.models.run import Run  # noqa: E402
from src.schemas.reviews import ReviewCreate  # noqa: E402
from src.schemas.runs import RunCreate  # noqa: E402
from src.services import execution, reviews, runs  # noqa: E402
from src.services.catalog import add_dataset  # noqa: E402


@pytest.fixture(autouse=True)
def fresh_db():
    bootstrap()
    yield
    _drop_all()


def _drop_all():
    from src.config.database import Base, engine
    Base.metadata.drop_all(engine)


def seed_accounts():
    with Session.begin() as session:
        analyst = Account(email='a@x', role='analyst', password_hash='x')
        admin = Account(email='b@x', role='admin', password_hash='x')
        session.add_all([analyst, admin])
        session.flush()
        dataset = add_dataset(session, 'demo', demo_rows(), admin.id)
        return analyst.id, admin.id, dataset.id


def test_share_adds_one_to_numerator_and_denominator():
    calibration = Calibration((0.1, 0.2, 0.3, 0.4))  # n = 4
    # Score above every calibration part -> 0 exceeding, share = 1/5.
    assert calibration.share(0.9) == pytest.approx(1 / 5)
    # Score equal to two parts -> (2+1)/(4+1).
    assert calibration.share(0.3) == pytest.approx(3 / 5)
    assert calibration.share(0.0) == pytest.approx(5 / 5)


def test_demo_recalls_and_quota_use():
    result = analyze(demo_rows(), {'false_recall_alpha': 0.05, 'false_recall_budget': 0.20})
    items = result['tables'][0]['rows']
    recalled = [row for row in items if row['action'] == 'retest']
    assert {row['part_id'] for row in recalled} == {'PEN-01-04', 'PEN-01-09', 'PEN-02-04'}
    assert all(row['quota_used'] == 0.05 for row in recalled)
    assert result['metrics']['本批扣额'] == pytest.approx(0.15)
    assert result['metrics']['当班剩余额度'] == pytest.approx(0.05)
    manual = {row['part_id']: row['reason'] for row in items if row['action'] == 'manual'}
    assert manual == {'PEN-01-10': '缺少同系列参考样本', 'PEN-02-10': '缺少同系列参考样本'}


def test_short_budget_sends_parts_to_manual():
    result = analyze(demo_rows(), {'false_recall_alpha': 0.05, 'false_recall_budget': 0.04})
    assert result['metrics']['叫回复测'] == 0
    reasons = [row['reason'] for row in result['tables'][0]['rows']]
    assert '当班误叫回额度不足' in reasons


def test_allowance_refunds_non_recalls():
    allowance = Allowance(0.10)
    assert allowance.grant(0.05)
    allowance.refund(0.05)
    assert allowance.remaining == pytest.approx(0.10)
    assert allowance.used == pytest.approx(0.0)


def test_batches_share_one_shift_budget():
    analyst, admin, dataset_id = seed_accounts()

    def submit(label):
        with Session() as session:
            actor = session.get(Account, analyst)
            payload = RunCreate(label=label, dataset_id=dataset_id, shift='S1',
                                settings={'false_recall_alpha': 0.05, 'false_recall_budget': 0.20})
            return runs.create_run(session, payload, actor)['id']

    first = submit('batch-one')
    execution.run_next()
    second = submit('batch-two')
    execution.run_next()

    with Session() as session:
        # First batch keeps 0.15; only 0.05 remains so the second batch recalls one part.
        assert session.get(Run, first).reserved == pytest.approx(0.15)
        assert session.get(Run, second).reserved == pytest.approx(0.05)
        assert session.get(ShiftBudget, 'S1').used == pytest.approx(0.20)


def test_identical_trial_retry_does_not_double_charge():
    analyst, admin, dataset_id = seed_accounts()
    with Session() as session:
        actor = session.get(Account, analyst)
        payload = RunCreate(label='trial', dataset_id=dataset_id, shift='S1',
                            settings={'false_recall_alpha': 0.05, 'false_recall_budget': 0.20})
        rid = runs.create_run(session, payload, actor)['id']
        again = runs.create_run(session, payload, actor)['id']
        assert rid == again
    execution.run_next()
    with Session() as session:
        assert session.get(ShiftBudget, 'S1').used == pytest.approx(0.15)
    # Simulate a crash/requeue and re-run the same trial.
    with Session.begin() as session:
        session.get(Run, rid).status = RunStatus.QUEUED
    execution.run_next()
    with Session() as session:
        assert session.get(ShiftBudget, 'S1').used == pytest.approx(0.15)


def _computed_run():
    analyst, admin, dataset_id = seed_accounts()
    with Session() as session:
        actor = session.get(Account, analyst)
        payload = RunCreate(label='single', dataset_id=dataset_id, shift='S1',
                            settings={'false_recall_alpha': 0.05, 'false_recall_budget': 0.20})
        rid = runs.create_run(session, payload, actor)['id']
    execution.run_next()
    return rid


def test_approve_publishes_and_retains():
    rid = _computed_run()
    with Session() as session:
        admin = session.scalar(select(Account).where(Account.role == 'admin'))
        reviews.submit(session, rid, ReviewCreate(decision=Decision.APPROVED, note='确认复测'), admin)
    with Session() as session:
        states = {row.state for row in session.scalars(select(Reservation).where(Reservation.run_id == rid))}
        assert ReservationState.PUBLISHED in states
        assert session.get(ShiftBudget, 'S1').used == pytest.approx(0.15)
        assert session.get(Run, rid).published_at is not None


def test_reject_refunds_held_parts():
    rid = _computed_run()
    with Session() as session:
        admin = session.scalar(select(Account).where(Account.role == 'admin'))
        reviews.submit(session, rid, ReviewCreate(decision=Decision.REJECTED, note='需重新抽检'), admin)
    with Session() as session:
        assert session.get(ShiftBudget, 'S1').used == pytest.approx(0.0)
        assert {row.state for row in session.scalars(select(Reservation).where(Reservation.run_id == rid))} == {ReservationState.REFUNDED, ReservationState.CLOSED}


def test_cancel_after_approve_keeps_published_and_blocks_new_orders():
    rid = _computed_run()
    with Session() as session:
        admin = session.scalar(select(Account).where(Account.role == 'admin'))
        reviews.submit(session, rid, ReviewCreate(decision=Decision.APPROVED, note='确认复测'), admin)
    with Session() as session:
        analyst = session.scalar(select(Account).where(Account.role == 'analyst'))
        out = runs.cancel_run(session, rid, analyst)
        assert out['refunded_now'] == pytest.approx(0.0)
        assert out['status'] == RunStatus.CANCELLED
    with Session() as session:
        # Published deductions are retained even after withdrawal.
        assert session.get(ShiftBudget, 'S1').used == pytest.approx(0.15)
        assert session.get(Review, rid).decision == Decision.APPROVED.value
    with Session() as session:
        admin = session.scalar(select(Account).where(Account.role == 'admin'))
        with pytest.raises(Exception):
            reviews.submit(session, rid, ReviewCreate(decision=Decision.APPROVED, note='再次出单'), admin)


def test_cancel_before_release_refunds_all():
    rid = _computed_run()
    with Session() as session:
        analyst = session.scalar(select(Account).where(Account.role == 'analyst'))
        out = runs.cancel_run(session, rid, analyst)
        assert out['refunded_now'] == pytest.approx(0.15)
    with Session() as session:
        assert session.get(ShiftBudget, 'S1').used == pytest.approx(0.0)
