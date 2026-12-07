"""Curated answers to frequent guest questions, read from the wedding's topics.yaml.

Matching is deterministic; for wording the patterns miss, the model may only pick one of
these topic ids (it never writes the answer).
"""

from __future__ import annotations

from backend.app.content import get_content
from backend.app.content.loader import Topic
from backend.app.domain.text import normalize_text

__all__ = ["Topic", "all_topics", "get_topic", "match_topic"]


def all_topics() -> tuple[Topic, ...]:
    return get_content().topics


def get_topic(topic_id: str) -> Topic | None:
    return get_content().topic(topic_id)


def match_topic(text: str) -> Topic | None:
    normalized = normalize_text(text).lstrip("¡¿ ")
    return next((topic for topic in all_topics() if topic.pattern.search(normalized)), None)
