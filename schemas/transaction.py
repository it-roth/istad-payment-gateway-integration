from typing import Annotated, Literal

from pydantic import BaseModel, Field, RootModel


class Md5Request(BaseModel):
    md5: str = Field(min_length=1, max_length=255)


class HashRequest(BaseModel):
    hash: str = Field(min_length=1, max_length=255)


class ShortHashRequest(BaseModel):
    hash: str
    amount: float
    currency: Literal["USD", "KHR"]


class InstructionRefRequest(BaseModel):
    instructionRef: str


class ExternalRefRequest(BaseModel):
    externalRef: str


Md5Item = Annotated[str, Field(pattern=r"^[0-9a-fA-F]{32}$")]
HashItem = Annotated[str, Field(min_length=1, max_length=255)]


class Md5ListRequest(RootModel[Annotated[list[Md5Item], Field(min_length=1, max_length=50)]]):
    pass


class HashListRequest(RootModel[Annotated[list[HashItem], Field(min_length=1, max_length=50)]]):
    pass