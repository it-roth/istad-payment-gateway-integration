from datetime import date, datetime, timezone
from decimal import Decimal

from sqlalchemy import DateTime, Index, Numeric, String, Text, text
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column


def _utcnow() -> datetime:
    return datetime.now(timezone.utc).replace(tzinfo=None)


class Base(DeclarativeBase):
    pass


class Payment(Base):
    __tablename__ = "payments"
    __table_args__ = (
        Index(
            "uq_active_payment_per_order",
            "order_id",
            unique=True,
            postgresql_where=text("status IN ('PENDING', 'PAID')"),
            sqlite_where=text("status IN ('PENDING', 'PAID')"),
        ),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    order_id: Mapped[str] = mapped_column(String(36), index=True)
    amount: Mapped[Decimal] = mapped_column(Numeric(18, 2))
    currency: Mapped[str] = mapped_column(String(3))
    method: Mapped[str] = mapped_column(String(16))
    status: Mapped[str] = mapped_column(String(16), default="PENDING", index=True)
    transaction_reference: Mapped[str | None] = mapped_column(String(255), nullable=True)
    qr_md5: Mapped[str | None] = mapped_column(String(32), nullable=True)
    qr_text: Mapped[str | None] = mapped_column(Text, nullable=True)
    bill_number: Mapped[str] = mapped_column(String(64))
    receiver_account: Mapped[str] = mapped_column(String(255))
    expires_at: Mapped[datetime] = mapped_column(DateTime)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=_utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=_utcnow, onupdate=_utcnow)
    last_bakong_check_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)


class BakongDailyUsage(Base):
    __tablename__ = "bakong_daily_usage"

    usage_date: Mapped[date] = mapped_column(primary_key=True)
    request_count: Mapped[int] = mapped_column(default=0)


class StripeWebhookEvent(Base):
    __tablename__ = "stripe_webhook_events"

    id: Mapped[str] = mapped_column(String(255), primary_key=True)
    event_type: Mapped[str] = mapped_column(String(128))
    received_at: Mapped[datetime] = mapped_column(DateTime, default=_utcnow)
