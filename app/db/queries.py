from datetime import datetime, timedelta, timezone
from typing import Any

from sqlalchemy import select, func, delete, update, text
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models import Message, ScheduledMessage, User, UserBehavior
from app.db.compression import compress_text, decompress_content


def _materialize(session: AsyncSession, messages: list[Message]) -> list[Message]:
    """Распаковывает ZSTD-сжатое содержимое в поле content (in-memory).

    Отцепляем объекты от сессии (expunge) — иначе распаковка in-memory пометит их
    «грязными» и следующий commit запишет полный текст обратно в БД,
    сведя на нет экономию места от сжатия.
    """
    for m in messages:
        if m.compressed and m.content_compressed is not None:
            m.content = decompress_content(m.content, m.content_compressed, m.compressed)
        session.expunge(m)
    return messages


async def get_or_create_user(session: AsyncSession, user_id: int, first_name: str | None = None, last_name: str | None = None, username: str | None = None) -> User:
    result = await session.get(User, user_id)
    if result is not None:
        if first_name is not None and result.first_name != first_name:
            result.first_name = first_name
        if last_name is not None and result.last_name != last_name:
            result.last_name = last_name
        if username is not None and result.username != username:
            result.username = username
        if first_name is not None or last_name is not None or username is not None:
            await session.commit()
        return result
    user = User(user_id=user_id, first_name=first_name, last_name=last_name, username=username)
    session.add(user)
    await session.commit()
    return user


async def save_message(session: AsyncSession, user_id: int, role: str, content: str, tokens: int = 0, tool_call_id: str | None = None, tool_name: str | None = None, collapsed: bool = False) -> Message:
    compressed_data = compress_text(content)
    message = Message(
        user_id=user_id,
        role=role,
                                                                                           
        content="" if compressed_data is not None else content,
        content_compressed=compressed_data,
        compressed=compressed_data is not None,
        tokens=tokens,
        tool_call_id=tool_call_id,
        tool_name=tool_name,
        collapsed=collapsed,
    )
    session.add(message)
    await session.commit()
    return message


async def get_history(session: AsyncSession, user_id: int, limit_tokens: int) -> list[Message]:
    result = await session.execute(
        select(Message)
        .where(Message.user_id == user_id)
        .order_by(Message.created_at.desc())
        .limit(500)
    )
    newest_first: list[Message] = list(result.scalars().all())

    # Walk newest-first so the token budget is spent on the most recent
    # messages. The old oldest-first loop with `break` filled the budget
    # with the oldest messages and dropped the recent conversation entirely.
    # Oversized messages are skipped instead of discarding everything after
    # them.
    selected: list[Message] = []
    total_tokens = 0
    for msg in newest_first:
        if total_tokens + msg.tokens > limit_tokens:
            continue
        selected.append(msg)
        total_tokens += msg.tokens

    selected.reverse()
    return _materialize(session, selected)


async def get_history_for_summary(session: AsyncSession, user_id: int) -> list[Message]:
    result = await session.execute(
        select(Message)
        .where(Message.user_id == user_id, Message.collapsed == False)
        .order_by(Message.created_at.asc())
        .limit(1000)
    )
    return _materialize(session, list(result.scalars().all()))


async def mark_collapsed(session: AsyncSession, message_ids: list[int]):
    await session.execute(
        update(Message)
        .where(Message.id.in_(message_ids))
        .values(collapsed=True)
    )
    await session.commit()


async def mark_compacted(session: AsyncSession, message_ids: list[int]):
    """Помечает старые сообщения как свёрнутые в compaction-саммари.

    Обнуляем tokens — эти сообщения больше не попадают в контекст,
    поэтому не должны съедать токеновый бюджет get_history.
    """
    if not message_ids:
        return
    await session.execute(
        update(Message)
        .where(Message.id.in_(message_ids))
        .values(collapsed=True, tool_name="compacted", tokens=0)
    )
    await session.commit()


async def get_pending_messages(session: AsyncSession) -> list[ScheduledMessage]:
    now = datetime.now(timezone.utc)
    result = await session.execute(
        select(ScheduledMessage)
        .where(ScheduledMessage.sent == False, ScheduledMessage.send_at <= now)
        .order_by(ScheduledMessage.send_at.asc())
    )
    return list(result.scalars().all())


