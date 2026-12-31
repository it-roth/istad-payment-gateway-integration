"""Exercise the payment HTTP contract with isolated storage and provider fixtures."""
import hashlib
import hmac
import json
import time
from decimal import Decimal
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock
from uuid import uuid4

import httpx
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

import main
from core.config import settings
from models import Base
from services import order_client, payment_service, stripe_service


@pytest.mark.parametrize("method", ["BAKONG", "STRIPE"])
def test_status_and_order_confirmation_through_http(method, monkeypatch):
    order_id = str(uuid4())
    order = {"total": "0.50", "currency": "USD", "status": "PENDING"}
    confirmation_ids = []
    headers = {"Authorization": "Bearer checkout-fixture"}
    engine = create_engine("sqlite://", poolclass=StaticPool, connect_args={"check_same_thread": False})
    factory = sessionmaker(engine, expire_on_commit=False)
    monkeypatch.setattr(main, "init_db", lambda: Base.metadata.create_all(engine))
    monkeypatch.setattr(payment_service, "SessionLocal", factory)
    monkeypatch.setattr(stripe_service, "SessionLocal", factory)
    monkeypatch.setattr("routers.payment.verify_access_token", AsyncMock())
    monkeypatch.setattr(settings, "BAKONG_ACCOUNT_ID", "shop@bank")
    monkeypatch.setattr(settings, "BAKONG_MERCHANT_NAME", "Shop")
    monkeypatch.setattr(settings, "PAYMENT_SERVICE_TOKEN", "fixture-token")
    monkeypatch.setattr(settings, "STRIPE_WEBHOOK_SECRET", "fixture-signing-secret")
    monkeypatch.setattr(settings, "STRIPE_PUBLISHABLE_KEY", "pk_test_fixture")

    def spring_order(request):
        if request.method == "GET":
            assert request.url.path == f"/api/orders/{order_id}"
            assert request.headers["Authorization"] == headers["Authorization"]
            return httpx.Response(200, json=order)
        assert request.url.path == f"/api/orders/internal/{order_id}/payment-confirmed"
        assert request.headers["X-Payment-Service-Token"] == "fixture-token"
        payload = json.loads(request.content)
        assert Decimal(payload["amount"]) == Decimal(order["total"])
        assert payload["currency"] == order["currency"]
        confirmation_ids.append(payload["paymentId"])
        order["status"] = "PAID"
        return httpx.Response(200, json=order)

    transport = httpx.MockTransport(spring_order)
    monkeypatch.setattr(order_client, "httpx", SimpleNamespace(
        AsyncClient=lambda **kw: httpx.AsyncClient(transport=transport, **kw), RequestError=httpx.RequestError,
    ))
    stripe_client = MagicMock()
    stripe_client.v1.checkout.sessions.create.return_value = {
        "id": "cs_test_checkout", "client_secret": "fixture-client-secret",
    }
    monkeypatch.setattr(stripe_service, "_require_stripe_settings", lambda: stripe_client)

    with TestClient(main.app) as client:
        request = {"order_id": order_id, "method": method}
        assert client.post("/api/payments", json=request).status_code == 401
        assert client.post("/api/payments", headers=headers, json={**request, "amount": 1}).status_code == 422
        created = client.post("/api/payments", headers=headers, json=request)
        assert created.status_code == 201, created.text
        payment = created.json()
        assert payment["status"] == "PENDING"
        payment_id = payment["id"]
        path = f"/api/payments/{payment_id}"
        if method == "BAKONG":
            image = client.get(path + "/qr", headers=headers)
            assert image.status_code == 200 and image.content.startswith(b"\x89PNG")
            monkeypatch.setattr(payment_service.bakong_client, "post", AsyncMock(return_value={
                "responseCode": 0, "data": {"hash": "bank-ref", "toAccountId": "shop@bank",
                                            "currency": "USD", "amount": "0.50"},
            }))
        else:
            assert payment["stripe_ui_mode"] == "elements"
            assert client.get(path + "?result=success", headers=headers).json()["status"] == "PENDING"
            event = {"id": "evt_checkout", "type": "checkout.session.completed", "data": {"object": {
                "id": "cs_test_checkout", "payment_status": "paid", "payment_intent": "pi_test",
                "amount_total": 50, "currency": "usd", "metadata": {"order_id": order_id, "payment_id": payment_id},
            }}}
            body = json.dumps(event).encode()
            webhook = "/api/payments/webhooks/stripe"
            assert client.post(webhook, content=body).status_code == 400
            timestamp = str(int(time.time()))
            signature = hmac.new(settings.STRIPE_WEBHOOK_SECRET.encode(),
                                 timestamp.encode() + b"." + body, hashlib.sha256).hexdigest()
            assert client.post(webhook, content=body, headers={
                "Stripe-Signature": f"t={timestamp},v1={signature}",
            }).status_code == 200
        for _ in range(2):
            assert client.get(path, headers=headers).json()["status"] == "PAID"
        assert order["status"] == "PAID" and confirmation_ids == [payment_id]
        assert client.post("/api/payments", headers=headers, json=request).status_code == 409
    engine.dispose()
