import logging

from aiogram import Router, types
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import settings
from app.db.queries import get_or_create_behavior, get_or_create_user, is_user_banned
from app.services.gender_detector import detect_gender
from app.services.message_queue import MessageBatcher

router = Router()
logger = logging.getLogger(__name__)
ADMIN_ID = settings.admin_tg_id


@router.message()
async def handle_message(
    message: types.Message,
    session: AsyncSession,
    message_batcher: MessageBatcher,
):
    if not message.text or not message.from_user:
        return

    user_id = message.from_user.id
    if ADMIN_ID > 0 and user_id == ADMIN_ID:
        return

    if await is_user_banned(session, user_id):
        return

    await get_or_create_user(
        session,
        user_id,
        first_name=message.from_user.first_name,
        last_name=message.from_user.last_name,
        username=message.from_user.username,
    )

    behavior = await get_or_create_behavior(session, user_id)
    if behavior.detected_gender is None:
        behavior.detected_gender = detect_gender(
            message.from_user.first_name,
            message.from_user.last_name,
        )
        await session.commit()

    text = message.text.strip()
    if not text:
        return

    await message_batcher.submit(user_id, message.chat.id, text)
    logger.info("queued message from user %s", user_id)
