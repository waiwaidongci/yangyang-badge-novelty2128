from enum import StrEnum


class Role(StrEnum):
    ADMIN = 'admin'
    ANALYST = 'analyst'
    VIEWER = 'viewer'


class RunStatus(StrEnum):
    QUEUED = 'queued'
    RUNNING = 'running'
    COMPLETED = 'completed'
    FAILED = 'failed'
    CANCELLED = 'cancelled'


class Decision(StrEnum):
    APPROVED = 'approved'
    REJECTED = 'rejected'


class ReservationState(StrEnum):
    # A recalled part whose single-part deduction is pre-taken but not yet issued.
    HELD = 'held'
    # Issued to the floor: the deduction is retained and can never be refunded.
    PUBLISHED = 'published'
    # Withdrawn before issue: the deduction went back to the shift allowance.
    REFUNDED = 'refunded'
    # The part was not recalled (or went to manual), so nothing is reserved.
    CLOSED = 'closed'
