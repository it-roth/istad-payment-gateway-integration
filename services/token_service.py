from services.bakong_client import bakong_client


async def renew_token(email: str):

    result = await bakong_client.post(
        "/v1/renew_token",
        {"email": email},
        require_token=False
    )

    # Update token when the response provides one.
    if str(result.get("responseCode")) == "0":
        data = result.get("data") or {}
        new_token = data.get("token")

        if new_token:
            bakong_client.token = new_token

    return result