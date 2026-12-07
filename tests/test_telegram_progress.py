import asyncio

from backend.app.integrations.telegram_progress import ReplyProgress
from tests.test_telegram_webhook import FakeTelegramClient


async def test_status_sent_and_deleted_when_reply_is_slow() -> None:
    fake = FakeTelegramClient()
    async with ReplyProgress(fake, "1", status_delay=0.01, typing_refresh=0.01):
        await asyncio.sleep(0.08)

    assert len(fake.actions) >= 2  # typing refreshed while waiting
    assert len(fake.statuses) == 1
    assert fake.deleted == [777]


async def test_no_status_when_reply_is_fast() -> None:
    fake = FakeTelegramClient()
    async with ReplyProgress(fake, "1", status_delay=5.0):
        await asyncio.sleep(0)

    assert fake.statuses == []
    assert fake.deleted == []
