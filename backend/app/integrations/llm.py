import logging

from openai import OpenAI

from backend.app.core.config import Settings
from backend.app.integrations.observability import get_openai_class

logger = logging.getLogger(__name__)


class LLMClient:
    def __init__(self, settings: Settings) -> None:
        self.settings = settings
        self._client: OpenAI | None = None

    @property
    def available(self) -> bool:
        return bool(self.settings.llm_api_key)

    @property
    def client(self) -> OpenAI:
        if self._client is None:
            cls = get_openai_class(self.settings)
            self._client = cls(api_key=self.settings.llm_api_key)
        return self._client

    def complete_json(
        self, system_prompt: str, user_prompt: str, *, timeout: float = 10.0
    ) -> str | None:
        """A JSON object as text, for parsing into a schema. None when unavailable or failing."""
        if not self.available:
            return None
        model = self.settings.llm_model or "gpt-4o-mini"
        try:
            # One attempt: the SDK's automatic retries would stretch the wait past `timeout`.
            response = self.client.with_options(max_retries=0).chat.completions.create(
                model=model,
                messages=[
                    {"role": "system", "content": system_prompt},
                    {"role": "user", "content": user_prompt},
                ],
                temperature=0,
                max_tokens=300,
                response_format={"type": "json_object"},
                timeout=timeout,
            )
            return response.choices[0].message.content
        except Exception:
            logger.exception("llm_json_failed")
            return None

    def compose(
        self, system_prompt: str, user_prompt: str, *, timeout: float | None = None
    ) -> str | None:
        if not self.available:
            return None

        model = self.settings.llm_model or "gpt-4o-mini"
        try:
            client = self.client.with_options(timeout=timeout) if timeout else self.client
            response = client.chat.completions.create(
                model=model,
                messages=[
                    {"role": "system", "content": system_prompt},
                    {"role": "user", "content": user_prompt},
                ],
                temperature=0.3,
                max_tokens=800,
            )
            return response.choices[0].message.content
        except Exception:
            logger.exception("llm_compose_failed")
            return None