async def mark_sent(session: AsyncSession, message_id: int):
    message = await session.get(ScheduledMessage, message_id)
    if message is not None:
        message.sent = True
        await session.commit()


async def schedule_message(session: AsyncSession, user_id: int, text: str, send_at: datetime):
    sm = ScheduledMessage(user_id=user_id, text=text, send_at=send_at)
    session.add(sm)
    await session.commit()
    return sm


async def get_total_tokens(session: AsyncSession, user_id: int) -> int:
    result = await session.execute(
        select(func.coalesce(func.sum(Message.tokens), 0))
        .where(Message.user_id == user_id)
    )
    return result.scalar() or 0


async def get_or_create_behavior(session: AsyncSession, user_id: int) -> UserBehavior:
    result = await session.get(UserBehavior, user_id)
    if result is not None:
        return result
    behavior = UserBehavior(user_id=user_id)
    session.add(behavior)
    await session.commit()
    return behavior


async def update_behavior_notes(
    session: AsyncSession,
    user_id: int,
    behavior_summary: str | None = None,
    preferences: str | None = None,
    rating: float | None = None,
) -> UserBehavior:
    behavior = await get_or_create_behavior(session, user_id)
    if behavior_summary is not None:
        behavior.behavior_summary = behavior_summary
    if preferences is not None:
        behavior.preferences = preferences
    if rating is not None:
        behavior.rating = rating
    await session.commit()
    return behavior


async def update_last_activity(session: AsyncSession, user_id: int):
    behavior = await get_or_create_behavior(session, user_id)
    behavior.last_activity_at = datetime.now(timezone.utc)
    behavior.total_interactions = (behavior.total_interactions or 0) + 1
    await session.commit()


async def get_all_users(session: AsyncSession) -> list[User]:
    result = await session.execute(select(User))
    return list(result.scalars().all())


async def has_pending_scheduled(session: AsyncSession, user_id: int) -> bool:
    result = await session.execute(
        select(ScheduledMessage.id)
        .where(ScheduledMessage.user_id == user_id, ScheduledMessage.sent == False)
        .limit(1)
    )
    return result.scalar() is not None


async def cleanup_expired_scheduled(session: AsyncSession, days: int = 30):
    cutoff = datetime.now(timezone.utc) - timedelta(days=days)
    await session.execute(
        delete(ScheduledMessage)
        .where(ScheduledMessage.sent == True, ScheduledMessage.created_at < cutoff)
    )
    await session.commit()


                                                                                


async def count_users(session: AsyncSession) -> int:
    result = await session.execute(select(func.count(User.user_id)))
    return result.scalar() or 0


async def count_all_tokens(session: AsyncSession) -> int:
    result = await session.execute(
        select(func.coalesce(func.sum(Message.tokens), 0))
    )
    return result.scalar() or 0


async def count_all_messages(session: AsyncSession) -> int:
    result = await session.execute(select(func.count(Message.id)))
    return result.scalar() or 0


async def get_all_users_paginated(session: AsyncSession, offset: int, limit: int) -> list[User]:
    result = await session.execute(
        select(User).order_by(User.created_at.desc()).offset(offset).limit(limit)
    )
    return list(result.scalars().all())


