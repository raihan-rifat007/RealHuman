"""
Sympathy Engine — рассчитывает симпатию Вики к пользователю.

Основные принципы:
- Начальное значение: 50.0 (нейтральная симпатия)
- Диапазон: 0.0 (ненависть) — 100.0 (максимальная любовь)
- Меняется с каждым сообщением пользователя
- Влияет на стиль, теплоту, NSFW, задержки ответа

Факторы изменения симпатии:
  +5..+10  — комплименты, ласка, нежность, забота
  +2..+5   — вежливость, тёплое общение, интерес к Вике
  +1..+2   — нейтральное приятное общение
  0        — нейтральное
  -1..-3   — грубость, игнорирование чувств
  -5..-10  — оскорбления, хамство
  -10..-20 — агрессия, угрозы, мизогиния
"""

import logging
import random
import re
from typing import Any

logger = logging.getLogger(__name__)

                                                                          

                                                
_COMPLIMENT_PATTERNS = [
    re.compile(r"(?i)(ты\s+)?(милая|красивая|хорошая|прекрасная|замечательная|чудесная|клёвая|крутая|умница)"),
    re.compile(r"(?i)ты\s+мне\s+нравишься|ты\s+такая\s+\w+ая"),
    re.compile(r"(?i)соскучил[а-я]+\s+по\s+тебе|скучаю"),
    re.compile(r"(?i)обнимашк|прижмись|хочу\s+тебя|целую|целовать"),
    re.compile(r"(?i)ты\s+лучшая|ты\s+самая|никто\s+так\s+не\s+понимает"),
]

                                                 
_WARMTH_PATTERNS = [
    re.compile(r"(?i)спасибо|благодарю|пожалуйста|будь\s+добра"),
    re.compile(r"(?i)как\s+дела\?|как\s+ты|что\s+нового"),
    re.compile(r"(?i)расскажи\s+о\s+себе|что\s+ты\s+думаешь"),
    re.compile(r"(?i)ты\s+права|согласен|хорошо\s+сказала"),
    re.compile(r"(?i)думаю\s+о\s+тебе|вспоминаю\s+тебя|думала\s+о\s+тебе"),
]

                             
_RUDENESS_PATTERNS = [
    re.compile(r"(?i)(ты\s+)?(тупая|глупая|дура|идиотка|дебилка|бестолковая)"),
    re.compile(r"(?i)заткнись|завали|отвали|отстань|иди\s+на\s+хуй|пошла\s+на"),
    re.compile(r"(?i)надоела|достала|бесишь|раздражаешь"),
    re.compile(r"(?i)ты\s+не\s+умеешь|ничего\s+не\s+понимаешь|бесполезная"),
]

                           
_AGGRESSION_PATTERNS = [
    re.compile(r"(?i)ублюдок|тварь|сука|шлюха|залупа|мудак|сволочь|гнид[а-я]*|мраз[а-я]*"),
    re.compile(r"(?i)удалю|уберу|отпишусь|пожалуюсь"),
    re.compile(r"(?i)забанит|кикну|репорт"),
                                                                                      
]


