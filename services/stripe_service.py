import logging
import uuid
from datetime import timedelta
from decimal import Decimal
from functools import lru_cache
from typing import Any

import stripe
from fastapi import HTTPException
from sqlalchemy import select, update
from sqlalchemy.exc import IntegrityError

from core.config import settings
from database import SessionLocal
from models import Payment, StripeWebhookEvent
from schemas.payment import PaymentResponse, StripeEventRequest
from services.payment_service import _utcnow, get_payment


logger = logging.getLogger(__name__)


@lru_cache(maxsize=2)
def _stripe_client(secret_key: str, api_version: str) -> stripe.StripeClient:
    return stripe.StripeClient(
        secret_key,
        stripe_version=api_version,
        max_network_retries=2,
    )


def _require_stripe_settings() -> stripe.StripeClient:
    if not settings.STRIPE_SECRET_KEY or not settings.STRIPE_PUBLISHABLE_KEY:
        raise HTTPException(status_code=503, detail="Stripe is not configured")
    if not settings.STRIPE_PUBLISHABLE_KEY.startswith("pk_"):
        raise HTTPException(status_code=503, detail="Invalid Stripe publishable key configuration")
    return _stripe_client(settings.STRIPE_SECRET_KEY, settings.STRIPE_API_VERSION)


def _minor_units(amount: Decimal, currency: str) -> int:
    if currency == "KHR" and amount != amount.to_integral_value():
        raise HTTPException(status_code=422, detail="Order amount must use whole riel")
    minor = amount * 100
    if minor != minor.to_integral_value():
        raise HTTPException(status_code=422, detail=f"Amount has too many decimal places for {currency}")
    return int(minor)


def _value(obj: Any, key: str, default: Any = None) -> Any:
    if isinstance(obj, dict):
        return obj.get(key, default)
    return getattr(obj, key, default)


def _response(payment: Payment, mode: str, **extra: Any) -> dict[str, Any]:
    result = PaymentResponse.model_validate(payment).model_dump(mode="json")
    result.update({"stripe_ui_mode": mode, "publishable_key": settings.STRIPE_PUBLISHABLE_KEY})
    result.update(extra)
    return result


def create_stripe_payment(
    order_id: str | None,
    currency: str,
    requested_amount: Decimal,
    ui_mode: str,
) -> dict[str, Any]:
    stripe_client = _require_stripe_settings()
    amount = Decimal(str(requested_amount))
    if not amount.is_finite() or amount <= 0:
        raise HTTPException(status_code=422, detail="amount must be a positive finite number")
    if currency == "USD" and amount < Decimal("0.50"):
        raise HTTPException(status_code=422, detail="Stripe minimum amount is 0.50 USD")
    amount_minor = _minor_units(amount, currency)
    order_id = order_id or f"TEST-{uuid.uuid4().hex[:12]}"
    payment_id = str(uuid.uuid4())
    now = _utcnow()
    payment = Payment(
        id=payment_id,
        order_id=order_id,
        amount=amount,
        currency=currency,
        method="STRIPE",
        status="PENDING",
        transaction_reference=None,
        qr_md5=None,
        qr_text=None,
        bill_number=f"ORDER-{order_id}",
        receiver_account="STRIPE",
        expires_at=now + timedelta(hours=24),
    )

    with SessionLocal() as session:
        if session.scalar(select(Payment.id).where(Payment.order_id == order_id, Payment.status == "PAID")):
            raise HTTPException(status_code=409, detail="This order has already been paid")
        if session.scalar(select(Payment.id).where(Payment.order_id == order_id, Payment.status == "PENDING")):
            raise HTTPException(status_code=409, detail="This order already has a pending payment")
        session.add(payment)
        try:
            session.commit()
        except IntegrityError as error:
            session.rollback()
            raise HTTPException(status_code=409, detail="This order already has a pending payment") from error
        session.refresh(payment)
        session.expunge(payment)

    metadata = {"payment_id": payment_id, "order_id": order_id}
    try:
        if ui_mode not in ("hosted_page", "embedded_page", "form", "elements"):
            raise HTTPException(status_code=422, detail="Unsupported Stripe UI mode")

        session_args: dict[str, Any] = {
            "mode": "payment",
            "ui_mode": ui_mode,
            "line_items": [{
                "quantity": 1,
                "price_data": {
                    "currency": currency.lower(),
                    "unit_amount": amount_minor,
                    "product_data": {"name": f"Order {order_id}"},
                },
            }],
            "metadata": metadata,
            "payment_intent_data": {"metadata": metadata},
        }
        if ui_mode in ("embedded_page", "form", "elements"):
            session_args.update({
                "return_url": f"{settings.STRIPE_RETURN_URL}?payment_id={payment_id}&session_id={{CHECKOUT_SESSION_ID}}&result=success",
            })
            if ui_mode == "embedded_page":
                session_args["redirect_on_completion"] = "if_required"
        else:
            session_args.update({
                "success_url": f"{settings.STRIPE_RETURN_URL}?payment_id={payment_id}&session_id={{CHECKOUT_SESSION_ID}}&result=success",
                "cancel_url": f"{settings.STRIPE_RETURN_URL}?payment_id={payment_id}&result=cancelled",
            })

        stripe_session = stripe_client.v1.checkout.sessions.create(
            session_args,
            {"idempotency_key": payment_id},
        )
        session_id = _value(stripe_session, "id")
        client_secret = _value(stripe_session, "client_secret")
        checkout_url = _value(stripe_session, "url")
        with SessionLocal() as session:
            stored = session.get(Payment, payment_id, with_for_update=True)
            if stored.status == "PENDING":
                stored.transaction_reference = session_id
            session.commit()
            session.refresh(stored)
            session.expunge(stored)
        return _response(
            stored,
            ui_mode,
            checkout_url=checkout_url,
            client_secret=client_secret,
        )
    except stripe.StripeError as error:
        logger.warning(
            "Stripe payment creation failed (type=%s code=%s request_id=%s message=%s)",
            type(error).__name__,
            error.code,
            error.request_id,
            error.user_message,
        )
        with SessionLocal() as session:
            stored = session.get(Payment, payment_id)
            if stored and stored.status == "PENDING":
                stored.status = "FAILED"
                session.commit()
        raise HTTPException(status_code=502, detail="Stripe could not create the payment") from error


