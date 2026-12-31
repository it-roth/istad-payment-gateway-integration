from pydantic import BaseModel, Field, HttpUrl


class SourceInfo(BaseModel):
    appIconUrl: HttpUrl
    appName: str
    appDeepLinkCallback: str

class DeeplinkRequest(BaseModel):
    qr: str
    sourceInfo: SourceInfo | None = None