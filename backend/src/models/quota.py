from sqlalchemy import Float, ForeignKey, String, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from src.config.database import Base


class ShiftBudget(Base):
    """One shift's false-recall allowance and how much of it is in use."""

    __tablename__ = 'shift_budgets'

    shift: Mapped[str] = mapped_column(String(64), primary_key=True)
    limit: Mapped[float] = mapped_column(Float)
    used: Mapped[float] = mapped_column(Float, default=0.0)


class Reservation(Base):
    """A recalled part's pre-deducted share, tied to the run that took it."""

    __tablename__ = 'quota_reservations'
    __table_args__ = (UniqueConstraint('run_id', 'part_id'),)

    id: Mapped[int] = mapped_column(primary_key=True)
    run_id: Mapped[int] = mapped_column(ForeignKey('analysis_runs.id'), index=True)
    shift: Mapped[str] = mapped_column(String(64), index=True)
    part_id: Mapped[str] = mapped_column(String(40))
    bench_lot: Mapped[str] = mapped_column(String(40), default='')
    amount: Mapped[float] = mapped_column(Float, default=0.0)
    state: Mapped[str] = mapped_column(String(16), default='held', index=True)
