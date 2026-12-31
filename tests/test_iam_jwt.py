import asyncio
import unittest
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from unittest.mock import patch

import jwt
from cryptography.hazmat.primitives.asymmetric import rsa
from fastapi import HTTPException

from services.iam_client import verify_access_token


class IamJwtVerificationTests(unittest.TestCase):
    def setUp(self):
        self.issuer = "http://iam.example.test"
        self.private_key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
        self.public_key = self.private_key.public_key()
        self.claims = {
            "iss": self.issuer,
            "sub": "customer-1",
            "exp": datetime.now(timezone.utc) + timedelta(minutes=5),
        }

    def verify(self, token, signing_key=None, issuer=None):
        key = signing_key or self.public_key
        expected_issuer = issuer or self.issuer
        jwks_client = SimpleNamespace(
            get_signing_key_from_jwt=lambda _token: SimpleNamespace(key=key),
        )
        with patch("services.iam_client.settings.IAM_ISSUER_URI", expected_issuer):
            with patch("services.iam_client.settings.IAM_JWKS_URL", "http://iam.example.test/oauth2/jwks"):
                with patch("services.iam_client._jwks_client", return_value=jwks_client):
                    return asyncio.run(verify_access_token(f"Bearer {token}"))

    def test_accepts_valid_token_signed_by_iam_key(self):
        token = jwt.encode(self.claims, self.private_key, algorithm="RS256")

        verified = self.verify(token)

        self.assertEqual(verified["sub"], "customer-1")

    def test_rejects_token_signed_by_another_key(self):
        token = jwt.encode(self.claims, self.private_key, algorithm="RS256")
        other_key = rsa.generate_private_key(public_exponent=65537, key_size=2048)

        with self.assertRaises(HTTPException) as raised:
            self.verify(token, signing_key=other_key.public_key())

        self.assertEqual(raised.exception.status_code, 401)

    def test_requires_expiry(self):
        claims = dict(self.claims)
        del claims["exp"]
        with self.assertRaises(HTTPException) as raised:
            self.verify(jwt.encode(claims, self.private_key, algorithm="RS256"))
        self.assertEqual(raised.exception.status_code, 401)

    def test_rejects_token_with_wrong_issuer(self):
        token = jwt.encode(self.claims, self.private_key, algorithm="RS256")

        with self.assertRaises(HTTPException) as raised:
            self.verify(token, issuer="http://different-issuer.example.test")

        self.assertEqual(raised.exception.status_code, 401)
