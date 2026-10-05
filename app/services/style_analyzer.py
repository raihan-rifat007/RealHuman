"""
Analyzes user messages to extract writing style patterns:
- Emoji usage (count per message, position: start/middle/end)
- Grammar mistakes / typos
- Message splitting (how many messages per "burst")
- Punctuation style (commas, periods, uppercase/lowercase)
"""

import json
import logging
import re
from typing import Any

logger = logging.getLogger(__name__)

                                                                               
                                                                                
_EMOJI_PATTERN = re.compile(
    "["
    "\U0001F600-\U0001F64F"             
    "\U0001F300-\U0001F5FF"                                
    "\U0001F680-\U0001F6FF"                     
    "\U0001F1E0-\U0001F1FF"         
    "\U00002702-\U000027B0"            
    "\U000024C2-\U0001F251"            
    "\U0001F900-\U0001F9FF"                
    "\U0001FA00-\U0001FA6F"                 
    "\U0001FA70-\U0001FAFF"                      
    "\U00002600-\U000026FF"                
    "\U0000FE00-\U0000FE0F"                       
    "\U0000200D"                                
    "]"
)

                                                                              
                                    
_COMMON_TYPOS = re.compile(
    r"(?i)"
    r"(?:"
    r"здарова|дарова|даровчик|превед|превееет|"
    r"че|чо|шо|ща|седня|ниче|ничо|тока|типа|типо|"
    r"кст|кста|кстат|лол|кек|хз|"
    r"сорян|сорри|спс|пасиб|"
    r"блин|бля|нах|нихрена|"
    r"ахахах|ахаха|лололо"
    r")"
)

                                                                              
_STYLE_FEEDBACK_PATTERNS = [
    (re.compile(r"(?i)не\s+пиши\s+так|не\s+надо\s+так|хватит\s+так|прекрати"), "general"),
    (re.compile(r"(?i)(раздражает|бесит|не\s+нравится|не\s+устраивает)\s.*(?:как\s+)?(пишешь|говоришь|стиль|слог)"), "general"),
    (re.compile(r"(?i)пиши\s+(по\s+)?другому|иначе\s+пиши|не\s+так\s+пиши|другой\s+стиль"), "general"),
    (re.compile(r"(?i)не\s+(пиши|надо|нужно)\s+(с\s+)?ошибк\w+"), "mistakes_marked"),
    (re.compile(r"(?i)(убери|убрать)\s+(эти\s+)?смайлик\w+|не\s+(ставь|пиши)\s+смайлик\w+|смайлик\w+\s+(мешают|бесят)"), "emoji_marked"),
    (re.compile(r"(?i)исправь\s+(ошибк\w+|текст|сообщени\w)|пиши\s+правильн|без\s+ошибок|грамотн\w+"), "mistakes_marked"),
    (re.compile(r"(?i)эмодзи|эмоджи|смайлики?\s+(убери|не\s+надо|не\s+нужно|хватит|убрать|меньше|много)"), "emoji_marked"),
    (re.compile(r"(?i)поменьше\s+эмодзи|меньше\s+эмодзи|используй\s+меньше\s+эмодзи|не\s+используй\s+эмодзи|не\s+много\s+эмодзи|слишком\s+много\s+эмодзи|поменьше\s+смайлик\w+"), "emoji_marked"),
]


def extract_emoji_stats(text: str) -> dict[str, Any]:
    """Extract emoji count and position from a single message."""
    matches = list(_EMOJI_PATTERN.finditer(text))
    if not matches:
        return {"count": 0, "position": "none"}

    count = len(matches)
    first_pos = matches[0].start()
    last_pos = matches[-1].end()
    text_len = len(text)

                             
    if text_len == 0:
        pos = "none"
    elif last_pos >= text_len - 3:                      
        pos = "end"
    elif first_pos <= 3:                        
        pos = "start"
    else:
        pos = "middle"

    return {"count": count, "position": pos}


def detect_typos(text: str) -> int:
    """Count likely typos / slang in text."""
    count = 0
    count += len(_COMMON_TYPOS.findall(text))

                                                       
    repeated = re.findall(r"(\w)\1{2,}", text)
    count += len(repeated)

                                           
    caps_words = re.findall(r"\b[А-ЯA-Z]{3,}\b", text)
    count += len(caps_words) * 2                                    

    return count


def count_commas(text: str) -> int:
    """Count commas in text."""
    return text.count(",")


