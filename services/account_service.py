from services.bakong_client import bakong_client


async def check_account(data: dict):
    return await bakong_client.post(
        "/v1/check_bakong_account",
        data,
        require_token=True
    )