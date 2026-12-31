from pydantic import BaseModel


class AccountRequest(BaseModel):
    accountId: str