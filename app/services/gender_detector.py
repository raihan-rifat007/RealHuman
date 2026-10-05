"""
Определение пола пользователя по имени и фамилии.
Использует эвристики на основе окончаний:
  — женские имена чаще кончаются на а, я, ия, ья
  — мужские — на согласную, й
  — фамилии: женские на а, ая, ина, ова; мужские на согласную, ов, ев, ин

Returns: "male" | "female" | "unknown"
"""


def _normalize(name: str | None) -> str:
    if not name:
        return ""
    return name.strip().lower()


                                                               
_AMBIGUOUS_NAMES: frozenset = frozenset({
    "саша", "женя", "валя", "шура", "слава",
    "алекс", "жека",
    "alex", "sasha", "zhenya", "valya",
    "shura", "slava", "zheka",
    "sam", "casey", "jordan", "jamie", "riley",
    "jayden", "avery", "quinn", "skyler", "skylar",
    "finley", "harper", "parker", "emerson", "drew",
    "morgan", "charlie", "rowan", "ellis", "sage",
    "reese", "kendall", "taylor", "sydney", "devon",
    "ashley", "leslie", "lindsay", "stacey", "tracy",
})

                                 
_FEMALE_FIRST_STRONG: frozenset = frozenset({"ия", "ья", "ая"})

                                     
_FEMALE_LAST_ENDINGS: frozenset = frozenset({
    "а", "ая", "ина", "ова", "ева", "ская", "цкая", "их", "ых",
})

                                     
_MALE_LAST_ENDINGS: frozenset = frozenset({
    "ов", "ев", "ин", "ын", "ский", "цкий", "ой", "их", "ых",
})

                                      
_VOWELS: frozenset = frozenset(
    "аеёиоуыэюaeiou"
)


def detect_gender(first_name: str | None, last_name: str | None) -> str:
    """
    Определяет вероятный пол пользователя по имени и фамилии.

    Returns: "male" | "female" | "unknown"
    """
    fn = _normalize(first_name)
    ln = _normalize(last_name)

                                                  
    if fn in _AMBIGUOUS_NAMES:
        return "unknown"

    if not fn:
        return _by_last_name(ln)

                                                     
    for ending in _FEMALE_FIRST_STRONG:
        if fn.endswith(ending):
            return "female"

                                                                       
    if fn[-1] in ("а", "я") and len(fn) > 3:
        return "female"

                                     
    if fn[-1] == "й":
        return "male"

                                             
    if fn[-1] not in _VOWELS:
        return "male"

                                                                   
    if fn[-1] in _VOWELS:
        return _by_last_name(ln)

              
    return _by_last_name(ln)


def _by_last_name(ln: str) -> str:
    """Пытается определить пол по фамилии."""
    if not ln:
        return "unknown"

    for ending in _FEMALE_LAST_ENDINGS:
        if ln.endswith(ending):
            return "female"

    for ending in _MALE_LAST_ENDINGS:
        if ln.endswith(ending):
            return "male"

                                  
    if ln[-1] in ("а", "я"):
        return "female"

                                    
    if ln[-1] not in _VOWELS:
        return "male"

    return "unknown"
