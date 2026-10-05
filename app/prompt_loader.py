"""Loads prompts from files.

Text prompts are stored in the prompts directory and can be edited without changing Python code.
"""

from pathlib import Path

_PROMPT_DIR = Path(__file__).resolve().parent.parent / "prompts"


def load_prompt(filename: str) -> str:
    """Loads a prompt from the prompts directory.
    
    Args:
        filename: относительный путь к файлу (напр. "system_prompt.txt" или "tools/send_message_later.txt")
    
    Returns:
        Содержимое файла как строка.
    """
    path = _PROMPT_DIR / filename
    return path.read_text(encoding="utf-8")
