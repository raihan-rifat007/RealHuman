"""
Post-processes LLM responses before sending to the user:
- Strips all markdown formatting (bold, italic, code, etc.) — non-overridable
- Handles the ||| split character for multi-message splitting
- Adds intentional typos when user writes with errors (стиль копирования)
"""

import logging
import random
import re

logger = logging.getLogger(__name__)

                                               
_MARKDOWN_PATTERNS = [
                                                                            
    (re.compile(r"\*{1,3}(.+?)\*{1,3}"), r"\1"),
    (re.compile(r"_{1,3}(.+?)_{1,3}"), r"\1"),
                         
    (re.compile(r"`([^`]+)`"), r"\1"),
                                              
    (re.compile(r"```[\s\S]*?```"), ""),
                                         
    (re.compile(r"\[([^\]]+)\]\([^)]+\)"), r"\1"),
                                    
    (re.compile(r"^#{1,6}\s+(.+)$", re.MULTILINE), r"\1"),
                             
    (re.compile(r"~~(.+?)~~"), r"\1"),
                         
    (re.compile(r"^>\s+(.+)$", re.MULTILINE), r"\1"),
                                     
    (re.compile(r"^-{3,}$|^\*{3,}$|^_{3,}$", re.MULTILINE), ""),
                                            
    (re.compile(r"^[\s]*[-*+]\s+(.+)$", re.MULTILINE), r"\1"),
                                   
    (re.compile(r"^[\s]*\d+\.\s+(.+)$", re.MULTILINE), r"\1"),
]

                                                             
_EMOJI_ONLY = re.compile(r"^[\U0001F600-\U0001F64F\U0001F300-\U0001F5FF\U0001F680-\U0001F6FF\U0001F1E0-\U0001F1FF\U00002702-\U000027B0\U000024C2-\U0001F251\U0001F900-\U0001F9FF\U0001FA00-\U0001FA6F\U0001FA70-\U0001FAFF\U00002600-\U000026FF\U0000FE00-\U0000FE0F\U0000200D\U0000FE0F\s]+$")

                                      
_LEADING_TRAILING = re.compile(r"^[ \t]+|[ \t]+$", re.MULTILINE)


def strip_markdown(text: str) -> str:
    """
    Strip ALL markdown formatting from text. This is a hard safety measure.
    The LLM should not use markdown, but if it does, this removes it.
    """
    if not text:
        return text

    result = text

                                             
    for pattern, replacement in _MARKDOWN_PATTERNS:
        result = pattern.sub(replacement, result)

                                                           
    result = _LEADING_TRAILING.sub("", result)

                                            
    result = re.sub(r"\n{3,}", "\n\n", result)

                    
    result = result.strip()

    return result


                                                  
                                                               
                                               
_MAX_SINGLE_MSG_LENGTH = 350


