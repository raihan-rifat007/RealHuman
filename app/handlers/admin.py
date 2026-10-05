import logging

from aiogram import Router, types, F
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import settings
from app.db.queries import (
    count_users,
    count_all_tokens,
    get_all_users_paginated,
    get_user_stats,
    delete_user_context,
    ban_user,
    unban_user,
    update_sympathy,
    get_or_create_behavior,
)

logger = logging.getLogger(__name__)
router = Router()

ADMIN_ID = settings.admin_tg_id

                                                             
_admin_awaiting_input: set[int] = set()
                                                                             
_admin_sympathy_input: dict[int, dict] = {}


def _is_admin(user_id: int) -> bool:
    return ADMIN_ID > 0 and user_id == ADMIN_ID


async def _reject_non_admin(callback: types.CallbackQuery) -> bool:
    """Возвращает True если не админ (прерываем). Возвращает False если админ."""
    if not _is_admin(callback.from_user.id):
        await callback.answer("Access denied: admin only.", show_alert=True)
        return True
    return False


def _main_menu_kb() -> types.InlineKeyboardMarkup:
    return types.InlineKeyboardMarkup(inline_keyboard=[
        [types.InlineKeyboardButton(text="🗑 Delete context", callback_data="admin:delete_prompt")],
        [types.InlineKeyboardButton(text="📋 All users", callback_data="admin:users:0")],
    ])


                                                                                 


@router.callback_query(F.data == "admin:panel")
async def admin_panel(callback: types.CallbackQuery, session: AsyncSession):
    if await _reject_non_admin(callback):
        return

    total_users = await count_users(session)
    total_tokens = await count_all_tokens(session)

    await callback.message.edit_text(
        f"👑 Admin panel\n"
        f"👥 Users: {total_users}\n"
        f"📊 Tokens: {total_tokens}",
        reply_markup=_main_menu_kb(),
    )
    await callback.answer()


                                                                                  


@router.callback_query(F.data == "admin:delete_prompt")
async def admin_delete_prompt(callback: types.CallbackQuery):
    if await _reject_non_admin(callback):
        return

    _admin_awaiting_input.add(callback.message.chat.id)

    kb = types.InlineKeyboardMarkup(inline_keyboard=[
        [types.InlineKeyboardButton(text="❌ Cancel", callback_data="admin:cancel_input")],
    ])
    await callback.message.edit_text(
        "🗑 Enter the Telegram ID whose context you want to delete:",
        reply_markup=kb,
    )
    await callback.answer()


@router.callback_query(F.data == "admin:cancel_input")
async def admin_cancel_input(callback: types.CallbackQuery, session: AsyncSession):
    _admin_awaiting_input.discard(callback.message.chat.id)
    await admin_panel(callback, session)


@router.message(lambda msg: _is_admin(msg.from_user.id) and msg.chat.id in _admin_awaiting_input and msg.text)
async def admin_handle_delete_input(message: types.Message, session: AsyncSession):
    _admin_awaiting_input.discard(message.chat.id)

    try:
        target_id = int(message.text.strip())
    except ValueError:
        kb = types.InlineKeyboardMarkup(inline_keyboard=[
            [types.InlineKeyboardButton(text="🔙 Back", callback_data="admin:panel")],
        ])
        await message.answer("❌ Invalid format. Enter a numeric Telegram ID.", reply_markup=kb)
        return

    success = await delete_user_context(session, target_id)

    if success:
        text = f"✅ контекст пользователя `{target_id}` удалён"
    else:
        text = f"❌ User `{target_id}` not found in database"

    kb = types.InlineKeyboardMarkup(inline_keyboard=[
        [types.InlineKeyboardButton(text="🔙 Back", callback_data="admin:panel")],
    ])
    await message.answer(text, reply_markup=kb)


                                                                                  

PAGE_SIZE = 5


