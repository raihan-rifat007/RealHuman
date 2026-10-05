"""
Proactive service — периодически проверяет пользователей и решает,
написать ли им первой, используя LLM для принятия решения.

Ключевые принципы:
  • Нейронка сама решает, хочет ли написать — без технических ограничений
  • Нет rate limits — нейронка может писать каждый цикл, если хочет
  • Единственный guard — дедупликация _is_similar_message
  • apply_response_safety применяется ко всем сообщениям

Time override: использует app.services.time_utils.now() для тестирования.
"""

import asyncio
import json
import logging
import re

from datetime import datetime, timezone, timedelta

from sqlalchemy.ext.asyncio import async_sessionmaker, AsyncSession

from app.services.message_sender import MessageSender
from app.services.time_utils import now

from app.config import settings
from app.db.queries import (
    get_all_users,
    get_history,
    get_or_create_behavior,
    has_pending_scheduled,
    update_behavior_notes,
    save_message,
    schedule_message,
    is_user_banned,
    update_last_proactive,
)
from app.llm.client import LLMClient
from app.llm.context_manager import build_proactive_context, count_tokens
from app.llm.tools import PROACTIVE_DECISION_TOOL, UPDATE_USER_NOTES_TOOL
from app.prompt_loader import load_prompt
from app.services.response_processor import apply_response_safety

logger = logging.getLogger(__name__)

ADMIN_ID = settings.admin_tg_id

PROACTIVE_SYSTEM_PROMPT = load_prompt("proactive_system_prompt.txt")


async def proactive_loop(sender: MessageSender, session_factory: async_sessionmaker[AsyncSession], llm_client: LLMClient):
    logger.info("proactive loop started (interval=%d min)", settings.proactive_interval_minutes)

    while True:
        try:
            await _process_all_users(sender, session_factory, llm_client)
        except Exception as e:
            logger.error("proactive cycle error: %s", e)

        await asyncio.sleep(settings.proactive_interval_minutes * 60)


async def _process_all_users(
    sender: MessageSender,
    session_factory: async_sessionmaker[AsyncSession],
    llm_client: LLMClient,
):
    async with session_factory() as session:
        users = await get_all_users(session)

    for user in users:
        if ADMIN_ID > 0 and user.user_id == ADMIN_ID:
            continue
        try:
            await _process_user(sender, session_factory, llm_client, user.user_id)
            await asyncio.sleep(1.5)
        except Exception as e:
            logger.error("proactive check failed for user %s: %s", user.user_id, e)


async def _process_user(
    sender: MessageSender,
    session_factory: async_sessionmaker[AsyncSession],
    llm_client: LLMClient,
    user_id: int,
):
                                                                               
    async with session_factory() as session:
        if await is_user_banned(session, user_id):
            return

        behavior = await get_or_create_behavior(session, user_id)

        if (behavior.total_interactions or 0) < settings.proactive_min_interactions:
            return

        if await has_pending_scheduled(session, user_id):
            behavior.last_proactive_check = now()
            await session.commit()
            return

        if behavior.last_proactive_check:
            elapsed = (now() - behavior.last_proactive_check).total_seconds()
            if elapsed < settings.proactive_cooldown_seconds:
                return

                                                                               
    async with session_factory() as session:
        history = await get_history(session, user_id, settings.proactive_context_tokens)
        if not history:
            return

        behavior = await get_or_create_behavior(session, user_id)
        messages = build_proactive_context(history, behavior, settings.proactive_context_tokens)

    tools = [PROACTIVE_DECISION_TOOL, UPDATE_USER_NOTES_TOOL]

    try:
        response = await llm_client.chat_completion(
            messages=[
                {"role": "system", "content": PROACTIVE_SYSTEM_PROMPT},
                *messages,
            ],
            tools=tools,
            max_tokens=settings.proactive_max_tokens,
            temperature=settings.proactive_temperature,
        )

        choice = response.first_choice_message

        if not choice.tool_calls:
            return

        decision_text = None
        decision_action = "wait"
        decision_delay = 0
        decision_reasoning = ""

        for tool_call in choice.tool_calls:
            tool_name = tool_call["function"]["name"]
            try:
                args = json.loads(tool_call["function"]["arguments"])
            except json.JSONDecodeError:
                continue

            if tool_name == "update_user_notes":
                async with session_factory() as session:
                    await update_behavior_notes(
                        session=session,
                        user_id=user_id,
                        behavior_summary=args.get("behavior_summary"),
                        preferences=args.get("preferences"),
                    )

            elif tool_name == "proactive_initiative":
                decision_action = args.get("decision", "wait")
                decision_delay = args.get("delay_minutes", 0)
                decision_text = args.get("message", "")
                decision_reasoning = args.get("reasoning", "")

        logger.info(
            "proactive [user=%s] decision=%s delay=%s reasoning=%s",
            user_id, decision_action, decision_delay, decision_reasoning,
        )

        if decision_action in ("write_now", "schedule") and decision_text:
                                                                            
            safe_text = apply_response_safety(decision_text.strip(), user_id=user_id)

                                                                           
            async with session_factory() as session:
                behavior = await get_or_create_behavior(session, user_id)
                if behavior.last_proactive_message_text:
                    last_msg = behavior.last_proactive_message_text.lower().strip()
                    if _is_similar_message(last_msg, safe_text.lower().strip()):
                        logger.info(
                            "proactive dedup [user=%s] skipping similar: %r ~ %r",
                            user_id, last_msg[:40], safe_text[:40],
                        )
                        return

                                                                           
            async with session_factory() as session:
                if decision_action == "write_now":
                    await sender.send_message(chat_id=user_id, text=safe_text)
                    await save_message(
                        session=session,
                        user_id=user_id,
                        role="assistant",
                        content=safe_text,
                        tokens=count_tokens(safe_text),
                    )
                    await update_last_proactive(session, user_id, safe_text)
                    logger.info("proactive wrote to user %s: %s", user_id, safe_text[:80])

                elif decision_action == "schedule" and decision_delay > 0:
                    send_at = now().replace(second=0, microsecond=0) + timedelta(minutes=decision_delay)
                    await schedule_message(session, user_id, safe_text, send_at)
                    await save_message(
                        session=session,
                        user_id=user_id,
                        role="assistant",
                        content=f"[scheduled message in {decision_delay} min: {safe_text[:50]}...]",
                        tokens=0,
                        tool_name="proactive_initiative",
                    )
                    await update_last_proactive(session, user_id, safe_text)
                    logger.info(
                        "proactive scheduled for user %s in %d min: %s",
                        user_id, decision_delay, safe_text[:80],
                    )

        async with session_factory() as session:
            beh = await get_or_create_behavior(session, user_id)
            beh.last_proactive_check = now()
            await session.commit()

    except Exception as e:
        logger.error("proactive LLM call failed for user %s: %s", user_id, e)


def _clean_word(w: str) -> str:
    """Очищает слово от пунктуации, оставляя только буквы и цифры."""
    return re.sub(r'[^а-яёa-z0-9]', '', w.lower())


def _is_similar_message(a: str, b: str) -> bool:
    """Проверяет, являются ли два сообщения 'похожими' для целей дедупликации.
    Сравнивает ключевые слова (без пунктуации): если 50%+ слов совпадают — считаем похожими.
    """
    if not a or not b:
        return False
    words_a = {_clean_word(w) for w in a.split() if _clean_word(w)}
    words_b = {_clean_word(w) for w in b.split() if _clean_word(w)}
    if not words_a or not words_b:
        return False
    intersection = words_a & words_b
    ratio = len(intersection) / max(len(words_a), len(words_b))
    return ratio >= 0.5
