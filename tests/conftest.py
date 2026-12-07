import os
from collections.abc import Iterator

import pytest

# Tests must never reach real providers: blank the secrets so a developer's .env
# (which settings would otherwise load) cannot switch on the LLM or live APIs.
for _name in (
    "LLM_PROVIDER",
    "LLM_API_KEY",
    "SERPAPI_API_KEY",
    "DUFFEL_ACCESS_TOKEN",
    "GOOGLE_PLACES_API_KEY",
    "VOICE_WEBHOOK_SECRET",
    "TELEGRAM_BOT_TOKEN",
    "LANGFUSE_PUBLIC_KEY",
    "LANGFUSE_SECRET_KEY",
):
    os.environ[_name] = ""
os.environ["LANGFUSE_ENABLED"] = "false"
# Every test runs against the fictional example wedding.
os.environ["WEDDING_DIR"] = "weddings/example"
from sqlalchemy import create_engine
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

from backend.app.content.schemas import Rsvp
from backend.app.db.base import Base
from backend.app.db.seed import seed_all
from backend.app.models import AllowedUser

# Made-up IDs the tests send messages from.
TEST_USERS = (
    "99", "99b", "99c", "99d", "100", "100b", "100c", "101", "102", "103", "104", "105",
    "106", "107", "108", "999",
)  # fmt: skip


@pytest.fixture(autouse=True)
def rsvp_closed(monkeypatch: pytest.MonkeyPatch) -> None:
    """The example's RSVP opens on a real date; tests must not change when it passes."""
    monkeypatch.setattr(Rsvp, "is_open", lambda self, today=None: False)


@pytest.fixture
def session() -> Iterator[Session]:
    engine = create_engine(
        "sqlite+pysqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(engine)
    SessionLocal = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)
    with SessionLocal() as db_session:
        seed_all(db_session)
        for uid in TEST_USERS:
            db_session.add(AllowedUser(telegram_user_id=uid, label=f"test-{uid}", active=True))
        db_session.commit()
        yield db_session
