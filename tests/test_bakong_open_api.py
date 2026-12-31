import asyncio
import json
from datetime import datetime, timezone
from types import SimpleNamespace

import httpx
import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

import main
from core.config import settings
from models import BakongDailyUsage, Base
from services import bakong_client as provider


@pytest.fixture
def backend(monkeypatch):
    engine = create_engine("sqlite://", poolclass=StaticPool, connect_args={"check_same_thread": False})
    Base.metadata.create_all(engine)
    factory = sessionmaker(engine)
    monkeypatch.setattr(main, "init_db", lambda: None)
    monkeypatch.setattr(provider, "SessionLocal", factory)
    monkeypatch.setattr(provider.bakong_client, "base_url", "https://bank.example.test")
    monkeypatch.setattr(provider.bakong_client, "token", "fixture-token")
    monkeypatch.setattr(settings, "BAKONG_EMAIL", "merchant@example.test")
    monkeypatch.setattr(settings, "BAKONG_DAILY_REQUEST_LIMIT", 100)
    monkeypatch.setattr(settings, "PAYMENT_SERVICE_TOKEN", "internal-fixture")

    def install(handler):
        transport = httpx.MockTransport(handler)
        monkeypatch.setattr(provider, "httpx", SimpleNamespace(
            AsyncClient=lambda **kw: httpx.AsyncClient(transport=transport, **kw),
            RequestError=httpx.RequestError,
        ))

    yield factory, install
    engine.dispose()


def test_section_a_routes_use_the_expected_provider_contract(backend):
    _, install = backend
    md5 = "ab" * 16
    full_hash = "cd" * 32
    cases = [
        ("token/renew", "renew_token", {"email": "merchant@example.test"}),
        ("deeplinks/generate", "generate_deeplink_by_qr", {"qr": "fixture"}),
        ("transactions/md5", "check_transaction_by_md5", {"md5": md5}),
        ("transactions/hash", "check_transaction_by_hash", {"hash": full_hash}),
        ("transactions/short-hash", "check_transaction_by_short_hash", {"hash": "abcdef12", "amount": 1, "currency": "USD"}),
        ("accounts/check", "check_bakong_account", {"accountId": "shop@bank"}),
        ("transactions/instruction-ref", "check_transaction_by_instruction_ref", {"instructionRef": "fixture"}),
        ("transactions/external-ref", "check_transaction_by_external_ref", {"externalRef": "fixture"}),
        ("transactions/md5-list", "check_transaction_by_md5_list", [md5]),
        ("transactions/hash-list", "check_transaction_by_hash_list", [full_hash]),
    ]
    seen = []
    def upstream(request):
        seen.append((request.method, request.url.path, json.loads(request.content), request.headers.get("Authorization")))
        return httpx.Response(200, json={"responseCode": 0, "data": {}})
    install(upstream)
    with TestClient(main.app) as client:
        for route, endpoint, payload in cases:
            response = client.post("/api/v1/" + route, json=payload, headers={"X-Payment-Service-Token": "internal-fixture"})
            assert response.status_code == 200, response.text
            expected_token = None if endpoint == "renew_token" else "Bearer fixture-token"
            assert seen[-1] == ("POST", "/v1/" + endpoint, payload, expected_token)
        assert len(seen) == 10


def test_401_renewal_and_one_retry_fit_in_remaining_quota(backend):
    factory, install = backend
    today = datetime.now(timezone.utc).date()
    with factory.begin() as session:
        session.add(BakongDailyUsage(usage_date=today, request_count=97))
    calls = []
    def upstream(request):
        calls.append((request.url.path, request.headers.get("Authorization")))
        if request.url.path == "/v1/renew_token":
            return httpx.Response(200, json={"responseCode": 0, "data": {"token": "renewed"}})
        return httpx.Response(401, json={"message": "rejected"})

    install(upstream)
    def lookup():
        return asyncio.run(provider.bakong_client.post("/v1/check_transaction_by_md5", {"md5": "ab" * 16}))

    with pytest.raises(HTTPException) as rejected:
        lookup()
    assert rejected.value.status_code == 401
    assert calls == [
        ("/v1/check_transaction_by_md5", "Bearer fixture-token"),
        ("/v1/renew_token", None),
        ("/v1/check_transaction_by_md5", "Bearer renewed"),
    ]
    with pytest.raises(HTTPException) as exhausted:
        lookup()
    assert exhausted.value.status_code == 429 and len(calls) == 3
    with factory() as session:
        assert session.get(BakongDailyUsage, today).request_count == 100
