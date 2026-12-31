import asyncio
import hmac
from datetime import datetime, timezone
from decimal import Decimal

from fastapi import APIRouter, Depends, Header, HTTPException, Request, Response
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer

from core.config import settings
from models import Payment
from schemas.payment import CreatePaymentRequest, PaymentResponse, WebhookAcknowledgement
from schemas.bakong import BakongAPIResponse, BakongBatchCheckResponse
from services.payment_service import (
    check_pending_bakong_payments,
    create_bakong_payment,
    get_payment,
    qr_png
)
from services.stripe_service import (
    cancel_stripe_payment,
    create_stripe_payment,
    expire_stripe_payment,
    handle_stripe_webhook,
)
from services.order_client import confirm_order_payment, get_order
from services.iam_client import verify_access_token
from services.deeplink_service import generate_deeplink


router = APIRouter(prefix="/api/payments", tags=["Payments"])
bearer_scheme = HTTPBearer()


def _payment_response(payment: Payment) -> PaymentResponse:
    response = PaymentResponse.model_validate(payment)
    if payment.method == "BAKONG":
        response.receiver_name = settings.BAKONG_MERCHANT_NAME.strip() or None
    return response


@router.post("", response_model=PaymentResponse, status_code=201)
async def create_payment(
    request: CreatePaymentRequest,
    credentials: HTTPAuthorizationCredentials = Depends(bearer_scheme),
):
    bearer_token = f"Bearer {credentials.credentials}"
    await verify_access_token(bearer_token)
    order = await get_order(request.order_id, bearer_token)
    if order["status"] != "PENDING":
        raise HTTPException(status_code=409, detail="Order is not awaiting payment")

    amount = Decimal(order["amount"])
    currency = order["currency"]
    if request.method == "STRIPE":
        stripe_payment = await asyncio.to_thread(
            create_stripe_payment,
            request.order_id,
            currency,
            amount,
            request.stripe_ui_mode or "elements",
        )
        return PaymentResponse.model_validate(stripe_payment)
    payment = await asyncio.to_thread(create_bakong_payment, request.order_id, currency, amount)
    return _payment_response(payment)


@router.get("/{payment_id}", response_model=PaymentResponse)
async def payment_status(
    payment_id: str,
    credentials: HTTPAuthorizationCredentials = Depends(bearer_scheme),
):
    bearer_token = f"Bearer {credentials.credentials}"
    await verify_access_token(bearer_token)
    payment = await asyncio.to_thread(get_payment, payment_id)
    order = await get_order(payment.order_id, bearer_token)
    if payment.method == "STRIPE":
        payment = await asyncio.to_thread(expire_stripe_payment, payment_id)
    else:
        if payment.status == "PENDING":
            result = await check_pending_bakong_payments(payment_id)
            for other_id in result["reconciled_payment_ids"]:
                if other_id != payment_id:
                    other = await asyncio.to_thread(get_payment, other_id)
                    await confirm_order_payment(other)
            payment = await asyncio.to_thread(get_payment, payment_id)
    if payment.status == "PAID" and order["status"] != "PAID":
        await confirm_order_payment(payment)
    return _payment_response(payment)


@router.post("/{payment_id}/cancel", response_model=PaymentResponse)
async def cancel_payment(
    payment_id: str,
    credentials: HTTPAuthorizationCredentials = Depends(bearer_scheme),
):
    bearer_token = f"Bearer {credentials.credentials}"
    await verify_access_token(bearer_token)
    payment = await asyncio.to_thread(get_payment, payment_id)
    await get_order(payment.order_id, bearer_token)
    payment = await asyncio.to_thread(cancel_stripe_payment, payment_id)
    if payment.status == "PAID":
        await confirm_order_payment(payment)
    return _payment_response(payment)


@router.get(
    "/{payment_id}/qr",
    response_class=Response,
    responses={200: {"content": {"image/png": {"schema": {"type": "string", "format": "binary"}}}}},
)
async def payment_qr(
    payment_id: str,
    credentials: HTTPAuthorizationCredentials = Depends(bearer_scheme),
):
    bearer_token = f"Bearer {credentials.credentials}"
    await verify_access_token(bearer_token)
    payment = await asyncio.to_thread(get_payment, payment_id)
    await get_order(payment.order_id, bearer_token)
    return Response(content=qr_png(payment_id), media_type="image/png")


@router.post("/{payment_id}/deeplink", response_model=BakongAPIResponse)
async def payment_deeplink(
    payment_id: str,
    credentials: HTTPAuthorizationCredentials = Depends(bearer_scheme),
):
    bearer_token = f"Bearer {credentials.credentials}"
    await verify_access_token(bearer_token)
    payment = await asyncio.to_thread(get_payment, payment_id)
    await get_order(payment.order_id, bearer_token)
    if payment.method != "BAKONG":
        raise HTTPException(status_code=409, detail="A Bakong deeplink is only available for KHQR payments")
    if payment.status != "PENDING":
        raise HTTPException(status_code=409, detail="Payment is no longer pending")
    if payment.expires_at <= datetime.now(timezone.utc).replace(tzinfo=None):
        raise HTTPException(status_code=410, detail="KHQR has expired")
    if not payment.qr_text:
        raise HTTPException(status_code=404, detail="KHQR is not available")
    return await generate_deeplink({"qr": payment.qr_text})


@router.post("/internal/check-bakong-list", response_model=BakongBatchCheckResponse)
async def check_bakong_list(
    service_token: str | None = Header(default=None, alias="X-Payment-Service-Token"),
):
    if not settings.PAYMENT_SERVICE_TOKEN:
        raise HTTPException(status_code=503, detail="PAYMENT_SERVICE_TOKEN is not configured")
    if service_token is None or not hmac.compare_digest(service_token, settings.PAYMENT_SERVICE_TOKEN):
        raise HTTPException(status_code=401, detail="Invalid payment service credentials")
    result = await check_pending_bakong_payments()
    for payment_id in result["reconciled_payment_ids"]:
        payment = await asyncio.to_thread(get_payment, payment_id)
        if payment.status == "PAID":
            await confirm_order_payment(payment)
    return result


stripe_router = APIRouter(tags=["Stripe"])


@stripe_router.post("/api/stripe/webhook", response_model=WebhookAcknowledgement)
@stripe_router.post("/api/payments/webhooks/stripe", response_model=WebhookAcknowledgement)
async def stripe_webhook(
    request: Request,
    stripe_signature: str | None = Header(default=None, alias="Stripe-Signature"),
):
    result = await asyncio.to_thread(handle_stripe_webhook, await request.body(), stripe_signature)
    payment_id = result.get("payment_id")
    if payment_id:
        payment = await asyncio.to_thread(get_payment, payment_id)
        await confirm_order_payment(payment)
    return {"received": result["received"]}


