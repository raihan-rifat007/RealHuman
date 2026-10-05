import asyncio
import json
import random
import re
from datetime import datetime, timezone, timedelta
from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession

from app.services.message_sender import MessageSender

from app.config import settings
from app.db.models import User
from app.db.queries import (
    get_history,
    save_message,
    update_last_activity,
    get_or_create_behavior,
    get_writing_style,
    save_writing_style,
    get_style_adaptations,
    save_style_adaptations,
    get_last_assistant_message,
)
from app.llm.client import LLMClient
from app.llm.context_manager import count_tokens, build_context
from app.llm.tools import FUNCTIONS_SCHEMA, execute_tool
from app.prompt_loader import load_prompt
from app.services.compaction_service import maybe_compact_history
from app.services.response_processor import strip_markdown, split_messages, is_emoji_only, add_intentional_typos, get_typo_rate_from_copy_level, strip_emojis, apply_response_safety
from app.services.style_analyzer import (
    analyze_single_message,
    merge_style_signal,
    detect_style_feedback,
    style_to_prompt,
    adaptations_to_prompt,
)
from app.services.sympathy_engine import (
    analyze_tone,
    clamp_sympathy,
    get_sympathy_descriptor,
    get_copy_instruction,
    get_copy_level,
    get_response_delay,
    should_respond,
    get_sympathy_ban_duration,
)

                                                                                
                                                            
                                                                                   
                                                                                
SYSTEM_PROMPT = load_prompt("system_prompt.txt")
STYLE_ADAPTATION_INSTRUCTIONS = load_prompt("style_adaptation.txt")

                                                                               
_SYSTEM_REQUIREMENT_PATTERNS = [
    (re.compile(r"(?i)(?:пиши|говори|отвечай|начинай|увеличивай|ставь)\s+(?:с\s+)?(?:больш[а-я]+|заглавн[а-я]+|перв[а-я]+).*(?:букв[а-я]*|символ[а-я]*)"), "писать с большой буквы"),
    (re.compile(r"(?i)(?:с\s+)?большо[а-я]+\s+букв[а-я]+|больша[а-я]+\s+букв[а-я]+|заглавн[а-я]+\s+букв[а-я]+"), "писать с большой буквы"),
    (re.compile(r"(?i)(?:пиши|давай|используй)\s+(?:без|не|маленьк).*(?:букв)"), "писать с большой буквы"),
    (re.compile(r"(?i)(?:размер|высот[а-я]+|регистр).{0,20}(?:букв[а-я]*|шрифт)"), "писать с большой буквы"),
    (re.compile(r"(?i)перв[а-я]+\s+букв[а-я]*"), "писать с большой буквы"),
    (re.compile(r"(?i)(?:прошу|попросил|хочет|должна|можешь).{0,30}(?:больш[а-я]+|заглавн[а-я]+|перв[а-я]+).{0,20}(?:букв[а-я]*|символ[а-я]*)"), "писать с большой буквы"),
    (re.compile(r"(?i)(?:пиши|давай|оставь|используй)\s+(?:с\s+)?(?:маленьк[а-я]+|строчн[а-я]+).*(?:букв[а-я]*|символ[а-я]*)"), "писать с маленькой буквы"),
    (re.compile(r"(?i)(?:без|не\s+надо|не\s+используй|убери)\s+(?:больш[а-я]+|заглавн[а-я]+).*(?:букв[а-я]*|символ[а-я]*)"), "писать с маленькой буквы"),
    (re.compile(r"(?i)без\s+заглавн[а-я]+\s+букв[а-я]*"), "писать с маленькой буквы"),
    (re.compile(r"(?i)(?:пиши|отвечай|будь)\s+(?:короче|кратко|коротко|лаконично)"), "писать коротко"),
    (re.compile(r"(?i)не\s+пиши\s+много|меньше\s+текста|без\s+лишнего"), "писать коротко"),
    (re.compile(r"(?i)(?:без|убери|не\s+используй)\s+(?:сленг|жаргон|пацанские\s+слова)"), "без сленга"),
    (re.compile(r"(?i)пиши\s+(?:грамотно|по\s+человечески|нормально|без\s+ошибок)"), "писать грамотно"),
    (re.compile(r"(?i)(?:пиши|обращайся|говори)\s+(?:на\s+вы|вы|уважительно|официально)"), "обращаться на вы"),
    (re.compile(r"(?i)(?:добавь|ставь|используй|пиши)\s+(?:больше|чаще|всегда)\s+(?:эмодзи|смайлик)"), "использовать эмодзи"),
    (re.compile(r"(?i)(?:пиши|обращайся|говори|давай)\s+на\s+(?:ты|вы)"), "обращаться на ты"),
    (re.compile(r"(?i)(?:пиши|давай|будем)\s+на\s+(?:ты|вы)"), "обращаться на ты"),
]

