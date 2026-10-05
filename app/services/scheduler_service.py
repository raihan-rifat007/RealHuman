import asyncio
import logging

from sqlalchemy.ext.asyncio import async_sessionmaker, AsyncSession

from app.services.message_sender import MessageSender
from app.services.response_processor import is_emoji_only

from app.db.queries import get_pending_messages, mark_sent, cleanup_expired_scheduled

logger = logging.getLogger(__name__)


def _ensure_text(msg_text: str) -> str:
    """Safety filter: ensure scheduled messages have text, not just emoji."""
    text = msg_text.strip()
    if not text:
        return "приветик.."
    if is_emoji_only(text):
        return f"приветик.. {text}"
    return msg_text


async def scheduler_loop(sender: MessageSender, session_factory: async_sessionmaker[AsyncSession]):
    while True:
        try:
            async with session_factory() as session:
                pending = await get_pending_messages(session)
                for msg in pending:
                    try:
                        safe_text = _ensure_text(msg.text)
                        await sender.send_message(chat_id=msg.user_id, text=safe_text)
                        await mark_sent(session, msg.id)
                        logger.info("sent scheduled message %s to user %s", msg.id, msg.user_id)
                    except Exception as e:
                        logger.error("failed to send scheduled message %s: %s", msg.id, e)

                await cleanup_expired_scheduled(session)
        except Exception as e:
            logger.error("scheduler loop error: %s", e)

        await asyncio.sleep(5)


async def resend_missed_on_startup(session_factory: async_sessionmaker[AsyncSession], sender: MessageSender):
    async with session_factory() as session:
        pending = await get_pending_messages(session)
        for msg in pending:
            try:
                safe_text = _ensure_text(msg.text)
                await sender.send_message(chat_id=msg.user_id, text=safe_text)
                await mark_sent(session, msg.id)
                logger.info("resent missed scheduled message %s to user %s", msg.id, msg.user_id)
            except Exception as e:
                logger.error("failed to resend missed message %s: %s", msg.id, e)
