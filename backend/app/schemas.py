from pydantic import BaseModel, ConfigDict, Field


class HealthResponse(BaseModel):
    status: str
    app: str
    environment: str


class TelegramUser(BaseModel):
    id: int
    first_name: str | None = None
    last_name: str | None = None
    username: str | None = None

    model_config = ConfigDict(extra="ignore")

    @property
    def display_name(self) -> str | None:
        parts = [part for part in [self.first_name, self.last_name] if part]
        if parts:
            return " ".join(parts)
        return self.username


class TelegramChat(BaseModel):
    id: int
    type: str | None = None

    model_config = ConfigDict(extra="ignore")


class TelegramMessage(BaseModel):
    message_id: int
    from_user: TelegramUser | None = Field(default=None, alias="from")
    chat: TelegramChat
    text: str | None = None

    model_config = ConfigDict(populate_by_name=True, extra="ignore")


class TelegramUpdate(BaseModel):
    update_id: int
    message: TelegramMessage | None = None

    model_config = ConfigDict(extra="ignore")
