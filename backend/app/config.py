import os
from dataclasses import dataclass


@dataclass(frozen=True)
class Settings:
    database_url: str
    valkey_url: str
    admin_token: str
    pool_size: int
    fallback_limit: int

    @classmethod
    def from_env(cls) -> "Settings":
        pool_size = int(os.getenv("DB_POOL_SIZE", "16"))
        fallback = int(os.getenv("DB_FALLBACK_LIMIT", str(pool_size // 2)))
        if not 2 <= pool_size <= 1000 or not 1 <= fallback < pool_size:
            raise ValueError("DB_FALLBACK_LIMIT deve ser positivo e inferior a DB_POOL_SIZE (2–1000)")
        token = os.getenv("ADMIN_TOKEN", "")
        if len(token) < 32:
            raise ValueError("ADMIN_TOKEN deve ter pelo menos 32 caracteres")
        return cls(
            database_url=os.environ["DATABASE_URL"],
            valkey_url=os.getenv("VALKEY_URL", "redis://127.0.0.1:6379"),
            admin_token=token,
            pool_size=pool_size,
            fallback_limit=fallback,
        )