def get_message_split_info(text: str) -> dict[str, Any]:
    """Analyze if a message contains multiple sentences, enumerations, etc."""
    sentences = re.split(r"[.!?]+", text)
    sentences = [s.strip() for s in sentences if s.strip()]

    has_enumeration = "," in text or "и " in text or "а " in text
                                                            
    has_conjunctions = bool(re.search(r"(?i)\b(но|а|и|или|потому|поэтому|ведь|когда|если)\b", text))
                              
    avg_sentence_len = len(text) / max(len(sentences), 1)

    return {
        "sentence_count": len(sentences),
        "has_enumeration": has_enumeration,
        "has_conjunctions": has_conjunctions,
        "avg_sentence_len": round(avg_sentence_len, 1),
        "total_chars": len(text),
    }


def analyze_single_message(text: str) -> dict[str, Any]:
    """
    Analyze a single user message and return writing style signals.
    """
    if not text or not text.strip():
        return {}

    emoji = extract_emoji_stats(text)
    typo_count = detect_typos(text)
    comma_count = count_commas(text)
    split_info = get_message_split_info(text)

                                                 
    starts_lower = bool(re.match(r"^[a-zа-я]", text))

                                   
    msg_len = len(text)
    if msg_len < 20:
        length_cat = "very_short"
    elif msg_len < 60:
        length_cat = "short"
    elif msg_len < 150:
        length_cat = "medium"
    else:
        length_cat = "long"

    return {
        "emoji": emoji,
        "typos": typo_count,
        "commas": comma_count,
        "sentences": split_info["sentence_count"],
        "has_enum": split_info["has_enumeration"],
        "has_conj": split_info["has_conjunctions"],
        "avg_sentence_len": split_info["avg_sentence_len"],
        "chars": msg_len,
        "length_cat": length_cat,
        "starts_lower": starts_lower,
    }


def merge_style_signal(
    existing: dict[str, Any] | None,
    new_signal: dict[str, Any],
    max_history: int = 50,
) -> dict[str, Any]:
    """
    Merge a single message analysis into the user's running style profile.
    Uses exponential moving averages for numeric fields.
    """
    if not existing:
        existing = {
            "emoji_count_avg": 0.0,
            "emoji_position_dist": {"start": 0, "middle": 0, "end": 0, "none": 0},
            "msg_count": 0,
            "typo_rate": 0.0,
            "comma_avg": 0.0,
            "avg_sentence_len": 0.0,
            "avg_chars": 0.0,
            "starts_lower_rate": 0.0,
            "length_dist": {"very_short": 0, "short": 0, "medium": 0, "long": 0},
            "multi_sentence_rate": 0.0,
            "enum_rate": 0.0,
            "burst_msg_count_avg": 0.0,
            "burst_count": 0,
        }

    if not new_signal:
        return existing

    n = existing["msg_count"]
    alpha = 1.0 / min(n + 1, max_history) if n < max_history else 1.0 / max_history
    beta = 1.0 - alpha

    emoji = new_signal.get("emoji", {})
    emoji_count = emoji.get("count", 0)
    emoji_pos = emoji.get("position", "none")

                   
    existing["msg_count"] += 1
    existing["emoji_count_avg"] = existing["emoji_count_avg"] * beta + emoji_count * alpha
    existing["emoji_position_dist"][emoji_pos] = existing["emoji_position_dist"].get(emoji_pos, 0) + 1
    existing["typo_rate"] = existing["typo_rate"] * beta + new_signal.get("typos", 0) * alpha
    existing["comma_avg"] = existing["comma_avg"] * beta + new_signal.get("commas", 0) * alpha
    existing["avg_sentence_len"] = existing["avg_sentence_len"] * beta + new_signal.get("avg_sentence_len", 0) * alpha
    existing["avg_chars"] = existing["avg_chars"] * beta + new_signal.get("chars", 0) * alpha
    existing["starts_lower_rate"] = existing["starts_lower_rate"] * beta + (1.0 if new_signal.get("starts_lower", False) else 0.0) * alpha
    existing["length_dist"][new_signal.get("length_cat", "medium")] = existing["length_dist"].get(new_signal.get("length_cat", "medium"), 0) + 1
    existing["multi_sentence_rate"] = existing["multi_sentence_rate"] * beta + (1.0 if new_signal.get("sentences", 1) > 1 else 0.0) * alpha
    existing["enum_rate"] = existing["enum_rate"] * beta + (1.0 if new_signal.get("has_enum", False) else 0.0) * alpha

                                                            
    burst_count = new_signal.get("burst_msg_count", 0)
    if burst_count > 0:
        n_total = existing["burst_count"]
        b_alpha = 1.0 / min(n_total + 1, 50) if n_total < 50 else 1.0 / 50
        b_beta = 1.0 - b_alpha
        existing["burst_msg_count_avg"] = existing["burst_msg_count_avg"] * b_beta + burst_count * b_alpha
        existing["burst_count"] += 1

    return existing