def _detect_system_requirement(text: str) -> str | None:
    for pattern, pref in _SYSTEM_REQUIREMENT_PATTERNS:
        if pattern.search(text):
            return pref
    return None


                                                                               
_logger = None

def _get_logger():
    global _logger
    if _logger is None:
        import logging
        _logger = logging.getLogger(__name__)
    return _logger


                                                                              
async def _build_system_prompt(session: AsyncSession, user_id: int) -> str:
    try:
        behavior = await get_or_create_behavior(session, user_id)

        user = await session.get(User, user_id)
        user_blurb = ""
        if user:
            parts = []
            if user.first_name:
                parts.append(f"имя = \"{user.first_name}\"")
            if user.last_name:
                parts.append(f"фамилия = \"{user.last_name}\"")
            if user.username:
                parts.append(f"тг-ник = @{user.username}")
            if parts:
                user_blurb = f"[about the user: {', '.join(parts)}]\n\n"

        gender_blurb = ""
        if behavior and behavior.detected_gender:
            g = behavior.detected_gender
            if g == "male":
                gender_blurb = "[user gender: male]\nUse natural English or Banglish masculine references when grammatically relevant.\n\n"
            elif g == "female":
                gender_blurb = "[user gender: female]\nUse natural English or Banglish feminine references when grammatically relevant.\n\n"
            else:
                gender_blurb = "[user gender: unclear]\nUse neutral wording and ask naturally if gender matters.\n\n"

                                                                         
        nsfw_blurb = ""
        if behavior is not None:
            sympathy = behavior.sympathy if behavior.sympathy is not None else 65.0
            nsfw_approved = behavior.nsfw_allowed or sympathy >= 55
            nsfw_blurb = "[NSFW: разрешено]\n" if nsfw_approved else "[NSFW: запрещено]\n"
            nsfw_blurb += "\n"

                               
        sympathy = behavior.sympathy if behavior is not None else 65.0
        if sympathy is None:
            sympathy = 65.0
        sympathy_blurb = get_sympathy_descriptor(sympathy)
        copy_instruction = get_copy_instruction(sympathy)

        combined_prefix = user_blurb + gender_blurb + nsfw_blurb

        style_prompt = ""
        writing_style = await get_writing_style(session, user_id)
        if writing_style:
            style_prompt = style_to_prompt(writing_style)

        adapt_prompt = ""
        adaptations = await get_style_adaptations(session, user_id)
        if adaptations:
            adapt_prompt = adaptations_to_prompt(adaptations)

        style_block = sympathy_blurb + "\n\n" + copy_instruction + "\n\n"
        if style_prompt:
            style_block += style_prompt + "\n\n"
        if adapt_prompt:
            style_block += adapt_prompt + "\n\n"

        base_prompt = SYSTEM_PROMPT
        if style_block:
            base_prompt = style_block + base_prompt + "\n\n" + STYLE_ADAPTATION_INSTRUCTIONS

        if behavior and behavior.preferences:
            return f"{combined_prefix}[user preferences: {behavior.preferences}]\n\n{base_prompt}"
        if combined_prefix or style_block:
            return combined_prefix + base_prompt
        return base_prompt
    except Exception as e:
        _get_logger().exception(f"Error building system prompt: {e}")
    return SYSTEM_PROMPT


                                                                              