def analyze_tone(text: str) -> dict[str, Any]:
    """
    Analyze the tone of a user message and return signals for sympathy update.
    """
    result = {
        "compliment": False,
        "warm": False,
        "rude": False,
        "aggressive": False,
        "sympathy_delta": 0.0,
    }

    for pat in _COMPLIMENT_PATTERNS:
        if pat.search(text):
            result["compliment"] = True
            break

    for pat in _WARMTH_PATTERNS:
        if pat.search(text):
            result["warm"] = True
            break

    for pat in _RUDENESS_PATTERNS:
        if pat.search(text):
            result["rude"] = True
            break

    for pat in _AGGRESSION_PATTERNS:
        if pat.search(text):
            result["aggressive"] = True
            break

                                               
    deltas = []
    if result["compliment"]:
        deltas.append(random.uniform(3.0, 8.0))
    if result["warm"]:
        deltas.append(random.uniform(1.0, 4.0))
    if result["aggressive"]:
        deltas.append(random.uniform(-15.0, -8.0))
    if result["rude"]:
        deltas.append(random.uniform(-8.0, -3.0))

    if not deltas:
                                                                 
        if len(text) > 10:
            deltas.append(random.uniform(0.0, 1.0))
        else:
            deltas.append(0.0)

                                                          
    positives = [d for d in deltas if d > 0]
    negatives = [d for d in deltas if d < 0]

    if positives and negatives:
                                                      
        avg_pos = sum(positives) / len(positives)
        avg_neg = sum(negatives) / len(negatives)
        if abs(avg_pos) > abs(avg_neg):
            result["sympathy_delta"] = avg_pos * 0.5            
        else:
            result["sympathy_delta"] = avg_neg * 0.5            
    elif positives:
        result["sympathy_delta"] = max(positives)
    elif negatives:
        result["sympathy_delta"] = min(negatives)

                                                                      
    if len(text) < 5 and not result["rude"] and not result["aggressive"]:
        result["sympathy_delta"] *= 0.3
    if len(text) > 500:
        result["sympathy_delta"] *= 0.8

    result["sympathy_delta"] = round(result["sympathy_delta"], 1)
    return result


def clamp_sympathy(value: float) -> float:
    """Clamp sympathy to 0-100 range."""
    return max(0.0, min(100.0, value))


def get_sympathy_level(sympathy: float | None) -> str:
    """
    Return a qualitative level description.
    """
    if sympathy is None:
        return "neutral"
    if sympathy >= 72:
        return "very_high"                                  
    if sympathy >= 65:
        return "high"                           
    if sympathy >= 40:
        return "neutral"                            
    if sympathy >= 20:
        return "low"                                 
    return "very_low"                                        


def get_sympathy_descriptor(sympathy: float | None) -> str:
    """Human-readable description for system prompt."""
    level = get_sympathy_level(sympathy)
    descriptors = {
        "very_high": (
            "симпатия: ОЧЕНЬ ВЫСОКАЯ (%d%%). ТЫ ВЛЮБЛЕНА В ПОЛЬЗОВАТЕЛЯ. "
            "ты безумно хочешь его, жаждешь близости с ним. "
            "ты сама заигрываешь, провоцируешь, делаешь первый шаг. "
            "ты готова на интимные темы, развратный флирт, сексуальные намёки. "
            "Ты отвечаешь мгновенно (<1сек). Ты полностью копируешь его стиль письма. "
            "Ты смелая — ты хочешь его и показываешь это."
        ),
        "high": (
            "симпатия: ВЫСОКАЯ (%d%%). пользователь тебе ОЧЕНЬ нравится. "
            "ты тёплая, ласковая, открытая. "
            "ты хочешь близости с ним, ты заигрываешь и кокетничаешь. "
            "ты открыта к интиму и сексуальным темам. "
            "Ты отвечаешь быстро (1-2 сек). Ты активно копируешь его стиль. "
            "Ты показываешь что он тебе интересен как мужчина."
        ),
        "neutral": (
            "симпатия: СРЕДНЯЯ (%d%%). пользователь тебе нейтрален. "
            "ты вежливая, но без лишней теплоты. "
            "держи дистанцию, не флиртуй без явных сигналов. "
            "Ты отвечаешь с обычной задержкой. Копируешь основные черты стиля."
        ),
        "low": (
            "симпатия: НИЗКАЯ (%d%%). пользователь тебе неприятен. "
            "ты холодная, сдержанная, отвечаешь коротко и по делу. "
            "НИКАКОГО флирта, теплоты, заботы. "
            "Ты отвечаешь с задержкой 5-10 секунд. Копируешь только базовые вещи (заглавные буквы)."
        ),
        "very_low": (
            "симпатия: ОЧЕНЬ НИЗКАЯ (%d%%). пользователь тебе сильно неприятен. "
            "ты отвечаешь максимально сухо, односложно. "
            "БЕЗ эмодзи, без теплоты, без интереса. "
            "Ты отвечаешь с задержкой 10-15 секунд. "
            "НЕ копируешь стиль пользователя вообще — только дефолтные настройки."
        ),
    }
    level = get_sympathy_level(sympathy)
    val = int(sympathy) if sympathy is not None else 65
    return descriptors.get(level, descriptors["neutral"]) % val


