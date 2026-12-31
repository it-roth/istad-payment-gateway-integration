import asyncio
from datetime import timedelta
from decimal import Decimal
from unittest.mock import AsyncMock

import httpx
import pytest
from fastapi import HTTPException
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from models import Base
from services import payment_service as service
from services.bakong_client import BakongClient


@pytest.fixture
def database(monkeypatch):
    engine = create_engine("sqlite://")
    Base.metadata.create_all(engine)
    monkeypatch.setattr(service, "SessionLocal", sessionmaker(engine, expire_on_commit=False))
    monkeypatch.setattr(service.settings, "BAKONG_ACCOUNT_ID", "merchant@bank")
    monkeypatch.setattr(service.settings, "BAKONG_MERCHANT_NAME", "Merchant")
    yield
    engine.dispose()


def create(order, expired=True):
    payment = service.create_bakong_payment(order, "USD", Decimal("0.50"))
    if expired:
        with service.SessionLocal() as session:
            session.get(service.Payment, payment.id).expires_at = service._utcnow() - timedelta(seconds=1)
            session.commit()
    return payment


def check_status(payment_id):
    asyncio.run(service.check_pending_bakong_payments(payment_id))
    return service.get_payment(payment_id)


def paid_transaction():
    return {"hash": "bank-ref", "amount": "0.50", "currency": "USD", "toAccountId": "merchant@bank"}


def test_late_poll_finds_payment_and_blocks_replacement(database, monkeypatch):
    payment = create("order")
    lookup = AsyncMock(return_value={"responseCode": 0, "data": paid_transaction()})
    monkeypatch.setattr(service.bakong_client, "post", lookup)
    result = check_status(payment.id)
    assert (result.status, result.transaction_reference) == ("PAID", "bank-ref")
    with pytest.raises(HTTPException, match="already been paid"):
        create("order")


def test_outage_leaves_expired_qr_pending_and_rate_limited(database, monkeypatch):
    payment = create("order")
    lookup = AsyncMock(side_effect=HTTPException(503, "Unavailable"))
    monkeypatch.setattr(service.bakong_client, "post", lookup)
    with pytest.raises(HTTPException, match="Unavailable"):
        check_status(payment.id)
    assert check_status(payment.id).status == "PENDING"
    lookup.assert_awaited_once()
    with pytest.raises(HTTPException, match="pending payment"):
        create("order")


@pytest.mark.parametrize("expired, expected", [(False, "PENDING"), (True, "EXPIRED")])
def test_explicit_single_not_found(database, monkeypatch, expired, expected):
    payment = create("order", expired)
    response = httpx.Response(200, json={"responseCode": 1, "errorCode": 1, "data": None})
    result = BakongClient._handle_response(response, "/v1/check_transaction_by_md5")
    monkeypatch.setattr(service.bakong_client, "post", AsyncMock(return_value=result))
    assert check_status(payment.id).status == expected
    if expired:
        assert create("order", expired=False).id != payment.id


@pytest.mark.parametrize("customer_poll", [True, False])
def test_batch_uses_only_explicit_matching_results(database, monkeypatch, customer_poll):
    paid, unpaid, missing, mismatch = [create(f"order-{i}") for i in range(4)]
    lookup = AsyncMock(return_value={"responseCode": 0, "data": [
        {"md5": paid.qr_md5, "status": "SUCCESS", "data": paid_transaction()},
        {"md5": unpaid.qr_md5, "status": "NOT_FOUND", "data": None},
        {"md5": mismatch.qr_md5, "status": "SUCCESS", "data": {**paid_transaction(), "amount": 5}},
    ]})
    monkeypatch.setattr(service.bakong_client, "post", lookup)
    result = asyncio.run(service.check_pending_bakong_payments(paid.id if customer_poll else None))
    assert lookup.await_args.args[0] == "/v1/check_transaction_by_md5_list"
    assert result["checked"] == 4
    assert result["expired"] == 1
    assert result["reconciled_payment_ids"] == [paid.id]
    assert [service.get_payment(p.id).status for p in (paid, unpaid, missing, mismatch)] == [
        "PAID", "EXPIRED", "PENDING", "PENDING",
    ]
