from aiogram import Router, types
from aiogram.filters import Command
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import settings
from app.db.queries import get_or_create_user, count_users, count_all_tokens, get_or_create_behavior, save_message
from app.services.gender_detector import detect_gender

router = Router()

ADMIN_ID = settings.admin_tg_id


def _admin_panel_kb() -> types.InlineKeyboardMarkup:
    return types.InlineKeyboardMarkup(inline_keyboard=[
        [types.InlineKeyboardButton(text="🗑 Delete context", callback_data="admin:delete_prompt")],
        [types.InlineKeyboardButton(text="📋 All users", callback_data="admin:users:0")],
    ])


async def _show_admin_panel(event: types.Message, session: AsyncSession):
    """Показывает админ-панель."""
    total_users = await count_users(session)
    total_tokens = await count_all_tokens(session)
    await event.answer(
        f"👑 Admin panel\n"
        f"👥 Users: {total_users}\n"
        f"📊 Tokens: {total_tokens}",
        reply_markup=_admin_panel_kb(),
    )


@router.message(Command("start"))
async def cmd_start(message: types.Message, session: AsyncSession):
    user_id = message.from_user.id
    first_name = message.from_user.first_name
    last_name = message.from_user.last_name
    username = message.from_user.username

                                              
    if ADMIN_ID > 0 and user_id == ADMIN_ID:
        await get_or_create_user(session, user_id, first_name=first_name, last_name=last_name, username=username)
        await _show_admin_panel(message, session)
        return

                                              
    await get_or_create_user(session, user_id, first_name=first_name, last_name=last_name, username=username)

                                                                  
    behavior = await get_or_create_behavior(session, user_id)
    gender = detect_gender(first_name, last_name)
    if behavior.detected_gender != gender:
        behavior.detected_gender = gender
        await session.commit()

                                                                            
                                           
    if first_name:
        greeting = (
            f"hey, {first_name}! nice to meet you ✨\n"
            f"tell me something about yourself.."
        )
    else:
        greeting = (
            "hey! nice to meet you ✨\n"
            "tell me something about yourself.."
        )
                                                                    
    await save_message(session, user_id, "assistant", greeting, tokens=0)
    await message.answer(greeting)
