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
    # The job's switches (on/off, paper orders, trigger interval) are in watcher.settings, set from the web app.
    watch_order_secret: str = ""
    # The paper-only account the orders belong to; also tags the journal rows.
    watch_user_id: str = ""

settings = Settings()
