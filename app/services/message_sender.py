from __future__ import annotations

import logging
from typing import Any, Protocol

logger = logging.getLogger(__name__)


class MessageSender(Protocol):
    async def send_message(self, chat_id: int, text: str, **kwargs: Any) -> None:
        ...

    async def send_chat_action(self, chat_id: int, action: str) -> None:
        ...

    async def stop_typing(self, chat_id: int) -> None:
        ...


class AiogramMessageSender:
    def __init__(self, bot: Any) -> None:
        self._bot = bot

    async def send_message(self, chat_id: int, text: str, **kwargs: Any) -> None:
        await self._bot.send_message(chat_id, text, **kwargs)

    async def send_chat_action(self, chat_id: int, action: str) -> None:
        try:
            await self._bot.send_chat_action(chat_id, action)
        except Exception as exc:
            logger.debug("send_chat_action failed: %s", exc)

    async def stop_typing(self, chat_id: int) -> None:
        return None
