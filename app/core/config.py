from functools import lru_cache
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    database_url: str
    app_name: str = "ai-sre-platform"
    environment: str = "local"
    log_level: str = "INFO"
    ignored_alertnames: list[str] = ["Watchdog"]

@lru_cache
def get_settings() -> Settings:
    return Settings()
