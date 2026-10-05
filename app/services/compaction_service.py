"""Компакция истории — сжатие длинного контекста через дешёвую LLM.

Когда история диалога превышает порог по токенам, старая часть переписывается
отдельной бесплатной моделью в компактный саммари. Основная модель получает
короткий саммари + свежие сообщения вместо полной истории — экономия токенов
и денег на каждом запросе.

Trigger: автоматически перед отправкой контекста основной модели.
"""

from __future__ import annotations

import logging

from sqlalchemy.ext.asyncio import AsyncSession

from app.config import settings
from app.db.models import Message
from app.db.queries import get_history_for_summary, mark_compacted, save_message
from app.llm.client import LLMClient
from app.llm.context_manager import count_tokens
from app.prompt_loader import load_prompt

logger = logging.getLogger(__name__)

COMPACTION_SYSTEM_PROMPT = load_prompt("compaction.txt")

                                                                      
                                                         
COMPACTION_TOOL_NAME = "compaction"


def _build_transcript(messages: list[Message]) -> str:
    """Собирает текстовую стенограмму из сообщений (роль: текст)."""
    lines: list[str] = []
    for m in messages:
        role = "пользователь" if m.role == "user" else "вика"
        content = (m.content or "").replace("\n", " ").strip()
        if content:
            lines.append(f"{role}: {content}")
    return "\n".join(lines)


async def _call_compactor(llm_client: LLMClient, transcript: str) -> str | None:
    """Вызывает дешёвую LLM для сжатия стенограммы. Возвращает None при ошибке."""
    provider_order = [settings.compaction_provider] if settings.compaction_provider else []
    try:
        response = await llm_client.chat_completion(
            messages=[
                {"role": "system", "content": COMPACTION_SYSTEM_PROMPT},
                {"role": "user", "content": transcript},
            ],
            max_tokens=settings.compaction_max_tokens,
            temperature=settings.compaction_temperature,
            model=settings.compaction_model,
            provider_order=provider_order,
                                                                                          
            timeout_seconds=30,
        )
        content = response.first_choice_message.content
        if content and content.strip():
            return content.strip()
    except Exception as e:
        logger.error("compaction LLM call failed: %s", e)
    return None


async def compact_history(
    session: AsyncSession,
    llm_client: LLMClient,
    user_id: int,
) -> bool:
    """Сжимает не-свёрнутую историю пользователя в один саммари.

    Возвращает True если компакция выполнена, иначе False.
    """
    messages = await get_history_for_summary(session, user_id)
    if not messages:
        return False

                                                                   
    keep_recent = max(settings.compaction_keep_recent, 1)
    if len(messages) <= keep_recent:
        return False

    to_compact = messages[:-keep_recent]
    if not to_compact:
        return False

    transcript = _build_transcript(to_compact)
    if not transcript.strip():
        return False

    summary = await _call_compactor(llm_client, transcript)
    if not summary:
        return False

    ids = [m.id for m in to_compact]
    await mark_compacted(session, ids)
    await save_message(
        session=session,
        user_id=user_id,
        role="assistant",
        content=summary,
        tokens=count_tokens(summary),
        tool_name=COMPACTION_TOOL_NAME,
        collapsed=True,
    )

    logger.info(
        "compaction [user=%s]: %d msgs -> %d tokens summary",
        user_id, len(ids), count_tokens(summary),
    )
    return True


async def maybe_compact_history(
    session: AsyncSession,
    llm_client: LLMClient,
    user_id: int,
    history: list[Message],
) -> bool:
    """Запускает компакцию, если история превысила порог по токенам."""
    if not settings.compaction_enabled:
        return False

    total_tokens = sum(m.tokens or 0 for m in history)
    if total_tokens < settings.compaction_trigger_tokens:
        return False

                                               
    non_collapsed = [m for m in history if not m.collapsed and m.role in ("user", "assistant")]
    if len(non_collapsed) < settings.compaction_min_messages:
        return False

    return await compact_history(session, llm_client, user_id)
