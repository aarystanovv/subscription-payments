from functools import lru_cache
from urllib.parse import quote_plus

from pydantic import Field, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")

    db_host: str = "localhost"
    db_port: int = 5432
    db_name: str = "subscriptions"
    db_user: str = "postgres"
    db_password: str = "postgres"
    db_pool_size: int = 10
    db_max_overflow: int = 20

    webhook_secret: str = ""
    webhook_secret_previous: str = ""
    webhook_signature_required: bool = True

    subscription_period_days: int = Field(default=30, gt=0)

    app_host: str = "0.0.0.0"
    app_port: int = 8000
    debug: bool = False
    log_level: str = "INFO"

    @model_validator(mode="after")
    def require_secret_when_signature_enforced(self) -> "Settings":
        # Иначе тихий отказ: 401 на каждый вебхук банка, заметный не по алертам.
        if self.webhook_signature_required and not self.webhook_secret:
            raise ValueError("WEBHOOK_SECRET is required when WEBHOOK_SIGNATURE_REQUIRED is true")
        return self

    @property
    def accepted_secrets(self) -> tuple[str, ...]:
        return tuple(s for s in (self.webhook_secret, self.webhook_secret_previous) if s)

    @property
    def database_url(self) -> str:
        # quote_plus: символы @ : / % в пароле иначе ломают разбор DSN.
        return (
            f"postgresql+asyncpg://{quote_plus(self.db_user)}:{quote_plus(self.db_password)}"
            f"@{self.db_host}:{self.db_port}/{self.db_name}"
        )


@lru_cache
def get_settings() -> Settings:
    return Settings()
