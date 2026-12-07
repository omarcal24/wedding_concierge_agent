from functools import lru_cache

from pydantic import Field, SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    app_name: str = "Wedding Concierge Agent"
    app_env: str = "development"
    app_host: str = "0.0.0.0"
    app_port: int = 8000
    log_level: str = "INFO"

    wedding_dir: str = "weddings/example"  # the folder with this wedding's content

    database_url: str = "postgresql+psycopg://wedding:wedding@localhost:5442/wedding"

    telegram_bot_token: str | None = None
    telegram_webhook_secret: str | None = None
    telegram_webhook_url: str | None = None

    llm_provider: str | None = None
    llm_model: str | None = None
    llm_api_key: str | None = None
    nlu_timeout_seconds: float = Field(default=10.0, gt=0)  # then the rule-based reader answers

    live_tools_enabled: bool = False
    maps_provider: str | None = None
    weather_provider: str | None = None
    flights_provider: str | None = None
    serpapi_api_key: SecretStr | None = None
    serpapi_daily_call_limit: int = Field(default=10, ge=0)
    serpapi_guest_daily_limit: int = Field(default=4, ge=0)
    serpapi_cache_hours: float = Field(default=6.0, gt=0)
    serpapi_currency: str = Field(default="EUR", min_length=3, max_length=3)
    duffel_access_token: SecretStr | None = None
    duffel_show_test_offers: bool = False  # sandbox flights are fake: development only
    rail_provider: str | None = None
    rail_gtfs_url: str = "https://ssl.renfe.com/gtransit/Fichero_AV_LD/google_transit.zip"
    rail_feed_refresh_hours: float = Field(default=24.0, gt=0)
    places_provider: str | None = None
    google_places_api_key: SecretStr | None = None
    places_daily_call_limit: int = Field(default=200, ge=0)
    provider_timeout_seconds: float = 8.0
    reply_status_delay_seconds: float = Field(default=4.0, ge=0)
    reply_timeout_seconds: float = Field(default=45.0, gt=0)

    # Phase 3: phone calls to accommodations (off until a voice provider is configured)
    calls_enabled: bool = False
    voice_provider: str | None = None
    voice_webhook_secret: str | None = None  # callbacks without it are refused
    calls_hours_start: int = Field(default=9, ge=0, le=23)
    calls_hours_end: int = Field(default=20, ge=1, le=24)
    calls_timezone: str | None = None  # default: the wedding's time zone
    calls_per_guest_per_day: int = Field(default=2, ge=0)
    calls_cooldown_hours: float = Field(default=24.0, ge=0)
    calls_max_duration_seconds: int = Field(default=240, ge=30)
    calls_transcript_retention_days: int = Field(default=30, ge=0)

    # Observability (Langfuse)
    langfuse_enabled: bool = False
    langfuse_public_key: str | None = None
    langfuse_secret_key: SecretStr | None = None
    langfuse_host: str = "https://cloud.langfuse.com"

    organizer_contact_name: str | None = None
    organizer_contact_channel: str | None = None

    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")

    @property
    def organizer_contact(self) -> str | None:
        if not self.organizer_contact_channel:
            return None
        parts = (self.organizer_contact_name, self.organizer_contact_channel)
        return ": ".join(part for part in parts if part)

    @property
    def telegram_api_url(self) -> str | None:
        if not self.telegram_bot_token:
            return None
        return f"https://api.telegram.org/bot{self.telegram_bot_token}"


@lru_cache
def get_settings() -> Settings:
    return Settings()
