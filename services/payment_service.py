import io
import uuid
from datetime import datetime, timedelta, timezone
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP
from typing import Any

import qrcode
from fastapi import HTTPException
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError

from core.config import settings
from database import SessionLocal
from khqr.generate import generate
from models import Payment
from services.bakong_client import bakong_client


def _utcnow() -> datetime:
    return datetime.now(timezone.utc).replace(tzinfo=None)


def create_bakong_payment(
    order_id: str | None,
    currency: str,
    requested_amount: Decimal,
) -> Payment:
    if not settings.BAKONG_ACCOUNT_ID:
        raise HTTPException(status_code=503, detail="BAKONG_ACCOUNT_ID is not configured")
    if not settings.BAKONG_MERCHANT_NAME.strip():
        raise HTTPException(status_code=503, detail="BAKONG_MERCHANT_NAME must match the Bakong account name")
    merchant_name = settings.BAKONG_MERCHANT_NAME.strip()
    if not merchant_name.isascii() or len(merchant_name) > 99:
        raise HTTPException(status_code=503, detail="BAKONG_MERCHANT_NAME must be at most 99 ASCII characters")

    amount = Decimal(str(requested_amount))
    if not amount.is_finite() or amount <= 0:
        raise HTTPException(status_code=422, detail="amount must be a positive finite number")
    if currency not in ("USD", "KHR"):
        raise HTTPException(status_code=422, detail="Currency must be KHR or USD")
    payment_precision = Decimal("1") if currency == "KHR" else Decimal("0.01")
    rounded_amount = amount.quantize(payment_precision, rounding=ROUND_HALF_UP)
    if amount != rounded_amount:
        raise HTTPException(
            status_code=422,
            detail=f"Order amount has too many decimal places for {currency}",
        )
    order_id = order_id or f"TEST-{uuid.uuid4().hex[:12]}"
    amount = rounded_amount

    payment_uuid = uuid.uuid4()
    payment_id = str(payment_uuid)
    bill_number = f"ORDER-{payment_uuid.hex[:19]}"
    expires_at = _utcnow() + timedelta(minutes=15)
    expires_ms = int(expires_at.replace(tzinfo=timezone.utc).timestamp() * 1000)
    qr_text, qr_md5, _, _ = generate(
        account_id=settings.BAKONG_ACCOUNT_ID,
        currency=currency,
        amount=amount,
        bill_number=bill_number,
        expires_at=expires_ms,
        merchant_name=merchant_name,
    )

    payment = Payment(
        id=payment_id,
        order_id=order_id,
        amount=amount,
        currency=currency,
        method="BAKONG",
        status="PENDING",
        qr_md5=qr_md5,
        qr_text=qr_text,
        bill_number=bill_number,
        receiver_account=settings.BAKONG_ACCOUNT_ID,
        expires_at=expires_at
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
    return payment


def get_payment(payment_id: str) -> Payment:
    with SessionLocal() as session:
        payment = session.get(Payment, payment_id)
        if not payment:
            raise HTTPException(status_code=404, detail="Payment not found")
        session.expunge(payment)
        return payment


def qr_png(payment_id: str) -> bytes:
    payment = get_payment(payment_id)
    if not payment.qr_text:
        raise HTTPException(status_code=404, detail="KHQR is not available")
    if payment.status == "EXPIRED" or payment.expires_at <= _utcnow():
        raise HTTPException(status_code=410, detail="KHQR has expired")

    output = io.BytesIO()
    qrcode.make(payment.qr_text).save(output, format="PNG")
    return output.getvalue()


def _find_transaction_value(response: Any, keys: tuple[str, ...]) -> Any:
    if isinstance(response, dict):
        for key in keys:
            if key in response:
                return response[key]
        for nested in response.values():
            value = _find_transaction_value(nested, keys)
            if value is not None:
                return value
    elif isinstance(response, list):
        for nested in response:
            value = _find_transaction_value(nested, keys)
            if value is not None:
                return value
    return None


def _payment_matches_transaction(payment: Any, transaction: dict) -> bool:
    receiver = _find_transaction_value(
        transaction,
        ("receiverAccountId", "receiverAccount", "toAccountId", "accountId"),
    )
    currency = _find_transaction_value(transaction, ("currency", "currencyCode"))
    amount = _find_transaction_value(transaction, ("amount", "transactionAmount"))
    currency_code = {"KHR": "116", "USD": "840"}.get(payment.currency)
    if (
        receiver is None
        or str(receiver).lower() != payment.receiver_account.lower()
        or currency is None
        or str(currency).upper() not in (payment.currency, currency_code)
        or amount is None
    ):
        return False
    try:
        return Decimal(str(amount)) == payment.amount
    except InvalidOperation:
        return False


def _claim_checks(checked_at: datetime, payment_id: str | None = None) -> list[Payment]:
    cutoff = checked_at - timedelta(seconds=settings.BAKONG_MIN_CHECK_INTERVAL_SECONDS)
    query = select(Payment).where(
        Payment.method == "BAKONG",
        Payment.status == "PENDING",
        Payment.qr_md5.is_not(None),
        Payment.last_bakong_check_at.is_(None) | (Payment.last_bakong_check_at <= cutoff),
    )
    with SessionLocal() as session:
        rows = []
        if payment_id is not None:
            primary = session.scalar(query.where(Payment.id == payment_id).with_for_update(skip_locked=True))
            if primary is None:
                return []
            rows.append(primary)
            query = query.where(Payment.id != payment_id)
        rows.extend(session.scalars(
            query.order_by(Payment.last_bakong_check_at.asc().nulls_first(), Payment.id)
            .limit(50 - len(rows)).with_for_update(skip_locked=True)
        ))
        for payment in rows:
            payment.last_bakong_check_at = checked_at
        session.commit()
        for payment in rows:
            session.expunge(payment)
        return rows


def _reconcile(payment: Payment, outcome: str, transaction: Any, checked_at: datetime) -> str | None:
    reference = None
    if outcome == "SUCCESS" and isinstance(transaction, dict):
        if not _payment_matches_transaction(payment, transaction):
            return None
        reference = _find_transaction_value(transaction, ("hash", "transactionHash", "externalRef", "instructionRef"))
        if not reference:
            return None
        status = "PAID"
    elif outcome in ("NOT_FOUND", "FAILED") and checked_at >= payment.expires_at:
        # A negative lookup started before expiry cannot authorize a replacement QR.
        status = "EXPIRED" if outcome == "NOT_FOUND" else "FAILED"
    else:
        return None

    with SessionLocal() as session:
        stored = session.get(Payment, payment.id, with_for_update=True)
        if stored is None or stored.status != "PENDING" or stored.last_bakong_check_at != checked_at:
            return None
        stored.status = status
        if reference:
            stored.transaction_reference = str(reference)
        session.commit()
        return status


async def check_pending_bakong_payments(payment_id: str | None = None) -> dict:
    checked_at = _utcnow()
    selected = _claim_checks(checked_at, payment_id)
    by_md5 = {payment.qr_md5: payment for payment in selected}
    reconciled = []
    expired = 0
    if payment_id is not None and len(selected) == 1:
        payment = selected[0]
        result = await bakong_client.post("/v1/check_transaction_by_md5", {"md5": payment.qr_md5})
        if not isinstance(result, dict):
            raise HTTPException(status_code=502, detail="Invalid Bakong transaction response")
        code = str(result.get("responseCode"))
        outcome = "SUCCESS" if code == "0" else ""
        if code == "1":
            outcome = {"1": "NOT_FOUND", "3": "FAILED"}.get(str(result.get("errorCode")), "")
        status = _reconcile(payment, outcome, result.get("data"), checked_at)
        if status == "PAID":
            reconciled.append(payment.id)
        elif status == "EXPIRED":
            expired = 1
    elif by_md5:
        result = await bakong_client.post("/v1/check_transaction_by_md5_list", list(by_md5))
        if (not isinstance(result, dict) or str(result.get("responseCode")) != "0"
                or not isinstance(result.get("data"), list)):
            raise HTTPException(status_code=502, detail="Invalid Bakong batch response")
        for record in result["data"]:
            if not isinstance(record, dict):
                continue
            payment = by_md5.get(str(record.get("md5", "")).lower())
            if payment is None:
                continue
            status = _reconcile(payment, record.get("status", ""), record.get("data"), checked_at)
            if status == "PAID":
                reconciled.append(payment.id)
            elif status == "EXPIRED":
                expired += 1
    return {
        "checked": len(by_md5),
        "expired": expired,
        "reconciled_payment_ids": reconciled,
        "next_check_after_seconds": settings.BAKONG_MIN_CHECK_INTERVAL_SECONDS,
    }
