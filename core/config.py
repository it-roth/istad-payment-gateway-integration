from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    APP_NAME: str = "Bakong Integration API"
    BAKONG_BASE_URL: str = "https://api-bakong.nbc.gov.kh"
    BAKONG_TOKEN: str = ""
    BAKONG_EMAIL: str = ""
    BAKONG_ACCOUNT_ID: str = ""
    BAKONG_MERCHANT_NAME: str = ""
    BAKONG_DAILY_REQUEST_LIMIT: int = Field(default=100, gt=0, le=100)
    BAKONG_MIN_CHECK_INTERVAL_SECONDS: int = Field(default=60, ge=30)
    DATABASE_URL: str = "postgresql+psycopg://postgres:postgres@localhost:5433/bakong"
    STRIPE_SECRET_KEY: str = ""
    STRIPE_PUBLISHABLE_KEY: str = ""
    STRIPE_WEBHOOK_SECRET: str = ""
    STRIPE_API_VERSION: str = "2026-03-25.dahlia"
    STRIPE_RETURN_URL: str = "http://localhost:9999/pay"
    IAM_ISSUER_URI: str = "http://localhost:39000"
    IAM_JWKS_URL: str = ""
    ORDER_SERVICE_URL: str = "http://localhost:9092"
    PAYMENT_SERVICE_TOKEN: str = ""

    DEBUG: bool = False

    model_config = SettingsConfigDict(
        env_file=".env",
        extra="ignore"
    )

settings = Settings()