def _cancel_provider_payment(stripe_client: stripe.StripeClient, reference: str | None) -> str:
    if reference and reference.startswith("cs_"):
        sessions = stripe_client.v1.checkout.sessions
        try:
            result = sessions.expire(reference)
        except stripe.InvalidRequestError:
            # A delayed webhook can leave an already-expired Session pending locally.
            result = sessions.retrieve(reference)
            if _value(result, "status") != "expired":
                raise
        expected_status = "expired"
    elif reference and reference.startswith("pi_"):
        result = stripe_client.v1.payment_intents.cancel(reference)
        expected_status = "canceled"
    else:
        raise HTTPException(status_code=409, detail="Stripe has no cancellable payment reference")

    if str(_value(result, "status", "")).lower() != expected_status:
        raise HTTPException(status_code=502, detail="Stripe did not confirm payment cancellation")
    return expected_status


def _update_pending_payment_status(payment_id: str, status: str) -> Payment:
    with SessionLocal() as session:
        session.execute(
            update(Payment)
            .where(Payment.id == payment_id, Payment.status == "PENDING")
            .values(status=status)
        )
        session.commit()
        payment = session.get(Payment, payment_id)
        if payment is None:
            raise HTTPException(status_code=404, detail="Payment not found")
        session.expunge(payment)
        return payment


def expire_stripe_payment(payment_id: str) -> Payment:
    payment = get_payment(payment_id)
    if (
        payment.method != "STRIPE"
        or payment.status != "PENDING"
        or payment.expires_at > _utcnow()
    ):
        return payment

    try:
        _cancel_provider_payment(_require_stripe_settings(), payment.transaction_reference)
    except stripe.StripeError as error:
        logger.warning("Stripe payment expiry failed (%s)", type(error).__name__)
        raise HTTPException(
            status_code=502,
            detail="Stripe could not confirm that the payment expired",
        ) from error

    return _update_pending_payment_status(payment_id, "EXPIRED")


def cancel_stripe_payment(payment_id: str) -> Payment:
    payment = get_payment(payment_id)
    if payment.method != "STRIPE":
        raise HTTPException(status_code=409, detail="Only Stripe payments can be cancelled here")
    if payment.status != "PENDING":
        return payment

    try:
        _cancel_provider_payment(_require_stripe_settings(), payment.transaction_reference)
    except stripe.StripeError as error:
        raise HTTPException(
            status_code=409,
            detail="Stripe could not confirm cancellation; wait for the payment webhook status",
        ) from error

    return _update_pending_payment_status(payment_id, "EXPIRED")


