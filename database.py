from sqlalchemy import create_engine, text
from sqlalchemy.orm import sessionmaker

from core.config import settings
from models import Base


engine = create_engine(settings.DATABASE_URL, pool_pre_ping=True)
SessionLocal = sessionmaker(bind=engine, expire_on_commit=False)


def init_db() -> None:
    Base.metadata.create_all(bind=engine)
    if engine.dialect.name == "postgresql":
        with engine.begin() as connection:
            connection.execute(text("UPDATE payments SET status = 'EXPIRED' WHERE status = 'CANCELLED'"))
            connection.execute(
                text(
                    "CREATE UNIQUE INDEX IF NOT EXISTS uq_active_payment_per_order "
                    "ON payments (order_id) WHERE status IN ('PENDING', 'PAID')"
                )
            )
            connection.execute(
                text("ALTER TABLE payments ADD COLUMN IF NOT EXISTS last_bakong_check_at TIMESTAMP NULL")
            )
