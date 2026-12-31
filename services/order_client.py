from decimal import Decimal, InvalidOperation
from typing import Any

import httpx
from fastapi import HTTPException

from core.config import settings
from models import Payment


async def get_order(order_id: str, bearer_token: str) -> dict[str, Any]:
    if not bearer_token.startswith("Bearer ") or len(bearer_token) <= 7:
        raise HTTPException(status_code=401, detail="A valid Bearer token is required")

    try:
        async with httpx.AsyncClient(timeout=10.0) as client:
            response = await client.get(
                f"{settings.ORDER_SERVICE_URL.rstrip('/')}/api/orders/{order_id}",
                headers={"Authorization": bearer_token},
            )
    except httpx.RequestError as error:
        raise HTTPException(status_code=502, detail="Order Service is unavailable") from error

    if response.status_code in (401, 403, 404):
        raise HTTPException(status_code=response.status_code, detail="Order is unavailable to this user")
    if response.is_error:
        raise HTTPException(status_code=502, detail="Order Service could not retrieve the order")

    try:
        order = response.json()
        amount = Decimal(str(order["total"]))
        currency = str(order["currency"]).upper()
        status = str(order["status"]).upper()
    except (ValueError, KeyError, TypeError, InvalidOperation) as error:
        raise HTTPException(status_code=502, detail="Order Service returned an invalid order response") from error

    if not amount.is_finite() or amount <= 0 or currency not in ("USD", "KHR"):
        raise HTTPException(status_code=502, detail="Order Service returned invalid payment details")
    return {"amount": amount, "currency": currency, "status": status}


async def confirm_order_payment(payment: Payment) -> None:
    if not settings.PAYMENT_SERVICE_TOKEN:
        raise HTTPException(status_code=503, detail="PAYMENT_SERVICE_TOKEN is not configured")

    payload = {
        "paymentId": payment.id,
        "amount": str(payment.amount),
        "currency": payment.currency,
    }
    try:
        async with httpx.AsyncClient(timeout=10.0) as client:
            response = await client.post(
                f"{settings.ORDER_SERVICE_URL.rstrip('/')}/api/orders/internal/{payment.order_id}/payment-confirmed",
                json=payload,
                headers={"X-Payment-Service-Token": settings.PAYMENT_SERVICE_TOKEN},
            )
    except httpx.RequestError as error:
        raise HTTPException(status_code=502, detail="Could not notify Order Service of the payment") from error

    if response.is_error:
        raise HTTPException(status_code=502, detail="Order Service rejected the payment confirmation")
