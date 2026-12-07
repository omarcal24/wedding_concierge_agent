"""Progress feedback for slow replies: typing indicator plus a transient status message.

Lives in the Telegram layer on purpose; the domain code knows nothing about it.
"""

import asyncio
import contextlib
from types import TracebackType
from typing import Protocol

TYPING_REFRESH_SECONDS = 4.0  # Telegram clears the indicator after ~5s

STATUS_TEXT = {
    "es": "Un momento, lo estoy consultando… ⏳",
    "en": "One moment, I'm looking into it… ⏳",
}


class ProgressClient(Protocol):
    async def send_chat_action(self, chat_id: str, action: str = "typing") -> bool: ...

    async def send_status_message(self, chat_id: str, text: str) -> int | None: ...

    async def delete_message(self, chat_id: str, message_id: int) -> bool: ...


class ReplyProgress:
    """Async context manager: shows 'typing…' now and a status message if it drags on."""

    def __init__(
        self,
        client: ProgressClient,
        chat_id: str,
        *,
        status_delay: float,
        language: str = "es",
        typing_refresh: float = TYPING_REFRESH_SECONDS,
    ) -> None:
        self._client = client
        self._chat_id = chat_id
        self._status_delay = status_delay
        self._status_text = STATUS_TEXT.get(language, STATUS_TEXT["es"])
        self._typing_refresh = typing_refresh
        self._tasks: list[asyncio.Task[None]] = []
        self._status_message_id: int | None = None

    async def __aenter__(self) -> "ReplyProgress":
        await self._client.send_chat_action(self._chat_id, "typing")
        self._tasks = [
            asyncio.create_task(self._typing_loop()),
            asyncio.create_task(self._status_after_delay()),
        ]
        return self

    async def __aexit__(
        self,
        exc_type: type[BaseException] | None,
        exc: BaseException | None,
        tb: TracebackType | None,
    ) -> None:
        for task in self._tasks:
            task.cancel()
        for task in self._tasks:
            with contextlib.suppress(asyncio.CancelledError):
                await task
        if self._status_message_id is not None:
            await self._client.delete_message(self._chat_id, self._status_message_id)

    async def _typing_loop(self) -> None:
        while True:
            await asyncio.sleep(self._typing_refresh)
            await self._client.send_chat_action(self._chat_id, "typing")

    async def _status_after_delay(self) -> None:
        await asyncio.sleep(self._status_delay)
        self._status_message_id = await self._client.send_status_message(
            self._chat_id, self._status_text
        )