async def get_user_stats(session: AsyncSession, user_id: int) -> dict[str, Any]:
    """Returns user statistics for the admin panel."""
    user = await session.get(User, user_id)
    if not user:
        return {}

    msg_count_result = await session.execute(
        select(func.count(Message.id)).where(Message.user_id == user_id)
    )
    msg_count = msg_count_result.scalar() or 0

    tokens_result = await session.execute(
        select(func.coalesce(func.sum(Message.tokens), 0)).where(Message.user_id == user_id)
    )
    total_tokens = tokens_result.scalar() or 0

                                         
    next_scheduled = None
    sched_result = await session.execute(
        select(ScheduledMessage)
        .where(ScheduledMessage.user_id == user_id, ScheduledMessage.sent == False)
        .order_by(ScheduledMessage.send_at.asc())
        .limit(1)
    )
    sched = sched_result.scalar_one_or_none()
    if sched:
        time_until = (sched.send_at - datetime.now(timezone.utc)).total_seconds()
        next_scheduled = {
            "text": sched.text[:100],
            "time_until_seconds": max(0, int(time_until)),
        }

    behavior = await session.get(UserBehavior, user_id)

                                                                   
    last_msg_result = await session.execute(
        select(Message)
        .where(Message.user_id == user_id)
        .order_by(Message.created_at.desc())
        .limit(3)
    )
    last_msgs = list(last_msg_result.scalars().all())
    context_preview = ""
    for m in reversed(last_msgs):
        role_mark = "👤" if m.role == "user" else "🤖"
        content = decompress_content(m.content, m.content_compressed, m.compressed)
        context_preview += f"{role_mark} {content[:100]}\n"

                        
    rating = behavior.rating if behavior and behavior.rating else None

    return {
        "user_id": user_id,
        "first_name": user.first_name or "",
        "last_name": user.last_name or "",
        "banned": user.banned,
        "message_count": msg_count,
        "total_tokens": total_tokens,
        "next_scheduled": next_scheduled,
        "context_preview": context_preview.strip(),
        "behavior_summary": behavior.behavior_summary if behavior else None,
        "preferences": behavior.preferences if behavior else None,
        "rating": rating,
        "sympathy": behavior.sympathy if behavior and behavior.sympathy is not None else 65.0,
        "total_interactions": behavior.total_interactions if behavior else 0,
    }


async def delete_user_context(session: AsyncSession, user_id: int) -> bool:
    """Deletes the user messages, scheduled messages, and behavior data."""
    user = await session.get(User, user_id)
    if not user:
        return False

    await session.execute(
        delete(ScheduledMessage).where(ScheduledMessage.user_id == user_id)
    )
    await session.execute(
        delete(Message).where(Message.user_id == user_id)
    )
    await session.execute(
        delete(UserBehavior).where(UserBehavior.user_id == user_id)
    )
    await session.commit()
    return True


async def ban_user(session: AsyncSession, user_id: int) -> bool:
    user = await session.get(User, user_id)
    if not user:
        return False
    user.banned = True
    await session.commit()
    return True


async def unban_user(session: AsyncSession, user_id: int) -> bool:
    user = await session.get(User, user_id)
    if not user:
        return False
    user.banned = False
    await session.commit()
    return True


async def is_user_banned(session: AsyncSession, user_id: int) -> bool:
    user = await session.get(User, user_id)
    return user.banned if user else False


async def get_last_assistant_message(session: AsyncSession, user_id: int) -> str | None:
    """Returns the latest assistant message excluding tool messages."""
    result = await session.execute(
        select(Message)
        .where(Message.user_id == user_id, Message.role == "assistant", Message.tool_call_id.is_(None))
        .order_by(Message.created_at.desc())
        .limit(1)
    )
    msg = result.scalar_one_or_none()
    if msg:
        content = decompress_content(msg.content, msg.content_compressed, msg.compressed)
        if content and not content.startswith("["):
            return content
    return None


async def update_sympathy(session: AsyncSession, user_id: int, new_value: float) -> bool:
    """Sets the user sympathy score manually."""
    behavior = await get_or_create_behavior(session, user_id)
    behavior.sympathy = max(0.0, min(100.0, new_value))
    await session.commit()
    return True


async def update_last_proactive(
    session: AsyncSession,
    user_id: int,
    message_text: str,
) -> None:
    """Updates information about the latest proactive message."""
    behavior = await get_or_create_behavior(session, user_id)
    now = datetime.now(timezone.utc)
    behavior.last_proactive_sent_at = now
    behavior.last_proactive_message_text = message_text[:200]
    await session.commit()



async def get_last_user_message_time(session: AsyncSession, user_id: int) -> datetime | None:
    """Returns the latest user message time excluding tool messages."""
    from app.db.models import Message
    result = await session.execute(
        select(Message.created_at)
        .where(Message.user_id == user_id, Message.role == "user")
        .order_by(Message.created_at.desc())
        .limit(1)
    )
    return result.scalar_one_or_none()


async def count_recent_proactive_messages(
    session: AsyncSession,
    user_id: int,
    minutes: int = 120,
) -> int:
    """Returns the number of proactive messages sent during the last N minutes."""
    from app.db.models import Message
    cutoff = datetime.now(timezone.utc) - timedelta(minutes=minutes)
    result = await session.execute(
        select(func.count(Message.id))
        .where(
            Message.user_id == user_id,
            Message.role == "assistant",
            Message.tool_name == "proactive_initiative",
            Message.created_at >= cutoff,
        )
    )
    return result.scalar() or 0


