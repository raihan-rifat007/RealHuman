from datetime import datetime, timezone
from typing import Any

import tiktoken

from app.config import settings
from app.db.models import Message

_ENCODING_CACHE: dict[str, tiktoken.Encoding] = {}

                                                         
_RECENT_COUNT = 5
                                                 
_MAX_MSG_TOKENS = 400
                                        
_SYSTEM_NOTES_BUDGET = 500
                                                          
_COMPACTION_BUDGET = settings.compaction_max_tokens


def _get_encoding(model: str = settings.model) -> tiktoken.Encoding:
    if model not in _ENCODING_CACHE:
        try:
            _ENCODING_CACHE[model] = tiktoken.encoding_for_model(model)
        except KeyError:
            _ENCODING_CACHE[model] = tiktoken.get_encoding("cl100k_base")
    return _ENCODING_CACHE[model]


def count_tokens(text: str, model: str = settings.model) -> int:
    if not text:
        return 0
    encoding = _get_encoding(model)
    return len(encoding.encode(text))


def _message_to_entry(msg: Message | dict[str, Any]) -> dict[str, Any]:
    if isinstance(msg, dict):
        entry: dict[str, Any] = {"role": msg.get("role", ""), "content": msg.get("content", "")}
        if msg.get("tool_call_id"):
            entry["tool_call_id"] = msg["tool_call_id"]
        if msg.get("tool_name"):
            entry["name"] = msg["tool_name"]
        return entry
    entry = {"role": msg.role, "content": msg.content}
    if msg.tool_call_id:
        entry["tool_call_id"] = msg.tool_call_id
    if msg.tool_name:
        entry["name"] = msg.tool_name
    return entry


def _truncate_content(content: str, max_tokens: int, encoding: tiktoken.Encoding) -> str:
    """Обрезает содержимое до max_tokens токенов, добавляя '...' если усечено."""
    tokens = encoding.encode(content)
    if len(tokens) <= max_tokens:
        return content
    return encoding.decode(tokens[:max_tokens]) + "..."


def build_proactive_context(
    messages: list[Message | dict[str, Any]],
    behavior: Any | None = None,
    max_tokens: int = 2000,
    model: str = settings.model,
) -> list[dict[str, Any]]:
    """Собирает минимальный контекст для proactive-проверки. Последние 3 сообщения + заметки."""
    encoding = _get_encoding(model)
    result: list[dict[str, Any]] = []
    total_tokens = 0
    budget = max_tokens

                                        
    notes_parts = []
    if behavior:
        if getattr(behavior, "behavior_summary", None):
            notes_parts.append(f"характер: {behavior.behavior_summary}")
        if getattr(behavior, "preferences", None):
            notes_parts.append(f"предпочтения: {behavior.preferences}")
        last_active = getattr(behavior, "last_activity_at", None)
        if last_active:
            try:
                mins_ago = int((datetime.now(timezone.utc) - last_active).total_seconds() / 60)
                if mins_ago < 120:
                    notes_parts.append(f"активность: {mins_ago}мин назад")
                else:
                    notes_parts.append(f"активность: {mins_ago//60}ч назад")
            except Exception:
                pass
        total_inter = getattr(behavior, "total_interactions", 0)
        notes_parts.append(f"диалогов: {total_inter}")

    if notes_parts:
        notes_text = "[" + "; ".join(notes_parts) + "]"
        notes_tokens = len(encoding.encode(notes_text)) + 4
        if total_tokens + notes_tokens <= budget:
            result.append({"role": "system", "content": notes_text})
            total_tokens += notes_tokens

                                                     
    relevant = [
        m for m in messages
        if (isinstance(m, dict) and m.get("role") in ("user", "assistant"))
        or (not isinstance(m, dict) and m.role in ("user", "assistant"))
    ]
    recent = relevant[-_RECENT_COUNT:]

    for msg in recent:
        entry = _message_to_entry(msg)
        if len(entry["content"]) > 300:
            entry["content"] = entry["content"][:300] + "..."
        msg_tokens = len(encoding.encode(entry["content"])) + 4
        if total_tokens + msg_tokens > budget:
            break
        result.append(entry)
        total_tokens += msg_tokens

    return result


