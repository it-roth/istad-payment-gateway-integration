from fastapi import APIRouter

from schemas.deeplink import DeeplinkRequest
from schemas.bakong import BakongAPIResponse
from services.deeplink_service import generate_deeplink

router = APIRouter(prefix="/deeplinks", tags=["Deeplink"])
@router.post("/generate", response_model=BakongAPIResponse)
async def generate_deeplink_endpoint(request: DeeplinkRequest):
    data = request.model_dump(
        mode= "json",
        by_alias=True,
        exclude_none = True
    )
    
    return await generate_deeplink(data)