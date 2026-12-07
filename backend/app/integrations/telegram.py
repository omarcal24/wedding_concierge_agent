import logging

import httpx

from backend.app.core.config import Settings

logger = logging.getLogger(__name__)


BOT_COMMANDS = [
    {"command": "start", "description": "Iniciar el asistente de la boda"},
    {"command": "boda", "description": "Ver información del evento de boda"},
    {"command": "preboda", "description": "Ver información del evento de pre boda"},
    {"command": "horario", "description": "Consultar horarios de los eventos"},
    {"command": "ubicacion", "description": "Ver ubicaciones y cómo llegar"},
    {"command": "rsvp", "description": "Confirmar asistencia"},
    {"command": "menu", "description": "Consultar el menú"},
    {"command": "alojamiento", "description": "Ver opciones de alojamiento"},
    {"command": "transporte", "description": "Consultar información de transporte"},
    {"command": "regalos", "description": "Ver información sobre regalos"},
    {"command": "ayuda", "description": "Recibir ayuda y ver comandos disponibles"},
]


class TelegramClient:
    def __init__(self, settings: Settings) -> None:
        self.settings = settings

    async def send_message(self, chat_id: str, text: str) -> bool:
        api_url = self.settings.telegram_api_url
        if not api_url:
            logger.info(
                "telegram_send_skipped",
                extra={"chat_id": chat_id, "reason": "missing_bot_token"},
            )
            return False

        async with httpx.AsyncClient(timeout=10.0) as client:
            response = await client.post(
                f"{api_url}/sendMessage",
                json={"chat_id": chat_id, "text": text},
            )
            response.raise_for_status()
        return True

    async def send_chat_action(self, chat_id: str, action: str = "typing") -> bool:
        """Best-effort 'typing…' indicator; never raises so it cannot break a reply."""
        return await self._best_effort("sendChatAction", {"chat_id": chat_id, "action": action})

    async def send_status_message(self, chat_id: str, text: str) -> int | None:
        """Send a transient status message and return its id so it can be deleted later."""
        api_url = self.settings.telegram_api_url
        if not api_url:
            return None
        try:
            async with httpx.AsyncClient(timeout=10.0) as client:
                response = await client.post(
                    f"{api_url}/sendMessage", json={"chat_id": chat_id, "text": text}
                )
                response.raise_for_status()
                message_id = response.json().get("result", {}).get("message_id")
        except (httpx.HTTPError, ValueError):
            logger.warning("telegram_status_failed", extra={"chat_id": chat_id})
            return None
        return int(message_id) if message_id is not None else None

    async def delete_message(self, chat_id: str, message_id: int) -> bool:
        return await self._best_effort(
            "deleteMessage", {"chat_id": chat_id, "message_id": message_id}
        )

    async def _best_effort(self, method: str, payload: dict[str, object]) -> bool:
        api_url = self.settings.telegram_api_url
        if not api_url:
            return False
        try:
            async with httpx.AsyncClient(timeout=10.0) as client:
                response = await client.post(f"{api_url}/{method}", json=payload)
                response.raise_for_status()
        except httpx.HTTPError:
            logger.warning("telegram_call_failed", extra={"method": method})
            return False
        return True

    async def set_my_commands(self) -> bool:
        api_url = self.settings.telegram_api_url
        if not api_url:
            return False

        async with httpx.AsyncClient(timeout=10.0) as client:
            response = await client.post(
                f"{api_url}/setMyCommands",
                json={"commands": BOT_COMMANDS},
            )
            response.raise_for_status()
        logger.info("telegram_commands_set", extra={"commands": len(BOT_COMMANDS)})
        return True