async def process_user_message(
    sender: MessageSender,
    session: AsyncSession,
    llm_client: LLMClient,
    user_id: int,
    chat_id: int,
    text: str,
) -> None:
    log = _get_logger()

                        
    behavior = await get_or_create_behavior(session, user_id)
    if behavior.sympathy_ban_until:
        now = datetime.now(timezone.utc)
        if now < behavior.sympathy_ban_until:
            log.info(f"User {user_id} is sympathy-banned until {behavior.sympathy_ban_until}")
            return
        else:
            behavior.sympathy_ban_until = None
            await session.commit()

    current_sympathy = behavior.sympathy if behavior.sympathy is not None else 65.0

                                                 
    if not should_respond(current_sympathy):
        await save_message(session, user_id, "assistant",
            f"[Pippo chose not to reply: sympathy {current_sympathy:.0f}%]", tokens=0)
        if current_sympathy < 15:
            ban_min = get_sympathy_ban_duration(current_sympathy)
            if ban_min > 0:
                behavior.sympathy_ban_until = datetime.now(timezone.utc) + timedelta(minutes=ban_min)
                await session.commit()
                log.info(f"User {user_id} banned for {ban_min} min")
        return

                    
    await sender.send_chat_action(chat_id, "typing")
    delay_min, delay_max = get_response_delay(current_sympathy)
    await asyncio.sleep(random.uniform(delay_min, delay_max))

    await update_last_activity(session, user_id)

                    
    try:
        existing_style = await get_writing_style(session, user_id)
        signal = analyze_single_message(text)
        if signal:
            burst_count = text.count("|||") + 1
            if burst_count > 1:
                signal["burst_msg_count"] = burst_count
            new_style = merge_style_signal(existing_style, signal)
            await save_writing_style(session, user_id, new_style)
    except Exception:
        pass

                                     
    try:
        tone = analyze_tone(text)
        delta = tone["sympathy_delta"]
        if delta != 0:
            new_sympathy = clamp_sympathy(current_sympathy + delta)
            behavior.sympathy = new_sympathy
            await session.commit()
            log.info(f"Sympathy {user_id}: {current_sympathy:.0f} -> {new_sympathy:.0f} (delta {delta:+.0f})")
    except Exception:
        pass

                              
    try:
        feedback = detect_style_feedback(text)
        if feedback:
            adaptations = await get_style_adaptations(session, user_id) or {}
            rejected = adaptations.get("rejected", [])
            if feedback not in rejected:
                rejected.append(feedback)
            adaptations["rejected"] = rejected
            await save_style_adaptations(session, user_id, adaptations)
    except Exception:
        pass

                                  
    try:
        requirement = _detect_system_requirement(text)
        if requirement:
            adaptations = await get_style_adaptations(session, user_id) or {}
            existing = adaptations.get("explicit_preferences", "")
            if requirement not in existing:
                adaptations["explicit_preferences"] = f"{existing}; {requirement}" if existing else requirement
                await save_style_adaptations(session, user_id, adaptations)
                log.info(f"System requirement for {user_id}: {requirement}")
    except Exception:
        pass

                                                                 
    try:
        stripped_text = text.strip().lower()
        short_responses = {"ок", "ага", "норм", "да", "нет", "окей", "ok", "пон", "понял", "поняла", "угу", "ну", "хорошо", "ладно", "ясно", "не", "агась"}
        if stripped_text in short_responses:
                                                                            
            last_msg = await get_last_assistant_message(session, user_id)
            if last_msg and "?" in last_msg:
                log.info(f"User {user_id}: short answer '{stripped_text}' to a question → skipping LLM call")
                await save_message(session, user_id, "assistant",
                    f"[Pippo chose not to reply: user gave a short answer to a question]", tokens=0)
                return
    except Exception:
        pass

                       
    user_tokens = count_tokens(text)
    await save_message(session, user_id, "user", text, tokens=user_tokens)

                                   
    system_prompt = await _build_system_prompt(session, user_id)
    history = await get_history(session, user_id, settings.max_context_tokens)

                                                                          
    if await maybe_compact_history(session, llm_client, user_id, history):
        history = await get_history(session, user_id, settings.max_context_tokens)

    context = build_context(history, settings.max_context_tokens)

    messages: list[dict[str, Any]] = [{"role": "system", "content": system_prompt}, *context]
    messages.append({"role": "user", "content": text})

    import logging as _dbg_logging
    _dbg_log = _dbg_logging.getLogger(__name__)

    final_text = await _process_with_tools(sender, session, llm_client, messages, user_id, chat_id)
    if not final_text:
        log.warning(f"LLM returned None for user {user_id} — fallback response")
                                 
        final_text = "i am here.."
    log.info(f"RAW LLM response for user {user_id}: '{final_text[:100]}' len={len(final_text)}")

                         
    if final_text.startswith("[НЕ_ОТВЕЧАТЬ]"):
        reasoning = final_text[len("[НЕ_ОТВЕЧАТЬ]"):].strip()
        log.info(f"User {user_id}: [НЕ_ОТВЕЧАТЬ] reason: {reasoning}")
        await save_message(session, user_id, "assistant",
            f"[вика решила не отвечать: {reasoning}]", tokens=0)
        return

                                       
    final_text = strip_markdown(final_text)

                                                                                
    stripped = _clean_text(final_text).strip().lower()
    SILENCE_PATTERNS = frozenset({
        "...", "....", ".....", "......", ".......",
        "\U0001f636\U0001f910", "\U0001f910\U0001f636",
        "i am quiet",
        "*\u043c\u043e\u043b\u0447\u0430\u043d\u0438\u0435*",
    })
    is_fake = stripped in SILENCE_PATTERNS
    if not is_fake:
                                                 
        cleaned = stripped.replace(".", "").replace("\U0001f636", "").replace("\U0001f910", "").replace("*", "").replace("_", "").replace("|", "")
        if cleaned.strip() == "" and len(stripped) > 0:
            is_fake = True

    if is_fake:
        log.info(f"User {user_id}: fake silence detected — '{final_text[:50]}'")
        await save_message(session, user_id, "assistant",
            "[Pippo chose not to reply: fake silence]", tokens=0)
        return

                                                        
                                                                      
    copy_level_str = get_copy_level(current_sympathy)
    typo_rate = get_typo_rate_from_copy_level(copy_level_str)
    if typo_rate > 0:
        final_text = add_intentional_typos(final_text, typo_rate)

                                                                    
    try:
        adaptations_check = await get_style_adaptations(session, user_id) or {}
        if "emoji_marked" in adaptations_check.get("rejected", []):
            stripped = strip_emojis(final_text)
            if stripped:
                _dbg_log.info(f"[EMOJI_REDUCTION] User {user_id}: removed emoji from response")
                final_text = stripped
            else:
                                                                                
                final_text = "okay.."
    except Exception:
        pass

                                                                                         
    final_text = apply_response_safety(final_text, user_id=user_id)

                    
    total_tokens = 0
    parts = split_messages(final_text)
    if not parts:
        parts = [final_text]
    
                                                                    
    if parts and all(is_emoji_only(p.strip()) for p in parts):
        _dbg_log.warning(f"[EMOJI_DEBUG] Double safety TRIGGERED: parts={parts}")
        parts = ["hey.."] + [p for p in parts if p.strip()]
    
    _dbg_log.warning(f"[EMOJI_DEBUG] FINAL parts to send: {parts}")

    for i, part in enumerate(parts):
        is_emoji_part = is_emoji_only(part.strip())
        
        if is_emoji_part and i > 0:
                                                                                    
            await sender.send_message(chat_id, part)
        else:
            await sender.send_chat_action(chat_id, "typing")
            if i == 0:
                dmin, dmax = get_response_delay(current_sympathy)
                await asyncio.sleep(random.uniform(dmin * 0.5, dmax * 0.5))
            else:
                await asyncio.sleep(random.uniform(settings.message_delay_min, settings.message_delay_max))
            await sender.send_message(chat_id, part)
        total_tokens += count_tokens(part)

                                             
    await sender.stop_typing(chat_id)

    await save_message(session, user_id, "assistant", final_text, tokens=total_tokens)


                                                                              
