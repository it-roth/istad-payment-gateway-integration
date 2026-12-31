import asyncio
import unittest
from unittest.mock import AsyncMock, patch

from fastapi import HTTPException

from routers.token import renew_token_endpoint
from schemas.token import RenewTokenRequest


class TokenRenewalAuthTests(unittest.TestCase):
    def test_missing_service_token_is_rejected_before_provider_call(self):
        request = RenewTokenRequest(email="demo@example.com")

        with patch("routers.token.settings.PAYMENT_SERVICE_TOKEN", "service-secret"):
            with patch("routers.token.renew_token", new_callable=AsyncMock) as renew:
                with self.assertRaises(HTTPException) as raised:
                    asyncio.run(renew_token_endpoint(request, None))

        self.assertEqual(raised.exception.status_code, 401)
        renew.assert_not_awaited()

    def test_missing_server_configuration_fails_closed(self):
        request = RenewTokenRequest(email="demo@example.com")

        with patch("routers.token.settings.PAYMENT_SERVICE_TOKEN", ""):
            with patch("routers.token.renew_token", new_callable=AsyncMock) as renew:
                with self.assertRaises(HTTPException) as raised:
                    asyncio.run(renew_token_endpoint(request, "service-secret"))

        self.assertEqual(raised.exception.status_code, 503)
        renew.assert_not_awaited()
