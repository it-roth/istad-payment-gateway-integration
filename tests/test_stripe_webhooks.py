import hashlib
import hmac
import json
import time
import unittest
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from unittest.mock import patch

from fastapi import HTTPException
from sqlalchemy import create_engine, select
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from core.config import settings
from models import Base, Payment, StripeWebhookEvent
from services.stripe_service import handle_stripe_webhook


class StripeWebhookTests(unittest.TestCase):
    secret = "whsec_unit_test_only"

    def setUp(self):
        self.engine = create_engine(
            "sqlite://",
            connect_args={"check_same_thread": False},
            poolclass=StaticPool,
        )
        Base.metadata.create_all(self.engine)
        self.session_factory = sessionmaker(bind=self.engine, expire_on_commit=False)
        self.session_patch = patch("services.stripe_service.SessionLocal", self.session_factory)
        self.session_patch.start()
        self.settings_patch = patch.object(settings, "STRIPE_WEBHOOK_SECRET", self.secret)
        self.settings_patch.start()
        self.payment_id = "payment-test-1"
        self.order_id = "order-test-1"
        self._create_payment(self.payment_id, self.order_id)

    def tearDown(self):
        self.settings_patch.stop()
        self.session_patch.stop()
        self.engine.dispose()

    def _create_payment(self, payment_id, order_id):
        with self.session_factory() as session:
            session.add(Payment(
                id=payment_id,
                order_id=order_id,
                amount=Decimal("0.50"),
                currency="USD",
                method="STRIPE",
                status="PENDING",
                bill_number=f"ORDER-{order_id}",
                receiver_account="STRIPE",
                expires_at=datetime.now(timezone.utc).replace(tzinfo=None) + timedelta(hours=1),
            ))
            session.commit()

    def _event(self, event_type, obj, event_id="evt-test-1"):
        return {
            "id": event_id,
            "object": "event",
            "api_version": "2026-03-25.dahlia",
            "created": int(time.time()),
            "data": {"object": obj},
            "livemode": False,
            "type": event_type,
        }

    def _deliver(self, event):
        payload = json.dumps(event, separators=(",", ":")).encode()
        timestamp = int(time.time())
        signed_payload = f"{timestamp}.{payload.decode()}".encode()
        signature = hmac.new(
            self.secret.encode(),
            signed_payload,
            hashlib.sha256,
        ).hexdigest()
        return handle_stripe_webhook(
            payload,
            f"t={timestamp},v1={signature}",
        )

    def _checkout_object(self, **overrides):
        obj = {
            "id": "cs_test_checkout",
            "object": "checkout.session",
            "payment_intent": "pi_test_payment",
            "payment_status": "paid",
            "amount_total": 50,
            "currency": "usd",
            "metadata": {
                "payment_id": self.payment_id,
                "order_id": self.order_id,
            },
        }
        obj.update(overrides)
        return obj

    def _payment_status(self):
        with self.session_factory() as session:
            payment = session.get(Payment, self.payment_id)
            return payment.status, payment.transaction_reference

    def test_signed_success_event_marks_matching_payment_paid(self):
        result = self._deliver(self._event(
            "checkout.session.completed",
            self._checkout_object(),
        ))

        self.assertEqual(result["payment_id"], self.payment_id)
        self.assertEqual(self._payment_status(), ("PAID", "pi_test_payment"))

    def test_signed_payment_intent_success_marks_matching_payment_paid(self):
        intent = {
            "id": "pi_test_payment",
            "object": "payment_intent",
            "amount_received": 50,
            "currency": "usd",
            "metadata": {
                "payment_id": self.payment_id,
                "order_id": self.order_id,
            },
        }

        result = self._deliver(self._event("payment_intent.succeeded", intent))

        self.assertEqual(result["payment_id"], self.payment_id)
        self.assertEqual(self._payment_status(), ("PAID", "pi_test_payment"))

    def test_success_event_with_wrong_amount_does_not_pay(self):
        result = self._deliver(self._event(
            "checkout.session.completed",
            self._checkout_object(amount_total=51),
        ))

        self.assertIsNone(result["payment_id"])
        self.assertEqual(self._payment_status()[0], "PENDING")

    def test_success_event_with_wrong_order_or_currency_does_not_pay(self):
        mismatches = (
            {"metadata": {"payment_id": self.payment_id, "order_id": "another-order"}},
            {"currency": "eur"},
        )

        for index, mismatch in enumerate(mismatches):
            with self.subTest(mismatch=mismatch):
                result = self._deliver(self._event(
                    "checkout.session.completed",
                    self._checkout_object(**mismatch),
                    f"evt-mismatch-{index}",
                ))

                self.assertIsNone(result["payment_id"])
                self.assertEqual(self._payment_status()[0], "PENDING")

    def test_invalid_signature_is_rejected_without_state_change(self):
        event = self._event("checkout.session.completed", self._checkout_object())
        payload = json.dumps(event, separators=(",", ":")).encode()

        with self.assertRaises(HTTPException) as raised:
            handle_stripe_webhook(payload, "t=1,v1=invalid")

        self.assertEqual(raised.exception.status_code, 400)
        self.assertEqual(self._payment_status()[0], "PENDING")

    def test_provider_confirmed_cancel_uses_section_c_states(self):
        from types import SimpleNamespace
        from unittest.mock import MagicMock
        from services.stripe_service import cancel_stripe_payment
        from schemas.payment import PaymentStatus

        self.assertEqual({state.value for state in PaymentStatus}, {"PENDING", "PAID", "FAILED", "EXPIRED"})
        with self.session_factory() as session:
            payment = session.get(Payment, self.payment_id)
            payment.transaction_reference = "cs_test_cancel"
            session.commit()
            session.expunge(payment)
        provider = MagicMock()
        provider.v1.checkout.sessions.expire.return_value = SimpleNamespace(status="expired")
        with patch("services.stripe_service.get_payment", return_value=payment):
            with patch("services.stripe_service._require_stripe_settings", return_value=provider):
                self.assertEqual(cancel_stripe_payment(self.payment_id).status, "EXPIRED")

    def test_duplicate_event_is_idempotent(self):
        event = self._event("checkout.session.completed", self._checkout_object())

        first = self._deliver(event)
        second = self._deliver(event)

        self.assertEqual(first["payment_id"], self.payment_id)
        self.assertEqual(second["payment_id"], self.payment_id)
        with self.session_factory() as session:
            event_count = len(session.scalars(select(StripeWebhookEvent)).all())
        self.assertEqual(event_count, 1)

    def test_declined_attempt_stays_pending_for_customer_retry(self):
        intent = {
            "id": "pi_test_payment",
            "object": "payment_intent",
            "amount": 50,
            "currency": "usd",
            "metadata": {
                "payment_id": self.payment_id,
                "order_id": self.order_id,
            },
        }

        self._deliver(self._event("payment_intent.payment_failed", intent))

        self.assertEqual(self._payment_status()[0], "PENDING")

    def test_expired_and_async_failed_sessions_become_terminal(self):
        for event_type, expected_status in (
            ("checkout.session.expired", "EXPIRED"),
            ("checkout.session.async_payment_failed", "FAILED"),
        ):
            payment_id = f"payment-{expected_status.lower()}"
            order_id = f"order-{expected_status.lower()}"
            self._create_payment(payment_id, order_id)
            session_obj = self._checkout_object(
                metadata={"payment_id": payment_id, "order_id": order_id},
            )

            self._deliver(self._event(event_type, session_obj, f"evt-{expected_status}"))

            with self.session_factory() as session:
                payment = session.get(Payment, payment_id)
                self.assertEqual(payment.status, expected_status)
