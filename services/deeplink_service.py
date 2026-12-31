from services.bakong_client import bakong_client

async def generate_deeplink(data: dict):
    return await bakong_client.post(
        "/v1/generate_deeplink_by_qr",
        data,
        require_token=True
    )