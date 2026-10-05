import json

from datetime import datetime, timezone, timedelta
from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession

from app.db.queries import save_message, schedule_message, get_history_for_summary, mark_collapsed, set_nsfw_allowed, get_or_create_behavior
from app.prompt_loader import load_prompt


PROACTIVE_DECISION_TOOL: dict[str, Any] = {
    "type": "function",
    "function": {
        "name": "proactive_initiative",
        "description": load_prompt("tools/proactive_initiative.txt"),
        "parameters": {
            "type": "object",
            "properties": {
                "decision": {
                    "type": "string",
                    "enum": ["write_now", "schedule", "wait"],
                    "description": "write_now = пишу сейчас, schedule = запланировать на через N минут, wait = не писать сейчас",
                },
                "delay_minutes": {
                    "type": "integer",
                    "description": "если schedule — через сколько минут написать. от 1 до 60",
                    "minimum": 1,
                    "maximum": 60,
                },
                "message": {
                    "type": "string",
                    "description": "текст сообщения если write_now или schedule. коротко, одна мысль, от лица вики",
                },
                "reasoning": {
                    "type": "string",
                    "description": "почему так решила. например: 'соскучилась', 'пользователь занят, подожду', 'он грубил, не хочу писать'",
                },
            },
            "required": ["decision", "reasoning"],
        },
    },
}


UPDATE_USER_NOTES_TOOL: dict[str, Any] = {
    "type": "function",
    "function": {
        "name": "update_user_notes",
        "description": load_prompt("tools/update_user_notes.txt"),
        "parameters": {
            "type": "object",
            "properties": {
                "behavior_summary": {
                    "type": "string",
                    "description": "краткое описание пользователя: характер, отношение ко мне, манера общения, какие у нас отношения",
                },
                "preferences": {
                    "type": "string",
                    "description": "предпочтения: стиль общения, темы, требования к грамотности/стилю, что нравится/не нравится",
                },
            },
            "required": [],
        },
    },
}


                                                                             

NSFW_APPROVE_TOOL: dict[str, Any] = {
    "type": "function",
    "function": {
        "name": "approve_nsfw",
        "description": load_prompt("tools/approve_nsfw.txt"),
        "parameters": {
            "type": "object",
            "properties": {
                "reason": {
                    "type": "string",
                    "description": "почему ты решила разрешить NSFW. например: 'он так нежен со мной, я ему доверяю'",
                },
            },
            "required": ["reason"],
        },
    },
}


FUNCTIONS_SCHEMA: list[dict[str, Any]] = [
    {
        "type": "function",
        "function": {
            "name": "send_message_later",
            "description": load_prompt("tools/send_message_later.txt"),
            "parameters": {
                "type": "object",
                "properties": {
                    "text": {
                        "type": "string",
                        "description": "текст сообщения которое отправится пользователю",
                    },
                    "delay_minutes": {
                        "type": "integer",
                        "description": "через сколько минут отправить сообщение. 0 = прямо сейчас",
                        "minimum": 0,
                        "maximum": 10080,
                    },
                },
                "required": ["text", "delay_minutes"],
            },
        },
    },
    NSFW_APPROVE_TOOL,
    {
        "type": "function",
        "function": {
            "name": "summarize_context",
            "description": load_prompt("tools/summarize_context.txt"),
            "parameters": {
                "type": "object",
                "properties": {
                    "summary": {
                        "type": "string",
                        "description": "краткое саммари что было в диалоге: информация о пользователе, отношениях, событиях, планах. пиши от первого лица",
                    }
                },
                "required": ["summary"],
            },
        },
    },
]


async def execute_tool(tool_name: str, arguments: str, user_id: int, session: AsyncSession) -> str:
    try:
        args = json.loads(arguments)
    except json.JSONDecodeError:
        return '{"error": "invalid json arguments"}'

    if tool_name == "send_message_later":
        return await _handle_send_message_later(args, user_id, session)
    elif tool_name == "summarize_context":
        return await _handle_summarize_context(args, user_id, session)
    elif tool_name == "approve_nsfw":
        return await _handle_approve_nsfw(args, user_id, session)
    else:
        return f'{{"error": "unknown tool: {tool_name}"}}'


async def _handle_send_message_later(args: dict[str, Any], user_id: int, session: AsyncSession) -> str:
    text = args.get("text", "")
    delay_minutes = args.get("delay_minutes", 0)

    if not text or not isinstance(text, str):
        return '{"error": "text is required"}'
    if not isinstance(delay_minutes, int) or delay_minutes < 0:
        return '{"error": "delay_minutes must be a non-negative integer"}'

                                                       
    from app.services.response_processor import is_emoji_only
    if is_emoji_only(text.strip()):
        text = f"приветик.. {text}"

    send_at = datetime.now(timezone.utc) + timedelta(minutes=delay_minutes)

    await schedule_message(session, user_id, text, send_at)
    await save_message(
        session=session,
        user_id=user_id,
        role="assistant",
        content=f"[запланировала сообщение через {delay_minutes} мин: {text[:50]}...]",
        tokens=0,
        tool_name="send_message_later",
    )

    return json.dumps({"scheduled": True, "text": text, "send_at": send_at.isoformat()})


async def _handle_summarize_context(args: dict[str, Any], user_id: int, session: AsyncSession) -> str:
    summary = args.get("summary", "")

    if not summary or not isinstance(summary, str):
        return '{"error": "summary is required"}'

    old_messages = await get_history_for_summary(session, user_id)

    if not old_messages:
        return '{"error": "no messages to summarize"}'

    old_ids = [msg.id for msg in old_messages]
    if old_ids:
        await mark_collapsed(session, old_ids)

    await save_message(
        session=session,
        user_id=user_id,
        role="assistant",
        content=summary,
        tokens=0,
        tool_name="summarize_context",
        collapsed=True,
    )

    message_count = len(old_ids)
    return json.dumps({"summarized": True, "messages_collapsed": message_count, "summary_length": len(summary)})


async def _handle_approve_nsfw(args: dict[str, Any], user_id: int, session: AsyncSession) -> str:
    reason = args.get("reason", "")

    if not reason or not isinstance(reason, str):
        return '{"error": "reason is required"}'

    await set_nsfw_allowed(session, user_id, True)

    await save_message(
        session=session,
        user_id=user_id,
        role="assistant",
        content=f"[NSFW разрешён пользователю. причина: {reason[:100]}]",
        tokens=0,
        tool_name="approve_nsfw",
    )

    return json.dumps({"nsfw_allowed": True, "reason": reason})