async def _process_with_tools(
    sender: MessageSender,
    session: AsyncSession,
    llm_client: LLMClient,
    messages: list[dict[str, Any]],
    user_id: int,
    chat_id: int,
) -> str | None:
    for _iteration in range(settings.max_tool_iterations):
        response = await llm_client.chat_completion(messages, tools=FUNCTIONS_SCHEMA)
        choice = response.first_choice_message

        if not choice.tool_calls:
            return choice.content

        messages.append({
            "role": "assistant",
            "content": choice.content or "",
            "tool_calls": choice.tool_calls,
        })

        need_context_rebuild = False

        for tool_call in choice.tool_calls:
            tool_name = tool_call["function"]["name"]
            arguments = tool_call["function"]["arguments"]
            tool_call_id = tool_call["id"]

            if tool_name == "send_message_later":
                await sender.send_chat_action(chat_id, "typing")
                await asyncio.sleep(0.5)

            result = await execute_tool(tool_name, arguments, user_id, session)

            messages.append({
                "role": "tool",
                "tool_call_id": tool_call_id,
                "name": tool_name,
                "content": result,
            })

            if tool_name == "summarize_context":
                try:
                    parsed = json.loads(result)
                    if parsed.get("summarized"):
                        need_context_rebuild = True
                except json.JSONDecodeError:
                    pass

        if need_context_rebuild:
            history = await get_history(session, user_id, settings.max_context_tokens)
            system_prompt = await _build_system_prompt(session, user_id)
            messages = [
                {"role": "system", "content": system_prompt},
                *build_context(history, settings.max_context_tokens),
            ]

    return None


                                                                              
def _clean_text(text: str) -> str:
    cleaned = text.replace("*", "").replace("_", "").replace("`", "")
    cleaned = re.sub(r"\s+", " ", cleaned).strip()
    return cleaned


def _split_response(text: str) -> list[str]:
    if "|||" in text:
        parts = [p.strip() for p in text.split("|||") if p.strip()]
        if len(parts) > 1:
            return [_clean_text(p) for p in parts]
        if parts:
            return [_clean_text(parts[0])]
        return [_clean_text(text)]
    if "||" in text:
        parts = [p.strip() for p in text.split("||") if p.strip()]
        if len(parts) > 1:
            return [_clean_text(p) for p in parts]
        if parts:
            return [_clean_text(parts[0])]
        return [_clean_text(text)]
    return [_clean_text(text)]
