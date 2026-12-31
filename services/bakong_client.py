import asyncio
import logging
from datetime import datetime, timezone

import httpx
from fastapi import HTTPException
from sqlalchemy.dialects.postgresql import insert

from core.config import settings
from database import SessionLocal
from models import BakongDailyUsage


logger = logging.getLogger(__name__)


def _reserve_daily_request() -> None:
    limit = settings.BAKONG_DAILY_REQUEST_LIMIT
    if limit <= 0:
        raise HTTPException(status_code=503, detail="Bakong daily request limit is invalid")

    today = datetime.now(timezone.utc).date()
    with SessionLocal() as session:
        statement = (
            insert(BakongDailyUsage)
            .values(usage_date=today, request_count=1)
            .on_conflict_do_update(
                index_elements=[BakongDailyUsage.usage_date],
                set_={"request_count": BakongDailyUsage.request_count + 1},
                where=BakongDailyUsage.request_count < limit,
            )
            .returning(BakongDailyUsage.request_count)
        )
        count = session.execute(statement).scalar_one_or_none()
        if count is None:
            raise HTTPException(status_code=429, detail="Bakong daily request limit reached")
        session.commit()


class BakongClient:

    def __init__(self):
        self.base_url = settings.BAKONG_BASE_URL.rstrip("/")
        self.token = settings.BAKONG_TOKEN

    async def post(
        self,
        endpoint: str,
        data: dict | list,
        require_token: bool = True,
        retry_on_401: bool = True
    ):
        headers = {
            "Content-Type": "application/json"
        }

        if require_token:
            if not self.token:
                raise HTTPException(status_code=401, detail="Bakong token is missing")
            headers["Authorization"] = f"Bearer {self.token}"

        try:
            await asyncio.to_thread(_reserve_daily_request)
            async with httpx.AsyncClient(timeout=30.0) as client:
                response = await client.post(
                    f"{self.base_url}{endpoint}",
                    json=data,
                    headers=headers
                )

                if response.status_code == 401 and require_token and retry_on_401:
                    renewed = await self._renew_token(client)
                    if renewed:
                        headers["Authorization"] = f"Bearer {self.token}"
                        await asyncio.to_thread(_reserve_daily_request)
                        response = await client.post(
                            f"{self.base_url}{endpoint}",
                            json=data,
                            headers=headers
                        )

                return self._handle_response(response, endpoint)
        except httpx.RequestError as error:
            logger.warning("Bakong transport failed for %s: %s", endpoint, type(error).__name__)
            raise HTTPException(
                status_code=502,
                detail=f"Bakong connection error ({type(error).__name__})",
            ) from error

    async def _renew_token(self, client: httpx.AsyncClient) -> bool:
        if not settings.BAKONG_EMAIL:
            return False

        await asyncio.to_thread(_reserve_daily_request)
        response = await client.post(
            f"{self.base_url}/v1/renew_token",
            json={"email": settings.BAKONG_EMAIL},
            headers={"Content-Type": "application/json"},
            timeout=30.0
        )
        if response.status_code >= 400:
            return False

        try:
            result = self._handle_response(response)
        except HTTPException:
            return False

        data = result.get("data") or {}
        token = data.get("token") or result.get("token")
        if token:
            self.token = token
            return True
        return False

    @staticmethod
    def _handle_response(response: httpx.Response, endpoint: str = ""):
        try:
            result = response.json()
        except ValueError:
            result = {"detail": response.text}
            if not response.is_error:
                raise HTTPException(status_code=502, detail="Bakong returned an invalid JSON response")

        if response.is_error:
            raise HTTPException(status_code=response.status_code, detail=result)
        if isinstance(result, dict):
            response_code = result.get("responseCode")
            if response_code is not None and str(response_code) != "0":
                error_code = result.get("errorCode")
                if (endpoint == "/v1/check_transaction_by_md5" and str(response_code) == "1"
                        and str(error_code) in {"1", "3"} and result.get("data") is None):
                    return result
                status_code = 503 if str(error_code) == "20" else 502
                raise HTTPException(status_code=status_code, detail=result)
        return result


bakong_client = BakongClient()