@router.callback_query(F.data.startswith("admin:users:"))
async def admin_users_list(callback: types.CallbackQuery, session: AsyncSession):
    if await _reject_non_admin(callback):
        return

    parts = callback.data.split(":")
    page = int(parts[2]) if len(parts) > 2 else 0

    users = await get_all_users_paginated(session, page * PAGE_SIZE, PAGE_SIZE)
    total = await count_users(session)
    total_pages = max(1, (total + PAGE_SIZE - 1) // PAGE_SIZE)

    if not users:
        kb = types.InlineKeyboardMarkup(inline_keyboard=[
            [types.InlineKeyboardButton(text="🔙 Back", callback_data="admin:panel")],
        ])
        await callback.message.edit_text("No users found", reply_markup=kb)
        await callback.answer()
        return

                          
    user_buttons = []
    for user in users:
        name_parts = []
        if user.first_name:
            name_parts.append(user.first_name)
        if user.last_name:
            name_parts.append(user.last_name)
        label = " ".join(name_parts) or f"user_{user.user_id}"
        prefix = "🚫" if user.banned else "👤"
        user_buttons.append([
            types.InlineKeyboardButton(
                text=f"{prefix} {label}",
                callback_data=f"admin:user_detail:{user.user_id}:{page}",
            )
        ])

               
    nav_buttons = []
    if page > 0:
        nav_buttons.append(types.InlineKeyboardButton(text="◀️", callback_data=f"admin:users:{page - 1}"))
    if page < total_pages - 1:
        nav_buttons.append(types.InlineKeyboardButton(text="▶️", callback_data=f"admin:users:{page + 1}"))

    kb_buttons = user_buttons.copy()
    if nav_buttons:
        kb_buttons.append(nav_buttons)
    kb_buttons.append([types.InlineKeyboardButton(text="🔙 Back", callback_data="admin:panel")])

    await callback.message.edit_text(
        f"📋 Users (page {page + 1}/{total_pages}, total {total}):",
        reply_markup=types.InlineKeyboardMarkup(inline_keyboard=kb_buttons),
    )
    await callback.answer()


                                                                                  


@router.callback_query(F.data.startswith("admin:user_detail:"))
async def admin_user_detail(callback: types.CallbackQuery, session: AsyncSession):
    if await _reject_non_admin(callback):
        return

    parts = callback.data.split(":")
    target_id = int(parts[2])
    page = int(parts[3]) if len(parts) > 3 else 0

    stats = await get_user_stats(session, target_id)
    if not stats:
        await callback.message.edit_text(
            f"❌ User {target_id} not found",
            reply_markup=types.InlineKeyboardMarkup(inline_keyboard=[
                [types.InlineKeyboardButton(text="🔙 Back", callback_data="admin:users:0")],
            ]),
        )
        await callback.answer()
        return

                            
    name = f"{stats['first_name']} {stats['last_name']}".strip() or f"@{target_id}"
    banned = "🚫 **BANNED**" if stats["banned"] else "✅ active"
    sympathy = stats.get("sympathy", 65)
    sympathy_str = f"{sympathy:.0f}%" if sympathy is not None else "—"
    sympathy_level = "💔" if sympathy < 20 else "❤️‍🩹" if sympathy < 40 else "💛" if sympathy < 65 else "❤️" if sympathy < 80 else "🔥"

    scheduled_str = "none"
    if stats["next_scheduled"]:
        sec = stats["next_scheduled"]["time_until_seconds"]
        if sec < 60:
            scheduled_str = f"in {sec}s"
        elif sec < 3600:
            scheduled_str = f"in {sec // 60}min"
        else:
            scheduled_str = f"in {sec // 3600}h {sec % 3600 // 60}min"
        scheduled_str += f": «{stats['next_scheduled']['text'][:50]}»"

    prefs_str = stats["preferences"] or "—"

    text = (
        f"📊 **{name}**\n"
        f"🆔 `{target_id}`\n"
        f"📌 статус: {banned}\n\n"
        f"💬 сообщений: {stats['message_count']}\n"
        f"📊 токенов: {stats['total_tokens']}\n"
        f"🔄 диалогов: {stats['total_interactions']}\n"
        f"{sympathy_level} симпатия: **{sympathy_str}**\n\n"
        f"📅 запланировано: {scheduled_str}\n\n"
        f"📝 **Preferences:**\n{prefs_str}"
    )

                                      
    if stats["context_preview"]:
        text += f"\n\n**последние сообщения:**\n{stats['context_preview']}"

    kb_buttons = []
    if not stats["banned"]:
        kb_buttons.append([types.InlineKeyboardButton(text="❤️ Set sympathy", callback_data=f"admin:sympathy_set:{target_id}:{page}")])
        kb_buttons.append([types.InlineKeyboardButton(text="🗑 Clear context", callback_data=f"admin:clear_ask:{target_id}:{page}")])
        kb_buttons.append([types.InlineKeyboardButton(text="🚫 Ban", callback_data=f"admin:ban_ask:{target_id}:{page}")])
    else:
        kb_buttons.append([types.InlineKeyboardButton(text="✅ Unban", callback_data=f"admin:unban_confirm:{target_id}:{page}")])
    kb_buttons.append([types.InlineKeyboardButton(text="🔙 Back to list", callback_data=f"admin:users:{page}")])

    await callback.message.edit_text(
        text,
        reply_markup=types.InlineKeyboardMarkup(inline_keyboard=kb_buttons),
        parse_mode="Markdown",
    )
    await callback.answer()


                                                                                  


@router.callback_query(F.data.startswith("admin:clear_ask:"))
async def admin_clear_ask(callback: types.CallbackQuery):
    if await _reject_non_admin(callback):
        return

    parts = callback.data.split(":")
    target_id = int(parts[2])
    page = int(parts[3]) if len(parts) > 3 else 0

    kb = types.InlineKeyboardMarkup(inline_keyboard=[
        [
            types.InlineKeyboardButton(text="✅ Да", callback_data=f"admin:clear_yes:{target_id}:{page}"),
            types.InlineKeyboardButton(text="❌ Нет", callback_data=f"admin:user_detail:{target_id}:{page}"),
        ],
    ])
    await callback.message.edit_text(
        f"🗑 уверен что хочешь отчистить контекст пользователя `{target_id}`?\n"
        f"All messages and scheduled messages will be deleted.",
        reply_markup=kb,
        parse_mode="Markdown",
    )
    await callback.answer()


@router.callback_query(F.data.startswith("admin:clear_yes:"))
async def admin_clear_yes(callback: types.CallbackQuery, session: AsyncSession):
    if await _reject_non_admin(callback):
        return

    parts = callback.data.split(":")
    target_id = int(parts[2])
    page = int(parts[3]) if len(parts) > 3 else 0

    success = await delete_user_context(session, target_id)

    if success:
        text = f"✅ контекст пользователя `{target_id}` отчищен"
    else:
        text = f"❌ User `{target_id}` not found"

    await callback.message.edit_text(
        text,
        reply_markup=types.InlineKeyboardMarkup(inline_keyboard=[
            [types.InlineKeyboardButton(text="🔙 Back to list", callback_data=f"admin:users:{page}")],
        ]),
        parse_mode="Markdown",
    )
    await callback.answer()


                                                                                  


@router.callback_query(F.data.startswith("admin:ban_ask:"))
async def admin_ban_ask(callback: types.CallbackQuery):
    if await _reject_non_admin(callback):
        return

    parts = callback.data.split(":")
    target_id = int(parts[2])
    page = int(parts[3]) if len(parts) > 3 else 0

    kb = types.InlineKeyboardMarkup(inline_keyboard=[
        [
            types.InlineKeyboardButton(text="✅ Да", callback_data=f"admin:ban_yes:{target_id}:{page}"),
            types.InlineKeyboardButton(text="❌ Нет", callback_data=f"admin:user_detail:{target_id}:{page}"),
        ],
    ])
    await callback.message.edit_text(
        f"🚫 Are you sure you want to ban user `{target_id}`?\n"
        f"They will no longer receive messages from the bot.",
        reply_markup=kb,
        parse_mode="Markdown",
    )
    await callback.answer()


@router.callback_query(F.data.startswith("admin:ban_yes:"))
async def admin_ban_yes(callback: types.CallbackQuery, session: AsyncSession):
    if await _reject_non_admin(callback):
        return

    parts = callback.data.split(":")
    target_id = int(parts[2])
    page = int(parts[3]) if len(parts) > 3 else 0

    success = await ban_user(session, target_id)
    if success:
        text = f"🚫 пользователь `{target_id}` забанен"
    else:
        text = f"❌ User `{target_id}` not found"

    await callback.message.edit_text(
        text,
        reply_markup=types.InlineKeyboardMarkup(inline_keyboard=[
            [types.InlineKeyboardButton(text="🔙 Back to list", callback_data=f"admin:users:{page}")],
        ]),
        parse_mode="Markdown",
    )
    await callback.answer()


                                                                                  


@router.callback_query(F.data.startswith("admin:unban_confirm:"))
async def admin_unban(callback: types.CallbackQuery, session: AsyncSession):
    if await _reject_non_admin(callback):
        return

    parts = callback.data.split(":")
    target_id = int(parts[2])
    page = int(parts[3]) if len(parts) > 3 else 0

    success = await unban_user(session, target_id)
    if success:
        text = f"✅ пользователь `{target_id}` разбанен"
    else:
        text = f"❌ User `{target_id}` not found"

    await callback.message.edit_text(
        text,
        reply_markup=types.InlineKeyboardMarkup(inline_keyboard=[
            [types.InlineKeyboardButton(text="🔙 Back to list", callback_data=f"admin:users:{page}")],
        ]),
        parse_mode="Markdown",
    )
    await callback.answer()


                                                                                 


@router.callback_query(F.data.startswith("admin:sympathy_set:"))
async def admin_sympathy_set(callback: types.CallbackQuery, session: AsyncSession):
    if await _reject_non_admin(callback):
        return

    parts = callback.data.split(":")
    target_id = int(parts[2])
    page = int(parts[3]) if len(parts) > 3 else 0

    behavior = await get_or_create_behavior(session, target_id)
    cur = behavior.sympathy if behavior.sympathy is not None else 65.0

    kb = types.InlineKeyboardMarkup(inline_keyboard=[
        [
            types.InlineKeyboardButton(text="🔟−10", callback_data=f"admin:sympathy_adjust:{target_id}:{-10}:{page}"),
            types.InlineKeyboardButton(text="5️⃣−5", callback_data=f"admin:sympathy_adjust:{target_id}:{-5}:{page}"),
            types.InlineKeyboardButton(text="➖1", callback_data=f"admin:sympathy_adjust:{target_id}:{-1}:{page}"),
        ],
        [
            types.InlineKeyboardButton(text=f"❤️ {cur:.0f}%", callback_data="admin:sympathy_noop"),
        ],
        [
            types.InlineKeyboardButton(text="➕1", callback_data=f"admin:sympathy_adjust:{target_id}:{1}:{page}"),
            types.InlineKeyboardButton(text="5️⃣+5", callback_data=f"admin:sympathy_adjust:{target_id}:{5}:{page}"),
            types.InlineKeyboardButton(text="🔟+10", callback_data=f"admin:sympathy_adjust:{target_id}:{10}:{page}"),
        ],
        [
            types.InlineKeyboardButton(text="✏️ Enter value", callback_data=f"admin:sympathy_input:{target_id}:{page}"),
        ],
        [
            types.InlineKeyboardButton(text="🔙 Back", callback_data=f"admin:user_detail:{target_id}:{page}"),
        ],
    ])

    level = "💔" if cur < 20 else "❤️‍🩹" if cur < 40 else "💛" if cur < 65 else "❤️" if cur < 80 else "🔥"
    await callback.message.edit_text(
        f"❤️ **Sympathy** for user `{target_id}`\n\n"
        f"Current value: {level} **{cur:.0f}%**\n\n"
        f"Choose an adjustment or enter a value manually (0-100):",
        reply_markup=kb,
        parse_mode="Markdown",
    )
    await callback.answer()


@router.callback_query(F.data.startswith("admin:sympathy_adjust:"))
async def admin_sympathy_adjust(callback: types.CallbackQuery, session: AsyncSession):
    if await _reject_non_admin(callback):
        return

    parts = callback.data.split(":")
    target_id = int(parts[2])
    delta = int(parts[3])
    page = int(parts[4]) if len(parts) > 4 else 0

    behavior = await get_or_create_behavior(session, target_id)
    cur = behavior.sympathy if behavior.sympathy is not None else 65.0
    new_val = max(0.0, min(100.0, cur + delta))

    await update_sympathy(session, target_id, new_val)

    level = "💔" if new_val < 20 else "❤️‍🩹" if new_val < 40 else "💛" if new_val < 65 else "❤️" if new_val < 80 else "🔥"

    kb = types.InlineKeyboardMarkup(inline_keyboard=[
        [
            types.InlineKeyboardButton(text="🔟−10", callback_data=f"admin:sympathy_adjust:{target_id}:{-10}:{page}"),
            types.InlineKeyboardButton(text="5️⃣−5", callback_data=f"admin:sympathy_adjust:{target_id}:{-5}:{page}"),
            types.InlineKeyboardButton(text="➖1", callback_data=f"admin:sympathy_adjust:{target_id}:{-1}:{page}"),
        ],
        [
            types.InlineKeyboardButton(text=f"{level} {new_val:.0f}%", callback_data="admin:sympathy_noop"),
        ],
        [
            types.InlineKeyboardButton(text="➕1", callback_data=f"admin:sympathy_adjust:{target_id}:{1}:{page}"),
            types.InlineKeyboardButton(text="5️⃣+5", callback_data=f"admin:sympathy_adjust:{target_id}:{5}:{page}"),
            types.InlineKeyboardButton(text="🔟+10", callback_data=f"admin:sympathy_adjust:{target_id}:{10}:{page}"),
        ],
        [
            types.InlineKeyboardButton(text="✏️ Enter value", callback_data=f"admin:sympathy_input:{target_id}:{page}"),
        ],
        [
            types.InlineKeyboardButton(text="🔙 Back", callback_data=f"admin:user_detail:{target_id}:{page}"),
        ],
    ])

    await callback.message.edit_text(
        f"❤️ **Sympathy** for user `{target_id}`\n\n"
        f"Current value: {level} **{new_val:.0f}%**\n"
        f"(change: {delta:+d})\n\n"
        f"Choose an adjustment or enter a value manually (0-100):",
        reply_markup=kb,
        parse_mode="Markdown",
    )
    await callback.answer()


@router.callback_query(F.data.startswith("admin:sympathy_input:"))
async def admin_sympathy_input(callback: types.CallbackQuery):
    if await _reject_non_admin(callback):
        return

    parts = callback.data.split(":")
    target_id = int(parts[2])
    page = int(parts[3]) if len(parts) > 3 else 0

    _admin_sympathy_input[callback.message.chat.id] = {"target_id": target_id, "page": page}

    kb = types.InlineKeyboardMarkup(inline_keyboard=[
        [types.InlineKeyboardButton(text="❌ Cancel", callback_data=f"admin:sympathy_set:{target_id}:{page}")],
    ])
    await callback.message.edit_text(
        f"✏️ Enter a sympathy value from 0 to 100 for user `{target_id}`:",
        reply_markup=kb,
        parse_mode="Markdown",
    )
    await callback.answer()


@router.callback_query(F.data == "admin:sympathy_noop")
async def admin_sympathy_noop(callback: types.CallbackQuery):
    await callback.answer()


@router.message(lambda msg: _is_admin(msg.from_user.id) and msg.chat.id in _admin_sympathy_input and msg.text)
async def admin_handle_sympathy_input(message: types.Message, session: AsyncSession):
    data = _admin_sympathy_input.pop(message.chat.id, None)
    if not data:
        return

    target_id = data["target_id"]
    page = data["page"]

    try:
        val = float(message.text.strip().replace("%", ""))
        if val < 0 or val > 100:
            raise ValueError
    except (ValueError, TypeError):
        kb = types.InlineKeyboardMarkup(inline_keyboard=[
            [types.InlineKeyboardButton(text="🔙 Try again", callback_data=f"admin:sympathy_input:{target_id}:{page}")],
        ])
        await message.answer("❌ Invalid value. Enter a number from 0 to 100.", reply_markup=kb)
        return

    await update_sympathy(session, target_id, val)

    level = "💔" if val < 20 else "❤️‍🩹" if val < 40 else "💛" if val < 65 else "❤️" if val < 80 else "🔥"

    kb = types.InlineKeyboardMarkup(inline_keyboard=[
        [types.InlineKeyboardButton(text="🔙 Back to user", callback_data=f"admin:user_detail:{target_id}:{page}")],
    ])
    await message.answer(
        f"✅ Sympathy for user `{target_id}` set to {level} **{val:.0f}%**",
        reply_markup=kb,
        parse_mode="Markdown",
    )