def split_messages(text: str) -> list[str]:
    """
    Split text into multiple messages by ||| separator, clean each part.
    Returns a list of message strings ready to send.
    """
    if not text:
        return []

                                            
    text = strip_markdown(text)

    result_parts = []

                                      
    if "|||" in text:
        parts = [p.strip() for p in text.split("|||") if p.strip()]
        if parts:
            for p in parts:
                result_parts.extend(_split_emoji_from_text(p))
            result_parts = [_clean_part(p) for p in result_parts if p.strip()]
            if result_parts:
                return result_parts

                        
    if "||" in text:
        parts = [p.strip() for p in text.split("||") if p.strip()]
        if len(parts) > 1:
            for p in parts:
                result_parts.extend(_split_emoji_from_text(p))
            result_parts = [_clean_part(p) for p in result_parts if p.strip()]
            if len(result_parts) > 1:
                return result_parts

                                                                                
                                                                                   
    paragraphs = [p.strip() for p in re.split(r"\n{2,}", text) if p.strip()]
    if len(paragraphs) >= 2 and sum(1 for p in paragraphs if len(p) > 30) >= 2:
        for p in paragraphs:
            result_parts.extend(_split_emoji_from_text(p))
        result_parts = [_clean_part(p) for p in result_parts if p.strip()]
        if result_parts:
            return result_parts

                                                                            
    normalized = text
    normalized = re.sub(r"\.{3,}\s+", ". ", normalized)
    normalized = re.sub(r"\.{2,}\s+", ". ", normalized)
    normalized = re.sub(r"\.{2,}$", ".", normalized)

    sentences = re.split(r"(?<=[.!?])\s+", normalized)
    if len(sentences) >= 2:
        meaningful = [s for s in sentences if len(s.strip()) > 4]
        if len(meaningful) >= 2 and (len(text) > 150 or len(meaningful) >= 3):
            mid = len(meaningful) // 2
            part1 = " ".join(meaningful[:mid])
            part2 = " ".join(meaningful[mid:])
            parts_to_check = [p for p in [part1, part2] if p.strip()]
            for p in parts_to_check:
                result_parts.extend(_split_emoji_from_text(p))
            result_parts = [_clean_part(p) for p in result_parts if p.strip()]
            if len(result_parts) >= 2:
                return result_parts

                                                                                     
    if len(text) > 250:
        mid_point = len(text) // 2
        search_radius = min(40, mid_point, len(text) - mid_point - 1)

        best_split = None
        for offset in range(search_radius + 1):
            idx_left = mid_point - offset
            if idx_left >= 0 and text[idx_left] in ",;" and idx_left + 1 < len(text) and text[idx_left + 1] == " ":
                best_split = idx_left
                break
            idx_right = mid_point + offset
            if idx_right < len(text) and idx_right - 1 >= 0 and text[idx_right - 1] in ",;" and text[idx_right] == " ":
                best_split = idx_right - 1
                break

        if best_split is not None:
            part1 = text[:best_split + 1].strip()
            part2 = text[best_split + 1:].strip()
            parts_to_check = [p for p in [part1, part2] if p.strip() and len(p) > 30]
            for p in parts_to_check:
                result_parts.extend(_split_emoji_from_text(p))
            result_parts = [_clean_part(p) for p in result_parts if p.strip()]
            if len(result_parts) >= 2:
                return result_parts

        word_split = None
        for offset in range(min(30, mid_point, len(text) - mid_point - 1) + 1):
            idx_left = mid_point - offset
            if idx_left > 0 and text[idx_left] == " ":
                word_split = idx_left
                break
            idx_right = mid_point + offset
            if idx_right < len(text) and text[idx_right] == " ":
                word_split = idx_right
                break

        if word_split is not None:
            part1 = text[:word_split].strip()
            part2 = text[word_split:].strip()
            parts_to_check = [p for p in [part1, part2] if p.strip() and len(p) > 40]
            for p in parts_to_check:
                result_parts.extend(_split_emoji_from_text(p))
            result_parts = [_clean_part(p) for p in result_parts if p.strip()]
            if len(result_parts) >= 2:
                return result_parts

                                                    
    result = _split_emoji_from_text(text)

                                                                          
                                                                          
    if result and all(is_emoji_only(p) for p in result):
        result = ["hey.."] + result

    return result


                                                    
_EMOJI_PATTERN = re.compile(
    r"["
    r"\U0001F600-\U0001F64F"                   
    r"\U0001F300-\U0001F5FF"                      
    r"\U0001F680-\U0001F6FF"                   
    r"\U0001F1E0-\U0001F1FF"               
    r"\U0001F900-\U0001F9FF"                      
    r"\U0001FA00-\U0001FA6F"                      
    r"\U0001FA70-\U0001FAFF"                 
    r"\U00002702-\U000027B0"                  
    r"\U00002600-\U000026FF"              
    r"\U0000FE00-\U0000FE0F"                       
    r"\U0000200D"                                
    r"]"
)



