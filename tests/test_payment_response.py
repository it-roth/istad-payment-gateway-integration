import unittest
from datetime import datetime
from decimal import Decimal

from schemas.payment import PaymentResponse


class PaymentResponseTests(unittest.TestCase):
    def test_naive_database_expiry_serializes_as_utc(self):
        response = PaymentResponse(
            id="payment-1",
            order_id="order-1",
            amount=Decimal("0.50"),
            currency="USD",
            method="BAKONG",
            status="PENDING",
            bill_number="ORDER-1",
            expires_at=datetime(2026, 12, 31, 8, 30),
        )

        serialized = response.model_dump(mode="json")

        self.assertEqual(
            serialized["expires_at"],
            "2026-12-31T08:30:00Z",
        )
