from fastapi import APIRouter

from schemas.account import AccountRequest
from schemas.bakong import BakongAPIResponse
from services.account_service import check_account

router = APIRouter(prefix="/accounts", tags=["Account"])

@router.post("/check", response_model=BakongAPIResponse)
async def check_account_endpoint(request: AccountRequest):
    return await check_account(
        request.model_dump()
    )