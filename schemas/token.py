from pydantic import BaseModel, Field

class RenewTokenRequest(BaseModel):
    email: str = Field(max_length=30)