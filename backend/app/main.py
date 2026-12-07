import logging
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI

from backend.app.api.telegram import router as telegram_router
from backend.app.api.voice import router as voice_router
from backend.app.content import load_content
from backend.app.core.config import Settings, get_settings
from backend.app.core.logging import configure_logging
from backend.app.integrations.observability import shutdown as langfuse_shutdown
from backend.app.integrations.telegram import TelegramClient
from backend.app.schemas import HealthResponse

logger = logging.getLogger(__name__)


def create_app(settings: Settings | None = None) -> FastAPI:
    resolved_settings = settings or get_settings()
    configure_logging(resolved_settings.log_level)
    load_content(resolved_settings.wedding_dir)  # fail at start-up if the content is invalid

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        telegram_client = TelegramClient(resolved_settings)
        try:
            await telegram_client.set_my_commands()
        except Exception:
            logger.warning("Failed to set Telegram bot commands", exc_info=True)
        yield
        langfuse_shutdown(resolved_settings)

    app = FastAPI(title=resolved_settings.app_name, lifespan=lifespan)
    if settings is not None:
        app.dependency_overrides[get_settings] = lambda: resolved_settings

    @app.get("/health", response_model=HealthResponse)
    async def health() -> HealthResponse:
        return HealthResponse(
            status="ok",
            app=resolved_settings.app_name,
            environment=resolved_settings.app_env,
        )

    app.include_router(telegram_router)
    app.include_router(voice_router)
    return app


app = create_app()
