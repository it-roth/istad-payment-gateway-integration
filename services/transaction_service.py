from services.bakong_client import bakong_client


async def check_transaction(endpoint: str, data: dict | list):
    return await bakong_client.post(
        endpoint,
        data,
        require_token=True
    )