def build_context(
    messages: list[Message | dict[str, Any]],
    max_tokens: int = settings.max_context_tokens,
    model: str = settings.model,
) -> list[dict[str, Any]]:
    """
    Агрессивно собирает контекст, укладываясь в max_tokens:
    1. System-заметки (collapsed) — бюджет _SYSTEM_NOTES_BUDGET
    2. Последние _RECENT_COUNT сообщений полностью
    3. Старые сообщения — только если остался бюджет, каждое усечено до _MAX_MSG_TOKENS
    4. Если ничего не влезло — последнее сообщение пользователя
    """
    encoding = _get_encoding(model)
    budget = max_tokens
    total_tokens = 0

    system_notes: list[dict[str, Any]] = []
    compaction_notes: list[dict[str, Any]] = []
    recent_msgs: list[dict[str, Any]] = []
    older_msgs: list[dict[str, Any]] = []

                                    
                                                                                    
                                                                            
                                                    
                                                            
                                             
    non_tool: list[dict[str, Any]] = []
    for msg in messages:
        entry = _message_to_entry(msg)
        if entry["role"] == "tool":
            continue
        if hasattr(msg, "collapsed") and msg.collapsed:
            tool_name = getattr(msg, "tool_name", None)
            if tool_name == "compaction":
                compaction_notes.append(entry)
            elif tool_name == "compacted":
                continue
            else:
                system_notes.append(entry)
        else:
            non_tool.append(entry)

                                                    
    if len(non_tool) <= _RECENT_COUNT:
        recent_msgs = non_tool
    else:
        older_msgs = non_tool[:-_RECENT_COUNT]
        recent_msgs = non_tool[-_RECENT_COUNT:]

    result: list[dict[str, Any]] = []

                                                                                   
    if compaction_notes:
        entry = compaction_notes[-1]                        
        content = "[сжатая история диалога]\n" + entry["content"]
        budget_for_note = min(budget - total_tokens, _COMPACTION_BUDGET)
        if budget_for_note > 20:
            truncated = _truncate_content(content, budget_for_note, encoding)
            result.append({"role": "system", "content": truncated})
            total_tokens += len(encoding.encode(truncated)) + 4

                                                     
    for entry in system_notes[-3:]:                  
        content = entry["content"]
        msg_tokens = len(encoding.encode(content)) + 4
        if total_tokens + msg_tokens <= min(budget, _SYSTEM_NOTES_BUDGET):
            result.append(entry)
            total_tokens += msg_tokens

                                                                                                 
                                                                                             
    remaining_budget = budget - total_tokens
    if remaining_budget > 100 and older_msgs:
        for entry in older_msgs[-10:]:                                          
            content = entry["content"]
            truncated = _truncate_content(content, _MAX_MSG_TOKENS, encoding)
            msg_tokens = len(encoding.encode(truncated)) + 4
            if total_tokens + msg_tokens <= budget:
                entry_copy = dict(entry, content=truncated)
                result.append(entry_copy)
                total_tokens += msg_tokens
            else:
                break

                                                                                          
    for entry in recent_msgs:
        content = entry["content"]
        msg_tokens = len(encoding.encode(content)) + 4
        if total_tokens + msg_tokens <= budget:
            result.append(entry)
            total_tokens += msg_tokens
        else:
                                                                            
            remaining = budget - total_tokens - 4
            if remaining > 20:
                entry_copy = dict(entry, content=_truncate_content(content, remaining, encoding))
                result.append(entry_copy)
                total_tokens = budget
            break

                                                 
    if not result:
        last_user_msg = None
        for msg in reversed(messages):
            entry = _message_to_entry(msg)
            if entry["role"] == "user":
                last_user_msg = entry
                break
        if last_user_msg:
            content = last_user_msg["content"]
            max_len = max(budget - 4, 20)
            last_user_msg["content"] = _truncate_content(content, max_len, encoding)
            return [last_user_msg]
        return []

    return result