async def set_nsfw_allowed(session: AsyncSession, user_id: int, allowed: bool) -> bool:
    """Sets the nsfw_allowed flag for a user."""
    behavior = await get_or_create_behavior(session, user_id)
    behavior.nsfw_allowed = allowed
    await session.commit()
    return True


async def get_nsfw_allowed(session: AsyncSession, user_id: int) -> bool:
    """Returns the nsfw_allowed flag for a user."""
    behavior = await get_or_create_behavior(session, user_id)
    return behavior.nsfw_allowed


async def get_writing_style(session: AsyncSession, user_id: int) -> dict | None:
    """Returns the user writing-style analysis."""
    import json
    behavior = await get_or_create_behavior(session, user_id)
    if behavior.writing_style:
        try:
            return json.loads(behavior.writing_style)
        except (json.JSONDecodeError, TypeError):
            pass
    return None


async def save_writing_style(session: AsyncSession, user_id: int, style_data: dict) -> None:
    """Saves the user writing-style analysis."""
    import json
    behavior = await get_or_create_behavior(session, user_id)
    behavior.writing_style = json.dumps(style_data, ensure_ascii=False)
    await session.commit()


async def get_style_adaptations(session: AsyncSession, user_id: int) -> dict | None:
    """Returns style adaptation settings for a user."""
    import json
    behavior = await get_or_create_behavior(session, user_id)
    if behavior.style_adaptations:
        try:
            return json.loads(behavior.style_adaptations)
        except (json.JSONDecodeError, TypeError):
            pass
    return None


async def save_style_adaptations(session: AsyncSession, user_id: int, adaptations_data: dict) -> None:
    """Saves style adaptation settings for a user."""
    import json
    behavior = await get_or_create_behavior(session, user_id)
    behavior.style_adaptations = json.dumps(adaptations_data, ensure_ascii=False)
    await session.commit()


async def run_migrations(session: AsyncSession):
    """Adds missing compatibility columns to existing tables."""
    for stmt in [
        "ALTER TABLE users ADD COLUMN IF NOT EXISTS banned BOOLEAN NOT NULL DEFAULT FALSE",
        "ALTER TABLE users ADD COLUMN IF NOT EXISTS first_name TEXT",
        "ALTER TABLE users ADD COLUMN IF NOT EXISTS last_name TEXT",
        "ALTER TABLE users ADD COLUMN IF NOT EXISTS username TEXT",
        "ALTER TABLE user_behaviors ADD COLUMN IF NOT EXISTS rating REAL",
        "ALTER TABLE user_behaviors ADD COLUMN IF NOT EXISTS detected_gender TEXT",
        "ALTER TABLE user_behaviors ADD COLUMN IF NOT EXISTS nsfw_allowed BOOLEAN NOT NULL DEFAULT FALSE",
        "ALTER TABLE user_behaviors ADD COLUMN IF NOT EXISTS writing_style TEXT",
        "ALTER TABLE user_behaviors ADD COLUMN IF NOT EXISTS style_adaptations TEXT",
        "ALTER TABLE user_behaviors ADD COLUMN IF NOT EXISTS sympathy REAL DEFAULT 65.0",
        "ALTER TABLE user_behaviors ADD COLUMN IF NOT EXISTS sympathy_ban_until TIMESTAMPTZ",
        "ALTER TABLE user_behaviors ADD COLUMN IF NOT EXISTS last_proactive_sent_at TIMESTAMPTZ",
        "ALTER TABLE user_behaviors ADD COLUMN IF NOT EXISTS last_proactive_message_text TEXT",
        "ALTER TABLE user_behaviors ADD COLUMN IF NOT EXISTS last_nudge_sent_at TIMESTAMPTZ",
        "ALTER TABLE messages ADD COLUMN IF NOT EXISTS content_compressed BYTEA",
        "ALTER TABLE messages ADD COLUMN IF NOT EXISTS compressed BOOLEAN NOT NULL DEFAULT FALSE",
    ]:
        try:
            await session.execute(text(stmt))
        except Exception:
            pass
    await session.commit()
