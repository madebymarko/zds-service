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
from zds.models.installations import InstallationReport
from zds.models.job_cards import JobCard
from zds.models.messages import ClientMessage
from zds.models.notifications import NotificationOutbox, OtpCode, PushSubscription
from zds.models.org import (
    Client,
    Installation,
    InstallationSource,
    Site,
    TechnicianSkill,
    User,
)

__all__ = [
    "Base",
    "Client",
    "ClientMessage",
    "Fault",
    "FaultReport",
    "FaultTransition",
    "FeeSchedule",
    "Feedback",
    "FeedbackSubject",
    "Installation",
    "InstallationReport",
    "InstallationSource",
    "Invoice",
    "InvoiceLine",
    "JobCard",
    "NotificationOutbox",
    "OtpCode",
    "PartReplaced",
    "PushSubscription",
    "Quote",
    "Site",
    "TechnicianSkill",
    "User",
]
