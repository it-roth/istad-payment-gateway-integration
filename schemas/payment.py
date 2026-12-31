from datetime import datetime, timezone
from decimal import Decimal
from enum import Enum
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator


class PaymentStatus(str, Enum):
    PENDING = "PENDING"
    PAID = "PAID"
    FAILED = "FAILED"
    EXPIRED = "EXPIRED"


class CreatePaymentRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    order_id: str = Field(min_length=1, max_length=36)
    method: Literal["BAKONG", "STRIPE"] = "BAKONG"
    stripe_ui_mode: Literal["hosted_page", "embedded_page", "form", "elements"] | None = None

    @model_validator(mode="after")
    def validate_stripe_mode(self):
        if self.method == "STRIPE" and self.stripe_ui_mode is None:
            self.stripe_ui_mode = "elements"
        if self.method == "BAKONG" and self.stripe_ui_mode is not None:
            raise ValueError("stripe_ui_mode is only valid for Stripe payments")
        return self


class StripeEventData(BaseModel):
    object: dict[str, Any]


class StripeEventRequest(BaseModel):
    id: str = Field(min_length=1)
    type: str = Field(min_length=1)
    data: StripeEventData


class WebhookAcknowledgement(BaseModel):
    received: bool


class PaymentResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    order_id: str
    amount: Decimal
    currency: str
    method: str
    status: PaymentStatus
    receiver_name: str | None = None
    transaction_reference: str | None = None
    qr_md5: str | None = None
    bill_number: str
    expires_at: datetime
    stripe_ui_mode: str | None = None
    checkout_url: str | None = None
    client_secret: str | None = None
    publishable_key: str | None = None

    @field_validator("expires_at")
    @classmethod
    def ensure_utc_expiry(cls, value: datetime) -> datetime:
        if value.tzinfo is None:
            return value.replace(tzinfo=timezone.utc)
        return value.astimezone(timezone.utc)
