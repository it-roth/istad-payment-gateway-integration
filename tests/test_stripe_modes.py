import unittest
from decimal import Decimal
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from core.config import settings
from models import Base
from services.stripe_service import create_stripe_payment


class StripeCheckoutModeTests(unittest.TestCase):
    def setUp(self):
        self.engine = create_engine(
            "sqlite://",
            connect_args={"check_same_thread": False},
            poolclass=StaticPool,
        )
        Base.metadata.create_all(self.engine)
        self.session_factory = sessionmaker(bind=self.engine, expire_on_commit=False)

    def tearDown(self):
        self.engine.dispose()

    def test_all_modes_use_the_required_checkout_urls_and_return_client_secret(self):
        expected = {
            "hosted_page": ("success_url", "cancel_url"),
            "embedded_page": ("return_url", "redirect_on_completion"),
            "form": ("return_url",),
            "elements": ("return_url",),
        }

        for mode, required_keys in expected.items():
            with self.subTest(mode=mode):
                create_session = MagicMock(return_value={
                    "id": f"cs_test_{mode}",
                    "client_secret": f"cs_secret_{mode}",
                    "url": f"https://checkout.stripe.test/{mode}",
                })
                stripe_client = SimpleNamespace(
                    v1=SimpleNamespace(
                        checkout=SimpleNamespace(
                            sessions=SimpleNamespace(create=create_session),
                        ),
                    ),
                )

                with patch("services.stripe_service.SessionLocal", self.session_factory):
                    with patch("services.stripe_service._require_stripe_settings", return_value=stripe_client):
                        with patch.object(settings, "STRIPE_PUBLISHABLE_KEY", "pk_test_example"):
                            response = create_stripe_payment(
                                f"order-{mode}",
                                "USD",
                                Decimal("0.50"),
                                mode,
                            )

                session_args = create_session.call_args.args[0]
                self.assertEqual(session_args["ui_mode"], mode)
                self.assertTrue(set(required_keys).issubset(session_args))
                if mode == "hosted_page":
                    self.assertNotIn("return_url", session_args)
                else:
                    self.assertNotIn("success_url", session_args)
                    self.assertNotIn("cancel_url", session_args)
                if mode != "embedded_page":
                    self.assertNotIn("redirect_on_completion", session_args)
                self.assertTrue(response["client_secret"].startswith("cs_secret_"))
                self.assertEqual(response["stripe_ui_mode"], mode)
