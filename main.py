from contextlib import asynccontextmanager

from fastapi import FastAPI
from pydantic import BaseModel

from core.config import settings
from database import init_db
from routers import account, deeplink, payment, token, transaction


@asynccontextmanager
async def lifespan(_app: FastAPI):
    init_db()
    yield


app = FastAPI(
    title=settings.APP_NAME,
    description="National Bank of Cambodia - Bakong API Integration",
    version="1.0.0",
    debug=settings.DEBUG,
    lifespan=lifespan,
)


# Register API routers
app.include_router(token.router, prefix="/api/v1")
app.include_router(deeplink.router, prefix="/api/v1")
app.include_router(account.router, prefix="/api/v1")
app.include_router(transaction.router, prefix="/api/v1")
app.include_router(payment.router)
app.include_router(payment.stripe_router)

class ServiceInfo(BaseModel):
    message: str
    version: str


class HealthResponse(BaseModel):
    status: str


@app.get("/", response_model=ServiceInfo)
async def root():
    return {
        "message": "Bakong Integration API is running",
        "version": "1.0.0",
    }


@app.get("/health", response_model=HealthResponse)
async def health():
    return {
        "status": "healthy",
    }