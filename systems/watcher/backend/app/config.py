from pydantic_settings import BaseSettings


class Settings(BaseSettings):
    database_url: str = "postgresql+psycopg://algotrading:changeme@localhost:5432/algotrading"
    market_data_base_url: str = "http://localhost:8001"
    # The same secret accounts signs tokens with: the API is admin-only.
    jwt_secret: str = "change-me-in-production"
    cors_allow_origins: str = "*"
    # Telegram alert when data stops arriving. Both empty: no alerts.
    telegram_bot_token: str = ""
    telegram_chat_id: str = ""


settings = Settings()
