import asyncio
from functools import lru_cache

import jwt
from fastapi import HTTPException
from jwt.exceptions import InvalidTokenError, PyJWKClientConnectionError, PyJWKClientError

from core.config import settings


@lru_cache(maxsize=4)
def _jwks_client(jwks_url: str) -> jwt.PyJWKClient:
    return jwt.PyJWKClient(jwks_url, cache_keys=True, timeout=5)


def _decode_access_token(token: str) -> dict:
    issuer = settings.IAM_ISSUER_URI
    jwks_url = settings.IAM_JWKS_URL or f"{issuer.rstrip('/')}/oauth2/jwks"
    signing_key = _jwks_client(jwks_url).get_signing_key_from_jwt(token)
    return jwt.decode(
        token,
        signing_key.key,
        algorithms=["RS256"],
        issuer=issuer,
        options={"verify_aud": False, "require": ["iss", "sub", "exp"]},
    )


async def verify_access_token(bearer_token: str) -> dict:
    if not bearer_token.startswith("Bearer ") or len(bearer_token) <= 7:
        raise HTTPException(status_code=401, detail="A valid Bearer token is required")

    try:
        token = bearer_token.removeprefix("Bearer ").strip()
        return await asyncio.to_thread(_decode_access_token, token)
    except PyJWKClientConnectionError as error:
        raise HTTPException(status_code=502, detail="IAM signing keys are unavailable") from error
    except (InvalidTokenError, PyJWKClientError) as error:
        raise HTTPException(status_code=401, detail="Access token is invalid or expired") from error
