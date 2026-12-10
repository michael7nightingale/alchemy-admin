"""Change history. Declare a model with the mixin and pass it as ``Admin(audit_model=...)``."""

from datetime import datetime, timezone

from sqlalchemy import JSON, DateTime, String
from sqlalchemy.orm import Mapped, mapped_column


class AuditLogMixin:
    id: Mapped[int] = mapped_column(primary_key=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=lambda: datetime.now(timezone.utc))
    user: Mapped[str] = mapped_column(String(255), default="")
    action: Mapped[str] = mapped_column(String(50))
    view: Mapped[str] = mapped_column(String(100), index=True)
    object_id: Mapped[str] = mapped_column(String(255), index=True)
    label: Mapped[str] = mapped_column(String(255), default="")
    changes: Mapped[dict | None] = mapped_column(JSON, default=None)
