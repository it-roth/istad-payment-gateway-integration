import hmac

from fastapi import APIRouter
from fastapi import Header, HTTPException

from core.config import settings
from schemas.token import RenewTokenRequest
from schemas.bakong import BakongAPIResponse
from services.token_service import renew_token


router = APIRouter(prefix="/token", tags=["Token"])


@router.post("/renew", response_model=BakongAPIResponse)
async def renew_token_endpoint(
    request: RenewTokenRequest,
    service_token: str | None = Header(default=None, alias="X-Payment-Service-Token"),
):
    if not settings.PAYMENT_SERVICE_TOKEN:
        raise HTTPException(status_code=503, detail="PAYMENT_SERVICE_TOKEN is not configured")
    if service_token is None or not hmac.compare_digest(service_token, settings.PAYMENT_SERVICE_TOKEN):
        raise HTTPException(status_code=401, detail="Invalid payment service credentials")
    return await renew_token(request.email)