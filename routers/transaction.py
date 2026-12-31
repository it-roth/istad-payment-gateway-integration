from fastapi import APIRouter

from schemas.transaction import (
    Md5Request,
    HashRequest,
    ShortHashRequest,
    InstructionRefRequest,
    ExternalRefRequest,
    Md5ListRequest,
    HashListRequest,
)
from schemas.bakong import BakongAPIResponse

from services.transaction_service import check_transaction


router = APIRouter(
    prefix="/transactions",
    tags=["Transactions"],
)


# 1. Check transaction by MD5
@router.post("/md5", response_model=BakongAPIResponse)
async def check_by_md5(request: Md5Request):

    return await check_transaction(
        "/v1/check_transaction_by_md5",
        request.model_dump()
    )


# 2. Check transaction by full hash
@router.post("/hash", response_model=BakongAPIResponse)
async def check_by_hash(request: HashRequest):

    return await check_transaction(
        "/v1/check_transaction_by_hash",
        request.model_dump()
    )


# 3. Check transaction by short hash
@router.post("/short-hash", response_model=BakongAPIResponse)
async def check_by_short_hash(request: ShortHashRequest):

    return await check_transaction(
        "/v1/check_transaction_by_short_hash",
        request.model_dump()
    )


# 4. Check transaction by instruction reference
@router.post("/instruction-ref", response_model=BakongAPIResponse)
async def check_by_instruction_ref(
    request: InstructionRefRequest
):

    return await check_transaction(
        "/v1/check_transaction_by_instruction_ref",
        request.model_dump()
    )


# 5. Check transaction by external reference
@router.post("/external-ref", response_model=BakongAPIResponse)
async def check_by_external_ref(
    request: ExternalRefRequest
):

    return await check_transaction(
        "/v1/check_transaction_by_external_ref",
        request.model_dump()
    )


# 6. Check transactions by MD5 list
@router.post("/md5-list", response_model=BakongAPIResponse)
async def check_by_md5_list(
    request: Md5ListRequest
):

    return await check_transaction(
        "/v1/check_transaction_by_md5_list",
        request.root
    )


# 7. Check transactions by full hash list
@router.post("/hash-list", response_model=BakongAPIResponse)
async def check_by_hash_list(
    request: HashListRequest
):

    return await check_transaction(
        "/v1/check_transaction_by_hash_list",
        request.root
    )