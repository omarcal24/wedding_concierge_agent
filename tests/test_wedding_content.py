"""The wedding folder: validation, the seed, and that the code assumes no particular wedding."""

import re
import shutil
from pathlib import Path

import pytest
from sqlalchemy import select
from sqlalchemy.orm import Session

from backend.app.content import WeddingContentError, load_content
from backend.app.conversation import ConversationService
from backend.app.core.config import Settings, get_settings
from backend.app.db.seed import seed_all
from backend.app.domain.intents import Intent
from backend.app.domain.orchestrator import _fixed_text, _start_text
from backend.app.main import create_app
from backend.app.models import Accommodation, AllowedUser

ROOT = Path(__file__).resolve().parents[1]
EXAMPLE = ROOT / "weddings" / "example"


@pytest.fixture
def folder(tmp_path: Path) -> Path:
    return Path(shutil.copytree(EXAMPLE, tmp_path / "wedding"))


def edit(folder: Path, name: str, old: str, new: str) -> None:
    path = folder / name
    text = path.read_text(encoding="utf-8")
    assert old in text, old
    path.write_text(text.replace(old, new), encoding="utf-8")


def test_the_example_is_valid_and_has_no_unfilled_placeholders() -> None:
    content = load_content(EXAMPLE)
    for topic in content.topics:
        for language in ("es", "en"):
            assert not re.search(r"\{[a-z_]+\}", topic.answer(language)), topic.id


@pytest.mark.parametrize(
    ("name", "old", "new", "message"),
    [
        ("wedding.yaml", "couple: [Lucía, Mateo]", "couple: [Lucía]", "couple"),
        ("wedding.yaml", "wedding: 2028-06-10", "wedding: someday", "dates.wedding"),
        ("wedding.yaml", "timezone: Europe/Madrid", "timezone: Mars/Base", "unknown time zone"),
        ("wedding.yaml", "search_from: 2028-05-01", "search_from: 2028-07-01", "search_from"),
        ("wedding.yaml", "[Barcelona, Girona,", "[Atlantis, Girona,", "Atlantis"),
        ("wedding.yaml", "emergency_number:", "emergencynumber:", "emergencynumber"),
        ("events.yaml", "type: wedding", "type: other", "exactly one event"),
        ("events.yaml", '"{bus_pickup}"', '"{bus_stop_name}"', "unknown placeholder"),
        ("topics.yaml", r"\bvestimenta\b", "(unclosed", "bad pattern"),
        ("places.yaml", "slug: girona", "slug: figueres", "unique"),
        ("faqs.yaml", "faqs:", "faqs: [", "not valid YAML"),
    ],
)
def test_invalid_content_names_the_problem(
    folder: Path, name: str, old: str, new: str, message: str
) -> None:
    edit(folder, name, old, new)
    with pytest.raises(WeddingContentError, match=re.escape(message)):
        load_content(folder)


def test_the_app_refuses_to_start_with_invalid_content(folder: Path) -> None:
    (folder / "routes.yaml").unlink()
    with pytest.raises(WeddingContentError, match="routes.yaml"):
        create_app(Settings(_env_file=None, wedding_dir=str(folder)))


def test_another_wedding_changes_the_replies_without_changing_code(
    folder: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    edit(folder, "wedding.yaml", "couple: [Lucía, Mateo]", "couple: [Sam, Robin]")
    edit(folder, "wedding.yaml", "name: Lumo", "name: Pixel")
    monkeypatch.setattr(get_settings(), "wedding_dir", str(folder))
    assert "Pixel" in _start_text("en") and "Sam and Robin" in _start_text("en")
    assert "Sam and Robin" in _fixed_text(Intent.BODA, "en")


def test_the_seed_keeps_access_and_accommodation_rows(session: Session) -> None:
    before = {a.name: a.id for a in session.scalars(select(Accommodation))}
    users = len(session.scalars(select(AllowedUser)).all())
    seed_all(session)
    assert {a.name: a.id for a in session.scalars(select(Accommodation))} == before
    assert len(session.scalars(select(AllowedUser)).all()) == users > 0


def test_a_removed_accommodation_is_deactivated_not_deleted(session: Session, folder: Path) -> None:
    edit(folder, "accommodations.yaml", "name: Hostal Mirlo Blanco", "name: Hostal Nuevo")
    seed_all(session, load_content(folder))
    rows = {a.name: a.active for a in session.scalars(select(Accommodation))}
    assert rows["Hostal Mirlo Blanco"] is False and rows["Hostal Nuevo"] is True


def test_the_backend_names_nothing_from_the_example_wedding() -> None:
    content = load_content(EXAMPLE)
    names = [
        *content.wedding.couple,
        content.wedding.assistant.name,
        content.wedding.venue.name,
        content.wedding.venue.town,
        content.wedding.base_town.name,
        content.wedding.region.name,
        *(a.name for a in content.accommodations.options),
    ]
    pattern = re.compile(r"\b(?:" + "|".join(map(re.escape, names)) + r")\b")
    found = [
        f"{path.relative_to(ROOT)}: {match[0]}"
        for path in (ROOT / "backend").rglob("*.py")
        if (match := pattern.search(path.read_text(encoding="utf-8")))
    ]
    assert found == []


def test_the_wedding_language_is_the_fallback_and_limits_the_replies(
    folder: Path, session: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    edit(folder, "wedding.yaml", "default: es", "default: en")
    edit(folder, "wedding.yaml", "supported: [es, en]", "supported: [en]")
    content = load_content(folder)
    monkeypatch.setattr("backend.app.conversation.get_content", lambda: content)
    assert ConversationService._language("/id") == "en"
    assert ConversationService._language("¿Dónde es la boda?") == "en"