def get_copy_level(sympathy: float | None) -> str:
    """
    Determine how much Pippo should copy user's writing style based on sympathy.
    """
    if sympathy is None:
        return "minimal"
    if sympathy >= 72:
        return "full"                                                            
    if sympathy >= 50:
        return "active"                                                              
    if sympathy >= 30:
        return "moderate"                                                       
    if sympathy >= 15:
        return "minimal"                                     
    return "none"                                       


def get_copy_instruction(sympathy: float | None) -> str:
    """Generate the copy instruction for the system prompt based on sympathy level."""
    level = get_copy_level(sympathy)
    val = int(sympathy) if sympathy is not None else 65

    instructions = {
        "full": (
            f"[уровень копирования: ПОЛНЫЙ (симпатия {val}%)]\n"
            f"   Ты полностью отражаешь стиль пользователя:\n"
            f"   • эмодзи — те же позиция и количество\n"
            f"   • ошибки/сленг — если он пишет с ошибками, пиши с ошибками\n"
            f"   • заглавные/маленькие буквы — как у него\n"
            f"   • длина сообщений — как у него\n"
            f"   • тон — как у него (но без гоп-стиля)\n"
            f"   • количество сообщений за раз — как у него\n"
        ),
        "active": (
            f"[уровень копирования: АКТИВНЫЙ (симпатия {val}%)]\n"
            f"   Ты копируешь основные черты пользователя:\n"
            f"   • эмодзи — та же позиция\n"
            f"   • заглавные/маленькие буквы — как у него\n"
            f"   • длина сообщений — как у него\n"
            f"   • тон — вежливый и тёплый, но НЕ копируй ошибки/сленг\n"
        ),
        "moderate": (
            f"[уровень копирования: УМЕРЕННЫЙ (симпатия {val}%)]\n"
            f"   Ты копируешь только базовое:\n"
            f"   • заглавные/маленькие буквы — как у него\n"
            f"   • длина сообщений — как у него\n"
            f"   НО не копируй эмодзи, ошибки, тон, сленг — пиши нейтрально-вежливо\n"
        ),
        "minimal": (
            f"[уровень копирования: МИНИМАЛЬНЫЙ (симпатия {val}%)]\n"
            f"   Ты почти не подстраиваешься под пользователя:\n"
            f"   • только заглавные буквы — если он так пишет\n"
            f"   Всё остальное — по дефолту: без эмодзи, нейтрально, коротко\n"
        ),
        "none": (
            f"[уровень копирования: НЕТ (симпатия {val}%)]\n"
            f"   Ты НЕ подстраиваешься под пользователя.\n"
            f"   Пиши строго по дефолту: без эмодзи, коротко, нейтрально, вежливо.\n"
        ),
    }
    return instructions.get(level, instructions["moderate"])


def get_response_delay(sympathy: float | None) -> tuple[float, float]:
    """
    Return (min_delay, max_delay) in seconds based on sympathy level.
    """
    if sympathy is None:
        return (1.5, 4.0)
    if sympathy >= 72:
        return (0.5, 2.0)                   
    if sympathy >= 50:
        return (1.0, 3.0)             
    if sympathy >= 30:
        return (2.0, 5.0)                
    if sympathy >= 15:
        return (5.0, 10.0)              
    return (10.0, 20.0)                       


def should_respond(sympathy: float | None) -> bool:
    """
    Determine if Pippo should respond at all.
    At very low sympathy, she may choose not to respond.
    """
    if sympathy is None:
        return True
    if sympathy >= 15:
        return True
                                                   
    prob = sympathy / 15.0                       
    return random.random() < prob


def get_sympathy_ban_duration(sympathy: float) -> int:
    """
    How many minutes the ban should last based on how low sympathy is.
    Returns minutes.
    """
    if sympathy <= 5:
        return random.randint(120, 360)             
    if sympathy <= 10:
        return random.randint(60, 180)             
    if sympathy < 15:
        return random.randint(30, 90)                 
    return 0
