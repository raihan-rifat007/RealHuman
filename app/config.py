from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")

    bot_token: str = Field(min_length=1)
    admin_tg_id: int = 0
    api_key: str = Field(min_length=1)
    base_url: str = "https://openrouter.ai/api/v1"
    model: str = "openai/gpt-4o-mini"
    provider: str = "alibaba"
    db_dsn: str = "postgresql+asyncpg://pippo:pippo_secret@localhost:5432/pippo_bot"
    max_context_tokens: int = 10_000
    llm_max_tokens: int = 1024
    scheduler_interval_seconds: int = 5
    max_tool_iterations: int = 5
    message_delay_min: float = 2.0
    message_delay_max: float = 5.0
    thinking_delay_min: float = 1.5
    thinking_delay_max: float = 4.0
    proactive_interval_minutes: int = 10
    proactive_min_interactions: int = 3
    proactive_cooldown_seconds: int = 120
    proactive_context_tokens: int = 2500
    proactive_max_tokens: int = 1024
    proactive_temperature: float = 1.1
    compaction_enabled: bool = True
    compaction_model: str = "deepseek/deepseek-chat-v3-0324:free"
    compaction_provider: str = ""
    compaction_trigger_tokens: int = 5000
    compaction_min_messages: int = 8
    compaction_keep_recent: int = 5
    compaction_max_tokens: int = 1024
    compaction_temperature: float = 0.3


settings = Settings()