def _split_emoji_from_text(part: str) -> list[str]:
    """Разделяет текст на части, вынося каждое эмодзи в отдельное сообщение.
    Ищет ЛЮБОЕ вхождение эмодзи (не только в конце/начале).
    """
    part = part.strip()
    if not part:
        return []

                                                                               
                                                                          
    if _EMOJI_ONLY.match(part):
        return [part]

                                        
    result = []
    last_end = 0
    has_emoji = False

    for match in _EMOJI_PATTERN.finditer(part):
        has_emoji = True
        start = match.start()
        end = match.end()

                                     
        if start > last_end:
            text_before = part[last_end:start].strip()
            if text_before:
                result.append(text_before)

                     
        result.append(match.group())
        last_end = end

                                            
    if last_end < len(part):
        text_after = part[last_end:].strip()
        if text_after:
            result.append(text_after)

    if not has_emoji:
        return [part]

    return result


def _clean_part(part: str) -> str:
    """Clean a single message part."""
                                       
    part = part.strip()

                                                           
    part = re.sub(r"^\|+\s*", "", part)
    part = re.sub(r"\s*\|+$", "", part)

                              
    part = re.sub(r" {2,}", " ", part)

    return part.strip()


def is_emoji_only(text: str) -> bool:
    """Check if text is only emoji characters (and whitespace)."""
    return bool(_EMOJI_ONLY.match(text)) if text.strip() else False


def strip_emojis(text: str) -> str:
    """Удаляет все эмодзи из текста, оставляя только текст и знаки препинания."""
    if not text:
        return text
    return _EMOJI_PATTERN.sub("", text).strip()


                                                                              
                                                              
_MEETING_PATTERNS = re.compile(
    r"(?i)"
    r"(?:"
    r"встрет\w+|пойд[её]м\s+(?:гулять|в\s+кино|в\s+кафе|в\s+парк|куда|на\s+свидан\w+)|"
    r"сход\w+\s+(?:в\s+)?(?:кино|кафе|парк|гулять|куда-нибудь)|"
    r"погулять\s+(?:хочешь|давай|может)|давай\s+(?:встретимся|увидимся|повидаемся)|"
    r"может\s+(?:встретимся|увидимся|сходим|погуляем)|"
    r"хочу\s+тебя\s+(?:увидеть|встретить|обнять\s+вживую)|"
    r"приглашаю|зову\s+(?:тебя|на\s+свидан\w+)"
    r")"
)

def contains_meeting_suggestion(text: str) -> bool:
    """Проверяет, содержит ли текст предложение встретиться в реальной жизни.
    Pippo виртуальная подруга и не может встречаться.
    """
    if not text:
        return False
    return bool(_MEETING_PATTERNS.search(text))


def apply_response_safety(text: str, user_id: int = 0) -> str:
    """
    Применяет все safety фильтры к тексту ответа:
    - Блокировка предложений встретиться
    - Защита от чистых эмодзи
    - Автоматическое сокращение эмодзи (не более 1 эмодзи на 3-4 ответа)
    
    Возвращает очищенный текст.
    """
    result = text
    
                                        
    if contains_meeting_suggestion(result):
        logger.warning("Safety: blocked meeting suggestion in: '%s'", result[:60])
        result = "missed you.. just wanted to say hi 💕"
    
                               
    if is_emoji_only(result.strip()):
        logger.warning("Safety: blocked emoji-only response: '%s'", result[:60])
        result = "hey.."
    
                                      
    result = auto_reduce_emojis(result, user_id=user_id)
    
    return result


                                     
                                                                 
_EMOJI_COUNTER: dict[int, int] = {}
                                                               


