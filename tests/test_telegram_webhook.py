from sqlalchemy.orm import Session

from backend.app.api.dependencies import get_telegram_client
from backend.app.core.config import Settings, get_settings
from backend.app.db.session import get_db
from backend.app.main import create_app


class FakeTelegramClient:
    def __init__(self) -> None:
        self.messages: list[tuple[str, str]] = []
        self.actions: list[str] = []
        self.statuses: list[str] = []
        self.deleted: list[int] = []

    async def send_chat_action(self, chat_id: str, action: str = "typing") -> bool:
        self.actions.append(action)
        return True

    async def send_status_message(self, chat_id: str, text: str) -> int | None:
        self.statuses.append(text)
        return 777

    async def delete_message(self, chat_id: str, message_id: int) -> bool:
        self.deleted.append(message_id)
        return True

    async def send_message(self, chat_id: str, text: str) -> bool:
        self.messages.append((chat_id, text))
        return True


def test_telegram_webhook_handles_text_message(session: Session) -> None:
    from fastapi.testclient import TestClient

    settings = Settings(
        database_url="sqlite+pysqlite:///:memory:",
        telegram_webhook_secret="secret",
    )
    fake_telegram = FakeTelegramClient()
    app = create_app(settings)

    def override_db():
        yield session

    app.dependency_overrides[get_db] = override_db
    app.dependency_overrides[get_settings] = lambda: settings
    app.dependency_overrides[get_telegram_client] = lambda: fake_telegram

    client = TestClient(app)
    response = client.post(
        "/telegram/webhook",
        headers={"X-Telegram-Bot-Api-Secret-Token": "secret"},
        json={
            "update_id": 1,
            "message": {
                "message_id": 10,
                "from": {"id": 999, "first_name": "Ana"},
                "chat": {"id": 555, "type": "private"},
                "text": "¿A qué hora es la boda?",
            },
        },
    )

    assert response.status_code == 200
    body = response.json()
    assert body["ok"] is True
    assert body["handled"] is True
    assert body["sent"] is True
    assert "17:30" in body["response"]
    assert fake_telegram.messages == [("555", body["response"])]


def test_telegram_webhook_rejects_wrong_secret(session: Session) -> None:
    from fastapi.testclient import TestClient

    settings = Settings(telegram_webhook_secret="secret")
    app = create_app(settings)

    def override_db():
        yield session

    app.dependency_overrides[get_db] = override_db
    app.dependency_overrides[get_settings] = lambda: settings
    client = TestClient(app)

    response = client.post(
        "/telegram/webhook",
        headers={"X-Telegram-Bot-Api-Secret-Token": "wrong"},
        json={"update_id": 1},
    )

    assert response.status_code == 401


def _app_with(session: Session, settings: Settings, fake: "FakeTelegramClient"):
    app = create_app(settings)

    def override_db():
        yield session

    app.dependency_overrides[get_db] = override_db
    app.dependency_overrides[get_settings] = lambda: settings
    app.dependency_overrides[get_telegram_client] = lambda: fake
    return app


_HEADERS = {"X-Telegram-Bot-Api-Secret-Token": "secret"}

_UPDATE = {
    "update_id": 1,
    "message": {
        "message_id": 10,
        "from": {"id": 999, "first_name": "Ana"},
        "chat": {"id": 555, "type": "private"},
        "text": "¿A qué hora es la boda?",
    },
}


def test_webhook_shows_typing_and_cleans_up_status(session: Session) -> None:
    from fastapi.testclient import TestClient

    settings = Settings(
        database_url="sqlite+pysqlite:///:memory:",
        telegram_webhook_secret="secret",
        reply_status_delay_seconds=0.0,
    )
    fake = FakeTelegramClient()
    response = TestClient(_app_with(session, settings, fake)).post(
        "/telegram/webhook", json=_UPDATE, headers=_HEADERS
    )

    assert response.status_code == 200
    assert "typing" in fake.actions
    assert len(fake.messages) == 1  # only the real answer; status is not a final message
    assert fake.deleted == ([777] if fake.statuses else [])


def test_webhook_falls_back_when_reply_fails(session: Session, monkeypatch) -> None:
    from fastapi.testclient import TestClient

    from backend.app.conversation import ConversationService

    async def boom(self, **kwargs):
        raise RuntimeError("provider down")

    monkeypatch.setattr(ConversationService, "handle_telegram_text_live", boom)
    settings = Settings(
        database_url="sqlite+pysqlite:///:memory:", telegram_webhook_secret="secret"
    )
    fake = FakeTelegramClient()
    response = TestClient(_app_with(session, settings, fake)).post(
        "/telegram/webhook", json=_UPDATE, headers=_HEADERS
    )

    assert response.status_code == 200
    assert response.json()["sent"] is True
    assert "tardando" in fake.messages[0][1]
