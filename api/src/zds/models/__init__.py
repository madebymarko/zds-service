"""SQLAlchemy models.

Importing this package registers every table on ``Base.metadata``, which is what
Alembic autogenerate reads.
"""

from zds.models.base import Base
from zds.models.billing import (
    FaultReport,
    FeeSchedule,
    Invoice,
    InvoiceLine,
    PartReplaced,
    Quote,
)
from zds.models.faults import Fault, FaultTransition
from zds.models.feedback import Feedback, FeedbackSubject
from zds.models.notifications import NotificationOutbox, OtpCode, PushSubscription
from zds.models.org import Client, Installation, Site, TechnicianSkill, User

__all__ = [
    "Base",
    "Client",
    "Fault",
    "FaultReport",
    "FaultTransition",
    "FeeSchedule",
    "Feedback",
    "FeedbackSubject",
    "Installation",
    "Invoice",
    "InvoiceLine",
    "NotificationOutbox",
    "OtpCode",
    "PartReplaced",
    "PushSubscription",
    "Quote",
    "Site",
    "TechnicianSkill",
    "User",
]