def style_to_prompt(style: dict[str, Any] | None) -> str:
    """
    Convert the writing style profile to a prompt fragment for the LLM.
    Returns empty string if not enough data (< 3 messages).
    """
    if not style or style.get("msg_count", 0) < 3:
        return ""

    lines = []
    msg_count = style["msg_count"]

                    
    emoji_avg = style.get("emoji_count_avg", 0)
    if emoji_avg > 0.3:
        pos_dist = style.get("emoji_position_dist", {})
                                
        dominant_pos = max(pos_dist, key=lambda k: pos_dist.get(k, 0))
        if dominant_pos != "none" and pos_dist.get(dominant_pos, 0) > msg_count * 0.4:
            if dominant_pos == "end":
                lines.append(f"   — пользователь часто ставит эмодзи в КОНЦЕ сообщений (~{emoji_avg:.1f} на сообщение)")
            elif dominant_pos == "start":
                lines.append(f"   — пользователь часто ставит эмодзи в НАЧАЛЕ сообщений (~{emoji_avg:.1f} на сообщение)")
            elif dominant_pos == "middle":
                lines.append(f"   — пользователь часто ставит эмодзи ВНУТРИ текста (~{emoji_avg:.1f} на сообщение)")
            else:
                lines.append(f"   — пользователь использует эмодзи (~{emoji_avg:.1f} на сообщение)")
    elif emoji_avg < 0.1 and msg_count > 5:
        lines.append("   — пользователь почти не использует эмодзи")

               
    typo_rate = style.get("typo_rate", 0)
    if typo_rate > 1.0:
        lines.append(f"   — пользователь пишет с ошибками/сленгом (~{typo_rate:.1f} на сообщение)")
    elif typo_rate < 0.2 and msg_count > 5:
        lines.append("   — пользователь пишет грамотно, без ошибок")

                       
    multi_sent_rate = style.get("multi_sentence_rate", 0)
    if multi_sent_rate > 0.5:
        lines.append("   — пользователь часто пишет многосложные сообщения (несколько предложений)")
    elif multi_sent_rate < 0.3 and msg_count > 5:
        lines.append("   — пользователь пишет короткими сообщениями (1 предложение)")

                          
    comma_avg = style.get("comma_avg", 0)
    enum_rate = style.get("enum_rate", 0)
    if enum_rate > 0.4 or comma_avg > 1.0:
        lines.append(f"   — пользователь использует перечисления и запятые (~{comma_avg:.1f} запятых на сообщение)")

                          
    lower_rate = style.get("starts_lower_rate", 0)
    if lower_rate > 0.7 and msg_count > 3:
        lines.append("   — пользователь часто пишет с маленькой буквы")
    elif lower_rate < 0.2 and msg_count > 5:
        lines.append("   — пользователь пишет с большой буквы")

                            
    avg_chars = style.get("avg_chars", 0)
    if avg_chars > 120:
        lines.append("   — пользователь пишет длинные сообщения")
    elif avg_chars < 40:
        lines.append("   — пользователь пишет очень короткие сообщения")

                         
    burst_msg_avg = style.get("burst_msg_count_avg", 0)
    if burst_msg_avg >= 2.5:
        lines.append(f"   — пользователь часто пишет по {burst_msg_avg:.0f} сообщения подряд")
    elif burst_msg_avg >= 1.5:
        lines.append(f"   — пользователь пишет по {burst_msg_avg:.0f} сообщения за раз")

    if not lines:
        return ""

    header = f"[стиль пользователя (на основе {msg_count} сообщений):"
    footer = "]"
    return "\n".join([header] + lines + [footer])


def detect_style_feedback(text: str) -> str | None:
    """
    Detect if the user is giving feedback about Pippo's writing style.
    Returns the aspect name if detected, None otherwise.
    """
    for pattern, aspect in _STYLE_FEEDBACK_PATTERNS:
        if pattern.search(text):
            return aspect
    return None


def adaptations_to_prompt(adaptations: dict[str, Any] | None) -> str:
    """
    Convert style adaptations/feedback into a prompt fragment.
    """
    if not adaptations:
        return ""

    parts = []

                        
    rejected = adaptations.get("rejected", [])
    if rejected:
        for item in rejected:
            if item == "emoji_marked":
                parts.append("⚠️ ПОЛЬЗОВАТЕЛЬ ПОЖАЛОВАЛСЯ НА ЭМОДЗИ — не используй эмодзи в ответах этому пользователю.")
            elif item == "mistakes_marked":
                parts.append("⚠️ ПОЛЬЗОВАТЕЛЬ ПОЖАЛОВАЛСЯ НА ОШИБКИ — пиши грамотно, без ошибок.")

                                    
    explicit = adaptations.get("explicit_preferences", "")
    if explicit:
        parts.append(f"⚠️ [предпочтения пользователя: {explicit}]")

    return "\n".join(parts) if parts else ""
