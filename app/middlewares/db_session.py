from typing import Any, Callable, Awaitable

from aiogram import BaseMiddleware
from aiogram.types import TelegramObject
from sqlalchemy.ext.asyncio import async_sessionmaker, AsyncSession

from app.llm.client import LLMClient
from app.services.message_queue import MessageBatcher


class DbSessionMiddleware(BaseMiddleware):
    def __init__(
        self,
        session_factory: async_sessionmaker[AsyncSession],
        llm_client: LLMClient,
        message_batcher: MessageBatcher | None = None,
    ):
        self.session_factory = session_factory
        self.llm_client = llm_client
        self.message_batcher = message_batcher

    async def __call__(
        self,
        handler: Callable[[TelegramObject, dict[str, Any]], Awaitable[Any]],
        event: TelegramObject,
        data: dict[str, Any],
    ) -> Any:
        async with self.session_factory() as session:
            data["session"] = session
            data["llm_client"] = self.llm_client
            if self.message_batcher is not None:
                data["message_batcher"] = self.message_batcher
            return await handler(event, data)
