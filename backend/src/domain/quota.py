"""Pre-deduct per-part false-recall allowance from a shift-level budget."""

from dataclasses import dataclass, field

EPSILON = 1e-12


@dataclass
class Allowance:
    """Mutable view of one shift's remaining false-recall budget.

    ``limit`` is the budget of the whole shift; ``remaining`` is what other
    runs on the same shift leave available.  Each part pre-deducts ``alpha``
    before it is scored: a part that ends up recalled keeps its deduction,
    every other part gets it back.  ``reserved`` remembers the gross amount
    that was pre-deducted so the run can report what was returned.
    """

    remaining: float
    limit: float | None = None
    reserved: float = field(default=0.0)

    def __post_init__(self):
        if self.limit is None:
            self.limit = self.remaining
        self.remaining = max(0.0, float(self.remaining))
        self.limit = max(float(self.limit), self.remaining)

    def grant(self, amount):
        """Pre-deduct one part's share; refuse when the shift is short."""
        if self.remaining + EPSILON < amount:
            return False
        self.remaining = max(0.0, self.remaining - amount)
        self.reserved += amount
        return True

    def refund(self, amount):
        """Return a deduction that did not turn into a recall."""
        self.remaining = min(self.limit, self.remaining + amount)

    @property
    def used(self):
        """Deductions retained by recalls in this run."""
        return self.limit - self.remaining

    @property
    def refunded(self):
        """Gross pre-deductions that were handed back."""
        return max(0.0, self.reserved - self.used)
