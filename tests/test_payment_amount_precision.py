import unittest
from decimal import Decimal
from unittest.mock import patch

from fastapi import HTTPException

from core.config import settings
from services.payment_service import create_bakong_payment
from services.stripe_service import _minor_units, create_stripe_payment


class PaymentAmountPrecisionTests(unittest.TestCase):
    def test_bakong_bill_number_fits_khqr_limit(self):
        with patch.object(settings, "BAKONG_ACCOUNT_ID", "merchant@example.com"):
            with patch.object(settings, "BAKONG_MERCHANT_NAME", "ISTAD Market"):
                with patch("services.payment_service.SessionLocal") as session_local:
                    session = session_local.return_value.__enter__.return_value
                    session.scalar.return_value = None
                    with patch(
                        "services.payment_service.generate",
                        return_value=("qr", "md5", 1, 2),
                    ) as generate_qr:
                        payment = create_bakong_payment("order-1", "USD", Decimal("0.50"))

        bill_number = generate_qr.call_args.kwargs["bill_number"]
        self.assertLessEqual(len(bill_number), 25)
        self.assertEqual(payment.bill_number, bill_number)

    def test_bakong_rejects_fractional_khr_order_total(self):
        with patch.object(settings, "BAKONG_ACCOUNT_ID", "merchant@example.com"):
            with patch.object(settings, "BAKONG_MERCHANT_NAME", "ISTAD Market"):
                with self.assertRaises(HTTPException) as raised:
                    create_bakong_payment("order-1", "KHR", Decimal("100.50"))

        self.assertEqual(raised.exception.status_code, 422)

    def test_stripe_sends_whole_riel_orders_in_minor_units(self):
        self.assertEqual(_minor_units(Decimal("2500"), "KHR"), 250000)

    def test_stripe_rejects_fractional_khr_order_total(self):
        with patch("services.stripe_service._require_stripe_settings"):
            with self.assertRaises(HTTPException) as raised:
                create_stripe_payment(
                    "order-1",
                    "KHR",
                    Decimal("100.50"),
                    "elements",
                )

        self.assertEqual(raised.exception.status_code, 422)