def auto_reduce_emojis(text: str, user_id: int = 0) -> str:
    """
    Сокращает эмодзи в ответе per-user:
    - Не более 1 ответа с эмодзи на каждые 3 ответа.
    - Если в тексте > 1 эмодзи — оставляем только 1.
    - Если пользователь уже получал эмодзи в последнем ответе — текущий ответ без эмодзи.
    """
    global _EMOJI_COUNTER
    if not text:
        return text

    found_emojis = list(_EMOJI_PATTERN.finditer(text))
    if not found_emojis:
                                                                      
        _EMOJI_COUNTER[user_id] = 0
        return text

    consecutive = _EMOJI_COUNTER.get(user_id, 0)

                                                                           
    if consecutive >= 1:
        logger.info("Emoji reduction [user %s]: removed %d emoji(s) (rate limit)", user_id, len(found_emojis))
        text_no_emoji = strip_emojis(text)
        if text_no_emoji.strip():
            return text_no_emoji
                                                                                         
        return text_no_emoji if text_no_emoji else "okay.."

                                                              
    _EMOJI_COUNTER[user_id] = consecutive + 1

                                                        
    if len(found_emojis) > 1:
                                                                  
        matches = list(_EMOJI_PATTERN.finditer(text))
        last_emoji_start = matches[-1].start()
        last_emoji_end = matches[-1].end()
                                                           
        text_before = text[:last_emoji_start]
        text_before_no_emoji = _EMOJI_PATTERN.sub("", text_before).strip()
        last_emoji = text[last_emoji_start:last_emoji_end]
        result = f"{text_before_no_emoji} {last_emoji}".strip()
        logger.info("Emoji reduction [user %s]: reduced %d to 1", user_id, len(found_emojis))
        return result

    return text


                                                                              

_INTENTIONAL_TYPOS: list[tuple[str, str, float]] = [
                 
    ("меня", "миня", 0.3),
    ("тебя", "тибя", 0.3),
    ("себя", "сибя", 0.3),
    ("ещё", "ещо", 0.3),
    ("хорошо", "харашо", 0.2),
    ("потому", "патаму", 0.2),
    ("понимаю", "панимаю", 0.2),
                           
    ("только", "толко", 0.25),
    ("больше", "болше", 0.25),
    ("меньше", "менше", 0.25),
    ("хочешь", "хочеш", 0.2),
    ("думаешь", "думаеш", 0.2),
    ("будешь", "будеш", 0.2),
    ("знаешь", "знаеш", 0.2),
                            
    ("здесь", "здезь", 0.25),
    ("всегда", "всегода", 0.15),
    ("сегодня", "севодня", 0.2),
    ("спасибо", "спасиб", 0.2),
    ("пожалуйста", "пожалуста", 0.25),
    ("вообще", "вабще", 0.2),
           
    ("сейчас", "ща", 0.15),
]


def add_intentional_typos(text: str, typo_rate: float = 0.0) -> str:
    """
    Добавляет грамматические ошибки в текст с вероятностью typo_rate (0.0-1.0).
    Используется когда Pippo копирует стиль пользователя, который пишет с ошибками.
    """
    if not text or typo_rate <= 0:
        return text

    rate = min(1.0, max(0.0, typo_rate))
    words = re.split(r"(\s+)", text)
    result_words: list[str] = []

    for word in words:
        if not word.strip() or len(word.strip()) < 3:
            result_words.append(word)
            continue

        clean_word = word.strip()
        is_lower = clean_word[0].islower()
        clean_lower = clean_word.lower()

        applied = False
        for correct, error, prob in _INTENTIONAL_TYPOS:
            if clean_lower == correct and random.random() < prob * rate:
                replacement = error if is_lower else error.capitalize()
                result_words.append(replacement)
                applied = True
                break

        if not applied:
            result_words.append(word)

    result = "".join(result_words)

    """...comma drop..."""
    if rate > 0.3 and len(result) > 30 and random.random() < rate * 0.3:
        comma_positions = [m.start() for m in re.finditer(r",", result[20:])]
        if comma_positions:
            pos = random.choice(comma_positions) + 20
            result = result[:pos] + result[pos+1:]

    return result


def get_typo_rate_from_copy_level(copy_level: str) -> float:
    """
    Конвертирует уровень копирования симпатии в частоту ошибок (0.0-1.0).
    """
    rates = {
        "full": 0.7,
        "active": 0.3,
        "moderate": 0.1,
        "minimal": 0.0,
        "none": 0.0,
    }
    return rates.get(copy_level, 0.0)
