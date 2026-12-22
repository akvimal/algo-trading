from pydantic import field_validator
from pydantic_settings import BaseSettings


class Settings(BaseSettings):
    database_url: str = "postgresql+psycopg://algotrading:changeme@localhost:5432/algotrading"
    market_data_base_url: str = "http://localhost:8001"
    # The same secret accounts signs tokens with: the API is admin-only.
    jwt_secret: str = "change-me-in-production"
    cors_allow_origins: str = "*"
    # Set on the VPS: refuse to start with a placeholder secret or wildcard CORS.
    require_secure_config: bool = False
    # Telegram alert when data stops arriving. Both empty: no alerts.
    telegram_bot_token: str = ""
    telegram_chat_id: str = ""

    # NSE watch job (app/nse_job.py). Off unless ANALYSIS_KEY is set: the read-only key it reads market-data's snapshot with.
    analysis_key: str = ""
    # Its SHA-256, to check the same key on the read-only /journal routes.
    analysis_key_sha256: str = ""
    execution_base_url: str = "http://localhost:8002"
    # Paper orders. Off: setups are journaled and nothing is placed.
    watch_orders_enabled: bool = False
    watch_order_secret: str = ""
    # The paper-only account the orders belong to; also tags the journal rows.
    watch_user_id: str = ""
    # Length of the candle that triggers a setup: 1, 3 or 5 minutes. Other than 1 is journaled under its own rules version.
    watch_interval_minutes: int = 1

    @field_validator("watch_interval_minutes")
    @classmethod
    def _interval(cls, v: int) -> int:
        if v not in (1, 3, 5):
            raise ValueError("WATCH_INTERVAL_MINUTES must be 1, 3 or 5")
        return v


settings = Settings()