def _set_payment_status(
    event_id: str,
    event_type: str,
    payment_id: str | None,
    status: str | None,
    reference: str | None,
    order_id: str | None,
    amount_minor: int | None,
    currency: str | None,
) -> None:
    with SessionLocal() as session:
        if session.get(StripeWebhookEvent, event_id):
            return
        event = StripeWebhookEvent(id=event_id, event_type=event_type)
        session.add(event)
        try:
            session.flush()
        except IntegrityError:
            session.rollback()
            return
        if status is None:
            session.commit()
            return
        if not payment_id:
            logger.warning("Recording Stripe event without payment_id metadata")
            session.commit()
            return
        payment = session.get(Payment, payment_id, with_for_update=True)
        if payment is None or payment.method != "STRIPE":
            logger.warning("Recording Stripe event for unknown local payment")
            session.commit()
            return
        if status == "PAID":
            if (
                order_id != payment.order_id
                or amount_minor != _minor_units(payment.amount, payment.currency)
                or currency != payment.currency.lower()
            ):
                logger.error("Ignoring Stripe success event with mismatched order, amount, or currency")
                session.commit()
                return
            duplicate = session.scalar(select(Payment.id).where(
                Payment.order_id == payment.order_id,
                Payment.status == "PAID",
                Payment.id != payment_id,
            ))
            if duplicate:
                payment.status = "FAILED"
                session.commit()
                logger.error("Stripe payment succeeded for an order already marked paid")
                return
        if payment.status == "PAID":
            session.commit()
            return
        payment.status = status
        if reference:
            payment.transaction_reference = reference
        try:
            session.commit()
        except IntegrityError:
            session.rollback()
            logger.error("Concurrent duplicate paid status blocked by the database")


def handle_stripe_webhook(payload: bytes, signature: str | None) -> dict[str, Any]:
    if not settings.STRIPE_WEBHOOK_SECRET:
        raise HTTPException(status_code=503, detail="Stripe webhook is not configured")
    if not signature:
        raise HTTPException(status_code=400, detail="Missing Stripe-Signature header")
    try:
        stripe.WebhookSignature.verify_header(payload.decode("utf-8"), signature, settings.STRIPE_WEBHOOK_SECRET,
                                              tolerance=stripe.Webhook.DEFAULT_TOLERANCE)
        event = StripeEventRequest.model_validate_json(payload)
    except (ValueError, stripe.SignatureVerificationError) as error:
        raise HTTPException(status_code=400, detail="Invalid Stripe webhook signature or payload") from error

    event_id = event.id
    event_type = event.type
    obj = event.data.object
    metadata = _value(obj, "metadata", {}) or {}
    payment_id = _value(metadata, "payment_id")
    order_id = _value(metadata, "order_id")
    status: str | None = None
    reference = _value(obj, "id")
    amount_minor = _value(obj, "amount_total")
    currency = _value(obj, "currency")

    if event_type == "checkout.session.completed":
        if _value(obj, "payment_status") == "paid":
            status = "PAID"
        reference = _value(obj, "payment_intent") or reference
    elif event_type == "checkout.session.async_payment_succeeded":
        status = "PAID"
        reference = _value(obj, "payment_intent") or reference
    elif event_type == "checkout.session.async_payment_failed":
        status = "FAILED"
    elif event_type == "checkout.session.expired":
        status = "EXPIRED"
    elif event_type == "payment_intent.succeeded":
        status = "PAID"
        amount_minor = _value(obj, "amount_received") or _value(obj, "amount")
    intent = _value(obj, "payment_intent")
    if isinstance(intent, dict):
        reference = intent.get("id") or reference
    _set_payment_status(
        str(event_id),
        str(event_type),
        str(payment_id) if payment_id else None,
        status,
        str(reference) if reference else None,
        str(order_id) if order_id else None,
        int(amount_minor) if amount_minor is not None else None,
        str(currency).lower() if currency else None,
    )
    confirmed_payment_id = None
    if payment_id and status == "PAID" and order_id and amount_minor is not None and currency:
        with SessionLocal() as session:
            payment = session.get(Payment, str(payment_id))
            if (
                payment is not None
                and payment.status == "PAID"
                and payment.order_id == str(order_id)
                and int(amount_minor) == _minor_units(payment.amount, payment.currency)
                and str(currency).lower() == payment.currency.lower()
            ):
                confirmed_payment_id = payment.id
    return {
        "received": True,
        "payment_id": confirmed_payment_id,
    }