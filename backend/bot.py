from backend.logg import log_message
import asyncio
from contextlib import contextmanager
from dotenv import load_dotenv
import os
from aiogram.types import PreCheckoutQuery,Message
load_dotenv()  # загружает переменные из .env в окружение
from aiogram import F
from aiogram.filters import CommandStart
from aiogram import Bot, Dispatcher, types
from backend.app.database.connection import connection_context
import mysql.connector
from mysql.connector import Error
from aiogram.exceptions import TelegramNetworkError
from backend.app.database.connection import close_connection_pool
import httpx
from aiogram import Router, types
from aiogram.types import Message, CallbackQuery
import traceback
from typing import Dict, Any, Optional
from aiogram.utils.keyboard import InlineKeyboardBuilder
from aiogram.types import InlineKeyboardButton, InlineKeyboardMarkup
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.types import Message as TgMessage, InaccessibleMessage
import requests
password_casino = os.getenv("PASSWORD_CASINO")


API_URL = "http://localhost:8000"

BOT_TOKEN = os.getenv("BOT_TOKEN")
ADMIN_IDS = list(map(int, os.getenv('ADMIN_IDS').split(',')))
if BOT_TOKEN is None:
    raise ValueError("Переменная окружения BOT_TOKEN не установлена.")

TELEGRAM_API_URL = f"https://api.telegram.org/bot{BOT_TOKEN}"
# Создаем объекты бота и диспетчера
bot = Bot(token=BOT_TOKEN)
dp = Dispatcher()
router = Router()
dp.include_router(router)
from aiogram.types import InlineKeyboardMarkup, InlineKeyboardButton

keyboard = InlineKeyboardMarkup(inline_keyboard=[
    [InlineKeyboardButton(text="Испытать удачу!", url="t.me/GiftsTrustBot/Casino")]
])

# Функция регистрации пользователя
async def register_user(message: types.Message):
    """
    Регистрирует пользователя в базе данных, если он еще не зарегистрирован.
    Args:
        message (types.Message): Сообщение от aiogram с данными пользователя.
    Returns:
        bool: True, если регистрация успешна или пользователь уже существует, False при ошибке.
    """
    if not message.from_user:
        await log_message("Ошибка: сообщение не содержит данных пользователя")
        return False

    telegram_id = message.from_user.id
    username = message.from_user.username
    first_name = message.from_user.first_name
    photo_file_id = None

    # Получение file_id аватарки, если есть
    try:
        photos = await message.from_user.get_profile_photos(limit=1)
        if photos.photos:
            photo_file_id = photos.photos[0][-1].file_id
    except Exception as e:
        await log_message(f"Ошибка при получении аватарки пользователя {telegram_id}: {e}")

    try:
        with connection_context() as (conn, cur):
            # Проверяем, существует ли пользователь
            cur.execute("SELECT id FROM users WHERE telegram_id = %s", (telegram_id,))
            if cur.fetchone():
                await log_message(f"Пользователь с telegram_id {telegram_id} уже зарегистрирован")
                return True

            # Регистрируем нового пользователя
            cur.execute(
                """
                INSERT INTO users (telegram_id, username, first_name, photo_file_id, is_admin)
                VALUES (%s, %s, %s, %s, %s)
                """,
                (telegram_id, username, first_name, photo_file_id, telegram_id in ADMIN_IDS)
            )
            conn.commit()
            await log_message(f"Пользователь {telegram_id} ({username}) успешно зарегистрирован")
            return True

    except Error as e:
        await log_message(f"Ошибка при регистрации пользователя {telegram_id}: {e}")
        return False

@dp.message(CommandStart())
async def start(message: types.Message, command: CommandStart):
    args = message.text.split()[1:] if message.text else []  # Аргументы команды
    referrer_id = None
    if args:
        try:
            referrer_id = int(args[0])  # Берём первый аргумент
        except ValueError:
            referrer_id = None

    telegram_id = message.from_user.id if message.from_user else None

    # Регистрируем пользователя, даже если нет аргументов
    success = await register_user(message)

    if success:
        # Если пришёл по реферальной ссылке и не сам себя пригласил, и telegram_id определен
        if referrer_id and telegram_id is not None and referrer_id != telegram_id:
            await process_referral(referrer_id, telegram_id)

        await message.answer(
            "<b>Добро пожаловать в наше казино! 🎰</b>\n\n"
            "Жми кнопку ниже и переходи в мини-приложение, чтобы испытать удачу прямо сейчас! 🍀",
            parse_mode="HTML",
            reply_markup=keyboard
        )
    else:
        await message.answer(
            "Произошла ошибка при регистрации. Попробуйте позже.",
            parse_mode="HTML",
        )

async def process_referral(referrer_id: int, friend_id: int):
    with connection_context() as (conn, cur):
        # Проверяем, не был ли уже приглашён этот пользователь
        cur.execute("SELECT referred_ids FROM users_referrals WHERE telegram_id = %s", (referrer_id,))
        row = cur.fetchone()

        if row:
            referred_ids = row[0].split(",") if row[0] else []
            if str(friend_id) in referred_ids:
                return  # Уже был приглашён
            referred_ids.append(str(friend_id))
            cur.execute(
                "UPDATE users_referrals SET referred_ids = %s WHERE telegram_id = %s",
                (",".join(referred_ids), referrer_id)
            )
        else:
            cur.execute(
                "INSERT INTO users_referrals (telegram_id, referred_ids) VALUES (%s, %s)",
                (referrer_id, str(friend_id))
            )
        conn.commit()

        # Получаем текущие балансы
        cur.execute("SELECT balance_stars, balance_tickets FROM users WHERE telegram_id = %s", (referrer_id,))
        balances = cur.fetchone()
        if not balances:
            # Пользователь не найден, можно логировать и выйти
            await log_message(f"Пользователь {referrer_id} не найден при обновлении баланса по рефералу")
            return

        balance_stars, balance_tickets = balances
        await log_message(f"Баланс пользователя {referrer_id} перед обновлением: звёзды={balance_stars}, билеты={balance_tickets}")
        balance_tickets += 1  # Добавляем билет

    # Теперь вызываем update_balances асинхронно, вне контекста соединения
    await call_update_balances(referrer_id, balance_stars, balance_tickets)

async def call_update_balances(telegram_id: int, balance_stars: float, balance_tickets: float):
    async with httpx.AsyncClient() as client:
        await log_message(f"Обновление баланса для пользователя {telegram_id}: звёзды={balance_stars}, билеты={balance_tickets}")
        response = await client.post(
            f"{API_URL}/users/{telegram_id}/update_balances",
            json={"balance_stars": balance_stars, "balance_tickets": balance_tickets}
        )
        response.raise_for_status()
        return response.json()      
        await log_message(f"Баланс для пользователя {telegram_id} успешно обновлён: {response.json()}")


# ===============================
# КЛАВИАТУРЫ
# ===============================
def admin_keyboard() -> InlineKeyboardMarkup:
    builder = InlineKeyboardBuilder()
    builder.row(InlineKeyboardButton(text = "📊 Статистика", callback_data="admin_stats"), width=1)
    builder.row(
        InlineKeyboardButton(text ="🎟 Промокоды", callback_data="admin_promos"),
        InlineKeyboardButton(text ="➕ Добавить предмет", callback_data="admin_add_item"),
        InlineKeyboardButton(text ="➕ Добавить Задание", callback_data="admin_add_task"),
        width=2
    )
    builder.row(InlineKeyboardButton(text ="📢 Рассылка", callback_data="admin_broadcast"), width=1)
    return builder.as_markup()

def promo_keyboard() -> InlineKeyboardMarkup:
    builder = InlineKeyboardBuilder()
    builder.row(InlineKeyboardButton(text ="🎟 Создать новый промокод", callback_data="create_promos"), width=1)
    builder.row(InlineKeyboardButton(text ="⬅️ Назад в админ-панель", callback_data="admin_back"), width=1)
    return builder.as_markup()

def back_to_admin_keyboard() -> InlineKeyboardMarkup:
    builder = InlineKeyboardBuilder()
    builder.row(InlineKeyboardButton(text ="⬅️ Назад в админ-панель", callback_data="admin_back"), width=1)
    return builder.as_markup()

def stacit() -> InlineKeyboardMarkup:
    builder = InlineKeyboardBuilder()
    builder.row(InlineKeyboardButton(text ="Посмотреть статистику мини аппа", callback_data="statist"), width=1)
    return builder.as_markup()

def rass() -> InlineKeyboardMarkup:
    builder = InlineKeyboardBuilder()
    builder.row(InlineKeyboardButton(text ="Создать рассылку", callback_data="admin_broadcast"), width=1)
    return builder.as_markup()

def build_button_decision_keyboard() -> InlineKeyboardBuilder:
    builder = InlineKeyboardBuilder()
    builder.row(
        InlineKeyboardButton(text="✅ Добавить кнопку", callback_data="add_button"),
        InlineKeyboardButton(text="❌ Без кнопки", callback_data="no_button")
    )
    return builder

def build_confirm_broadcast_keyboard() -> InlineKeyboardBuilder:
    builder = InlineKeyboardBuilder()
    builder.row(
        InlineKeyboardButton(text="📤 Отправить рассылку", callback_data="start_broadcast"),
        InlineKeyboardButton(text="❌ Отмена", callback_data="cancel_broadcast")
    )
    return builder

def add_items() -> InlineKeyboardBuilder:
    builder = InlineKeyboardBuilder()
    # Каждая row принимает кнопки напрямую
    builder.row(
        InlineKeyboardButton(text="Добавить предмет в общ", callback_data="add_item_global")
    )
    builder.row(
        InlineKeyboardButton(text="Добавить предмет в рулетку", callback_data="add_item_roulette")
    )
    return builder  # возвращаем builder, а не as_markup()

def add_tascs() -> InlineKeyboardBuilder:
    builder = InlineKeyboardBuilder()
    # Каждая row принимает кнопки напрямую
    builder.row(
        InlineKeyboardButton(text="+ Задание", callback_data="add_worc")
    )

    return builder  # возвращаем builder, а не as_markup()



# ===============================
# СОСТОЯНИЯ FSM
# ===============================
class AddTaskStates(StatesGroup):
    waiting_for_title = State()
    waiting_for_reward_type = State()
    waiting_for_reward_amount = State()
    waiting_for_max_completions = State()
    waiting_for_channel = State()

class AddRouletteItemStates(StatesGroup):
    waiting_for_item_id = State()
    waiting_for_roulette_slug = State()
    waiting_for_weight = State()

class AddItemStates(StatesGroup):
    waiting_for_name = State()
    waiting_for_description = State()
    waiting_for_image = State()

class PromoForm(StatesGroup):
    waiting_for_data = State()

class BroadcastStates(StatesGroup):
    waiting_for_content = State()
    waiting_for_button_decision = State()
    waiting_for_button_text = State()
    waiting_for_button_url = State()
    confirm_broadcast = State()
# ===============================
# АДМИН-ПАНЕЛЬ
# ===============================
@dp.message(F.text.startswith("/admpanel"))
async def start_admin(message: Message, state: FSMContext):
    await state.clear()
    user_id = message.from_user.id if message.from_user else None
    if not user_id:
        await message.answer("❌ Не удалось определить пользователя.")
        return

    try:
        with connection_context() as (conn, cur):
            cur.execute("SELECT is_admin FROM users WHERE telegram_id = %s", (user_id,))
            row = cur.fetchone()

        if row and row[0]:
            await message.answer("✅ Добро пожаловать в админку!\nВыберите действие:", reply_markup=admin_keyboard())
        else:
            await message.answer("❌ У вас нет доступа в админ-панель.")

    except Exception as e:
        await message.answer("⚠️ Ошибка проверки прав. Попробуйте позже.")
        print(f"DB error: {e}")

# ==============================
# ОБРАБОТЧИКИ КНОПОК
# ===============================
@router.callback_query(lambda c: c.data == "admin_back")
async def handle_admin_back(callback: CallbackQuery):
    message = callback.message  # Сохраняем сообщение в переменную

    # Проверяем, что сообщение существует и редактируемое
    if not message or not isinstance(message, TgMessage):
        await callback.answer("❌ Сообщение недоступно для редактирования", show_alert=True)
        return

    await message.edit_text(
        "👋 Добро пожаловать обратно в админ-панель!\nВыберите действие:",
        reply_markup=admin_keyboard()
    )
    await callback.answer()

@router.callback_query(lambda c: c.data and c.data.startswith("admin_"))
async def handle_admin_callbacks(callback: CallbackQuery):
    message = callback.message

    # Проверяем, что сообщение существует и редактируемое
    if not message or not isinstance(message, TgMessage):
        await callback.answer("❌ Сообщение недоступно для редактирования", show_alert=True)
        return

    # Проверяем, что callback.data не None
    if not callback.data:
        await callback.answer("❌ Данные кнопки недоступны", show_alert=True)
        return

    action = callback.data.split("admin_")[1]

    if action == "stats":
        await message.edit_text("📊 Нажми кнопку ниже", reply_markup=stacit())
    elif action == "promos":
        await message.edit_text("🎟 Меню промокодов:", reply_markup=promo_keyboard())
    elif action == "add_item":
        await message.edit_text(
            "➕ <b>Добавление предмета</b>\n\n"
            "Привет! Чтобы добавить предмет, следуй инструкции:\n"
            "1️⃣ Сначала добавь предмет в общую таблицу.\n"
            "2️⃣ После этого тебе выдадут <b>ID предмета</b>.\n"
            "3️⃣ С помощью этого ID ты сможешь добавить предмет в рулетку и настроить шансы.\n\n"
            "⚠️ Внимательно проверяй ID предмета — ошибка приведёт к сбою при вращении рулетки.",
            reply_markup=add_items().as_markup(),
            parse_mode="HTML"
        )
    elif action == "broadcast":
        await message.edit_text("📢 Подготовка к рассылке", reply_markup=rass())
    elif action == "add_task":
        await message.edit_text("Что бы добавить задание нажмите ниже", reply_markup=add_tascs().as_markup())

    else:
        await message.edit_text("❌ Неизвестное действие")

    await callback.answer()

# ===============================
# СОЗДАНИЕ ПРОМОКОДА
# ===============================
@router.callback_query(lambda c: c.data == "create_promos")
async def handle_create_promos(callback: CallbackQuery, state: FSMContext):
    if not callback.message or not hasattr(callback.message, "edit_text"):
        await callback.answer("❌ Сообщение недоступно", show_alert=True)
        return

    await callback.message.edit_text(
        "✏️ Введите промокод, максимальное количество активаций и вознаграждение через пробел:\n"
        "Пример: TEST123 10 50\n\nПосле ввода данные будут отправлены на сервер."
    )
    await state.set_state(PromoForm.waiting_for_data)
    await callback.answer()

@router.message(PromoForm.waiting_for_data)
async def receive_promo_data(msg: Message, state: FSMContext):
    try:
        parts = msg.text.split()
        if len(parts) != 3:
            await msg.answer("❌ Неверный формат. Попробуйте ещё раз.")
            return

        code, max_activations_str, reward_str = parts
        max_activations, reward = int(max_activations_str), int(reward_str)

        async with httpx.AsyncClient() as client:
            response = await client.post(
                f"{API_URL}/create_promo",
                params={
                    "code": code,
                    "max_activations": max_activations,
                    "reward": reward,
                    "telegram_id": msg.from_user.id
                }
            )

        data = response.json()
        if data.get("status") == "ok":
            await msg.answer(f"✅ Промокод {code} успешно создан!", reply_markup=back_to_admin_keyboard())
        else:
            await msg.answer(f"❌ Ошибка: {data.get('detail', 'Неизвестная ошибка')}")

    except Exception as e:
        await msg.answer(f"❌ Произошла ошибка: {e}")

    finally:
        await state.clear()

# ===============================
# Статистика
# ===============================
@router.callback_query(lambda c: c.data == "statist")
async def handle_statistics(callback: CallbackQuery):
    message = callback.message
    if message is None or not hasattr(message, "edit_text"):
        await callback.answer("❌ Сообщение недоступно для редактирования", show_alert=True)
        return

    try:
        with connection_context() as (conn, cur):
            # Пользователи
            cur.execute("SELECT COUNT(*) FROM users")
            total_users = cur.fetchone()[0]

            cur.execute("SELECT COUNT(*) FROM users WHERE is_admin = TRUE")
            total_admins = cur.fetchone()[0]

            cur.execute("SELECT SUM(balance_stars), SUM(balance_tickets) FROM users")
            total_stars, total_tickets = cur.fetchone()
            total_stars = total_stars or 0
            total_tickets = total_tickets or 0

            # Промокоды
            cur.execute("SELECT COUNT(*) FROM promo_codes")
            total_promos = cur.fetchone()[0]

            cur.execute("SELECT COUNT(*) FROM promo_codes WHERE exhausted_at IS NOT NULL")
            used_promos = cur.fetchone()[0]

            # Спины
            cur.execute("SELECT COUNT(*) FROM roulette_history")
            total_roulette_spins = cur.fetchone()[0]

            cur.execute("SELECT COUNT(*) FROM slot_machine_history")
            total_slot_spins = cur.fetchone()[0]

            # Задания
            cur.execute("SELECT COUNT(*) FROM tasks")
            total_tasks = cur.fetchone()[0]

            cur.execute("SELECT COUNT(*) FROM user_tasks")
            completed_tasks = cur.fetchone()[0]

            # Донаты
            cur.execute("SELECT COUNT(*) FROM donations")
            total_donations = cur.fetchone()[0]

            # Выводы
            cur.execute("SELECT COUNT(*) FROM withdraw_requests")
            total_withdraws = cur.fetchone()[0]

        stats_text = (
    f"📊 <b>Статистика мини-аппа</b>\n\n"
    f"👥 <b>Пользователи:</b> <code>{total_users}</code>\n"
    f"🛡 <b>Администраторы:</b> <code>{total_admins}</code>\n"
    f"⭐ <b>Всего звёзд:</b> <code>{total_stars}</code>\n"
    f"🎫 <b>Всего билетов:</b> <code>{total_tickets}</code>\n\n"
    f"🎟 <b>Промокодов:</b> <code>{total_promos}</code> "
    f"(<i>использовано: {used_promos}</i>)\n"
    f"🎰 <b>Спинов рулетки:</b> <code>{total_roulette_spins}</code>\n"
    f"🎰 <b>Спинов слотов:</b> <code>{total_slot_spins}</code>\n\n"
    f"📝 <b>Заданий всего:</b> <code>{total_tasks}</code> "
    f"(<i>выполнено: {completed_tasks}</i>)\n"
    f"💰 <b>Донатов:</b> <code>{total_donations}</code>\n"
    f"🏧 <b>Выводов:</b> <code>{total_withdraws}</code>\n"
)


        await message.edit_text(
    stats_text,
    reply_markup=back_to_admin_keyboard(),
    parse_mode="HTML"
)

        await callback.answer()

    except Exception as e:
        await callback.answer(f"❌ Ошибка при получении статистики: {e}", show_alert=True)

# ===============================
# Рассылка
# ===============================
# ---- Безопасные функции для работы с сообщениями ----
async def safe_delete(msg):
    if msg and hasattr(msg, "delete"):
        try:
            await msg.delete()
        except Exception as e:
            await log_message(f"Ошибка safe_delete: {e}")

async def safe_answer(msg, text: str, **kwargs):
    if msg and hasattr(msg, "answer"):
        try:
            await msg.answer(text, **kwargs)
        except Exception as e:
            await log_message(f"Ошибка safe_answer: {e}\nТекст: {text}")

async def safe_edit(msg, text: str, **kwargs):
    if msg and hasattr(msg, "edit_text"):
        try:
            await msg.edit_text(text, **kwargs)
        except Exception as e:
            await log_message(f"Ошибка safe_edit: {e}\nТекст: {text}")

# ---- Шаг 1: Запрос содержимого ----
@dp.callback_query(F.data == "admin_broadcast")
async def handle_broadcast_button(callback: CallbackQuery, state: FSMContext):
    instructions = (
        "📬 <b>Создание рассылки</b>\n\n"
        "Отправьте текст, фото или видео для рассылки.\n"
        "⚠️ Видео больше 50 МБ не поддерживаются.\n"
        "Для отмены отправьте /cancel."
    )
    await log_message(f"Запрос содержимого рассылки от user_id={callback.from_user.id}")
    await safe_edit(callback.message, instructions, parse_mode='HTML')
    await state.set_state(BroadcastStates.waiting_for_content)
    await callback.answer()

# ---- Шаг 2: Получение контента ----
@dp.message(BroadcastStates.waiting_for_content, F.content_type.in_([F.text, F.photo, F.video]))
async def handle_broadcast_content(message, state: FSMContext):
    text_content = getattr(message, "text", None)
    if text_content == "/cancel":
        await safe_delete(message)
        await state.clear()
        return await safe_answer(message, "🚫 Рассылка отменена.")

    content = {
        "type": getattr(message, "content_type", "text"),
        "text": getattr(message, "caption", None) or text_content or "",
        "file_id": (message.photo[-1].file_id if getattr(message, "photo", None) else
                    message.video.file_id if getattr(message, "video", None) else None)
    }
    await log_message(f"Получен контент для рассылки: {content}")
    await state.update_data(content=content)
    await safe_delete(message)

    keyboard = build_button_decision_keyboard()
    await safe_answer(message, "➡️ Хотите добавить инлайн-кнопку?", reply_markup=keyboard.as_markup())
    await state.set_state(BroadcastStates.waiting_for_button_decision)

# ---- Шаг 3: Решение о кнопке ----
@dp.callback_query(BroadcastStates.waiting_for_button_decision, F.data.in_(["add_button", "no_button"]))
async def handle_button_decision(callback: CallbackQuery, state: FSMContext):
    await safe_delete(callback.message)
    if callback.data == "add_button":
        await safe_answer(callback.message, "✏️ Введите текст кнопки (до 64 символов).")
        await state.set_state(BroadcastStates.waiting_for_button_text)
    else:
        keyboard = build_confirm_broadcast_keyboard()
        await safe_answer(callback.message, "📤 Подтвердите рассылку.", reply_markup=keyboard.as_markup())
        await state.set_state(BroadcastStates.confirm_broadcast)
    await callback.answer()
    await log_message(f"Решение о кнопке: {callback.data}, user_id={callback.from_user.id}")

# ---- Шаг 4: Текст кнопки ----
@dp.message(BroadcastStates.waiting_for_button_text, F.text)
async def handle_button_text(message: Message, state: FSMContext):
    text_content = getattr(message, "text", "")
    if not text_content or len(text_content) > 64:
        return await safe_answer(message, "⚠️ Некорректный текст кнопки. Попробуйте снова.")
    
    await state.update_data(button_text=text_content.strip())
    await safe_delete(message)
    await safe_answer(message, "🔗 Введите URL для кнопки (начиная с http:// или https://).")
    await state.set_state(BroadcastStates.waiting_for_button_url)

# ---- Шаг 5: URL кнопки ----
@dp.message(BroadcastStates.waiting_for_button_url, F.text)
async def handle_button_url(message, state: FSMContext):
    url = getattr(message, "text", "")
    if not url or not url.startswith(("http://", "https://")):
        return await safe_answer(message, "⚠️ URL должен начинаться с http:// или https://")
    await state.update_data(button_url=url.strip())
    await safe_delete(message)

    keyboard = build_confirm_broadcast_keyboard()
    await safe_answer(message, "📤 Подтвердите рассылку.", reply_markup=keyboard.as_markup())
    await state.set_state(BroadcastStates.confirm_broadcast)

# ---- Шаг 6: Отправка рассылки ----
@dp.callback_query(BroadcastStates.confirm_broadcast, F.data.in_(["start_broadcast", "cancel_broadcast"]))
async def handle_broadcast_confirmation(callback: CallbackQuery, state: FSMContext):
    await safe_delete(callback.message)

    if callback.data == "cancel_broadcast":
        await state.clear()
        return await safe_answer(callback.message, "🚫 Рассылка отменена.")

    data = await state.get_data()
    content = data.get("content", {})
    button_text = data.get("button_text")
    button_url = data.get("button_url")

    keyboard = None
    if button_text and button_url:
        builder = InlineKeyboardBuilder()
        builder.row(InlineKeyboardButton(text=button_text, url=button_url))
        keyboard = builder.as_markup()

    user_ids = await get_all_user_ids()
    if not user_ids:
        await state.clear()
        return await safe_answer(callback.message, "⚠️ Нет пользователей для рассылки.")

    success_count = 0
    failed_count = 0
    for user_id in user_ids:
        try:
            if content.get("type") == "text":
                await bot.send_message(user_id, content.get("text", ""), parse_mode='HTML', reply_markup=keyboard)
            elif content.get("type") == "photo":
                await bot.send_photo(user_id, content.get("file_id"), caption=content.get("text", ""), parse_mode='HTML', reply_markup=keyboard)
            elif content.get("type") == "video":
                await bot.send_video(user_id, content.get("file_id"), caption=content.get("text", ""), parse_mode='HTML', reply_markup=keyboard)
            success_count += 1
            await log_message(f"✅ Отправлено пользователю {user_id}")
            await asyncio.sleep(0.1)
        except Exception as e:
            failed_count += 1
            await log_message(f"❌ Ошибка отправки пользователю {user_id}: {e}")

    report = f"📬 <b>Рассылка завершена</b>\n\n✅ Успешно: {success_count}\n❌ Не отправлено: {failed_count}"
    await safe_answer(callback.message, report, parse_mode='HTML')
    await state.clear()
    await log_message(f"Рассылка завершена: успех={success_count}, неудачи={failed_count}")

# ---- Получение всех пользователей ----
async def get_all_user_ids() -> list[int]:
    with connection_context() as (conn, cur):
        cur.execute("SELECT telegram_id FROM users")
        rows = cur.fetchall()
    ids = [int(row[0]) for row in rows]
    await log_message(f"Найдено {len(ids)} пользователей для рассылки")
    return ids

# ===============================
# добавление предмета ОБШ
# ===============================
# Обработка нажатия на кнопку "Добавить предмет в общ"
@router.callback_query(F.data == "add_item_global")
async def start_add_item_process(callback: CallbackQuery, state: FSMContext):
    await safe_delete(callback.message)
    await safe_answer(callback.message, "✏️ Введите название предмета (макс. 64 символа).")
    await state.set_state(AddItemStates.waiting_for_name)
    await log_message(f"Запущен процесс добавления предмета, user_id={callback.from_user.id}")
    await callback.answer()

@dp.message(AddItemStates.waiting_for_name, F.text)
async def add_item_name(message: Message, state: FSMContext):
    name: str = (message.text or "").strip()
    if not name or len(name) > 64:
        return await safe_answer(message, "⚠️ Некорректное название. Попробуйте снова (макс. 64 символа).")

    # Проверяем уникальность
    with connection_context() as (conn, cur):
        cur.execute("SELECT id FROM items WHERE name=%s", (name,))
        if cur.fetchone():
            return await safe_answer(message, "⚠️ Предмет с таким названием уже существует. Введите другое название.")

    await state.update_data(name=name)
    await safe_delete(message)
    await safe_answer(message, "✏️ Введите описание предмета (можно оставить пустым).")
    await state.set_state(AddItemStates.waiting_for_description)
    await log_message(f"Начато добавление предмета: {name}, user_id={message.from_user.id}")

@dp.message(AddItemStates.waiting_for_description, F.text)
async def add_item_description(message: Message, state: FSMContext):
    description: str = (message.text or "").strip()
    await state.update_data(description=description)
    await safe_delete(message)
    await safe_answer(message, "📷 Отправьте изображение предмета (.png или .jpg)")
    await state.set_state(AddItemStates.waiting_for_image)
    await log_message(f"Добавлено описание предмета: {description}, user_id={message.from_user.id}")

UPLOAD_FOLDER = os.path.join("frontend", "static", "items")
os.makedirs(UPLOAD_FOLDER, exist_ok=True)

@dp.message(AddItemStates.waiting_for_image, F.content_type.in_({"photo", "document"}))
async def add_item_image(message: Message, state: FSMContext):
    if message.photo:
        photo: PhotoSize = message.photo[-1]
        filename = f"{photo.file_id}.jpg"
        file_id = photo.file_id
    elif message.document:
        doc: Document = message.document
        if not doc.file_name:
            return await safe_answer(message, "⚠️ Невозможно определить имя файла.")
        ext = os.path.splitext(doc.file_name)[1].lower()
        if ext not in [".png", ".jpg", ".jpeg"]:
            return await safe_answer(message, "⚠️ Файл должен быть .png или .jpg")
        filename = doc.file_name
        file_id = doc.file_id
    else:
        return await safe_answer(message, "⚠️ Не удалось получить файл. Попробуйте снова.")

    file_path = os.path.join(UPLOAD_FOLDER, filename)

    try:
        file = await bot.get_file(file_id)
        await bot.download_file(file.file_path, destination=file_path)
    except Exception as e:
        return await safe_answer(message, f"⚠️ Ошибка при загрузке файла: {str(e)}")

    # ------------------- Путь для базы с прямыми слешами -------------------
    db_path = f"items/{filename}"

    # ------------------- Вставка в базу -------------------
    data = await state.get_data()
    name: str = data.get("name", "Без имени").strip()
    description: str = data.get("description", "").strip()

    try:
        with connection_context() as (conn, cur):
            cur.execute(
                "INSERT INTO items (name, description, image_path) VALUES (%s, %s, %s)",
                (name, description, db_path)
            )
            cur.execute("SELECT LAST_INSERT_ID()")
            item_id = cur.fetchone()[0]
            conn.commit()
    except Exception as e:
        return await safe_answer(message, f"⚠️ Ошибка при добавлении в базу: {str(e)}")

    await safe_delete(message)
    await safe_answer(
        message,
        f"✅ Предмет успешно добавлен!\n\n"
        f"ID: {item_id}\n"
        f"Название: {name}\n"
        f"Описание: {description}\n"
        f"Изображение: {db_path}"
    )
    await state.clear()
    await log_message(f"Предмет добавлен: ID={item_id}, name={name}, user_id={message.from_user.id}")


# ===============================
# добавление предмета РУЛЕТКА
# ===============================
# Словарь перевода roulette_slug
SLUG_TRANSLATE = {
    "free": "Бесплатная рулетка",
    "budget": "Бюджетная",
    "economy": "Эконом",
    "available": "Доступная"
}
@dp.callback_query(F.data == "add_item_roulette")
async def start_add_roulette_item(callback: CallbackQuery, state: FSMContext):
    await safe_answer(callback.message, "Введите ID предмета из общей базы:")
    await state.set_state(AddRouletteItemStates.waiting_for_item_id)

@dp.message(AddRouletteItemStates.waiting_for_item_id)
async def input_item_id(message: Message, state: FSMContext):
    try:
        item_id = int(message.text.strip())
    except ValueError:
        return await safe_answer(message, "⚠️ ID должен быть числом.")

    # Проверяем наличие предмета
    with connection_context() as (conn, cur):
        cur.execute("SELECT name FROM items WHERE id=%s", (item_id,))
        row = cur.fetchone()
        if not row:
            return await safe_answer(message, "⚠️ Предмет с таким ID не найден.")

    await state.update_data(item_id=item_id, item_name=row[0])
    await safe_answer(message, "Выберите рулетку (free, budget, economy, available):")
    await state.set_state(AddRouletteItemStates.waiting_for_roulette_slug)

@dp.message(AddRouletteItemStates.waiting_for_roulette_slug)
async def input_roulette_slug(message: Message, state: FSMContext):
    slug = message.text.strip().lower()
    if slug not in SLUG_TRANSLATE:
        return await safe_answer(message, "⚠️ Неверная рулетка. Выберите: free, budget, economy, available")
    await state.update_data(roulette_slug=slug)
    await safe_answer(message, "Введите шанс выпадения (например, 0.01 или 60):")
    await state.set_state(AddRouletteItemStates.waiting_for_weight)

@dp.message(AddRouletteItemStates.waiting_for_weight)
async def input_weight(message: Message, state: FSMContext):
    try:
        weight = float(message.text.strip())
    except ValueError:
        return await safe_answer(message, "⚠️ Вес должен быть числом (например, 0.01)")

    data = await state.get_data()
    item_id = data["item_id"]
    item_name = data["item_name"]
    roulette_slug = data["roulette_slug"]

    # Вставляем в базу
    try:
        with connection_context() as (conn, cur):
            cur.execute(
                "INSERT INTO roulette_items (roulette_slug, item_id, weight) VALUES (%s, %s, %s)",
                (roulette_slug, item_id, weight)
            )
            conn.commit()
    except Exception as e:
        return await safe_answer(message, f"⚠️ Ошибка при добавлении в рулетку: {str(e)}")

    await safe_answer(
        message,
        f"✅ Предмет добавлен в рулетку!\n\n"
        f"Предмет: {item_name}\n"
        f"Рулетка: {SLUG_TRANSLATE[roulette_slug]} ({roulette_slug})\n"
        f"Шанс выпадения: {weight}"
    )
    await state.clear()

# ===============================
# Добавить задание
# ===============================
@router.callback_query(F.data == "add_worc")
async def start_add_task(callback: CallbackQuery, state: FSMContext):
    await callback.message.edit_text("✏️ Введите название задания (макс. 255 символов):")
    await state.set_state(AddTaskStates.waiting_for_title)


# =========================================
# Ввод названия задания
# =========================================
@router.message(AddTaskStates.waiting_for_title)
async def input_task_title(message: Message, state: FSMContext):
    title = message.text.strip()
    if not title or len(title) > 255:
        return await message.answer("⚠️ Название не может быть пустым и не должно превышать 255 символов")
    await state.update_data(title=title)
    await message.answer("Выберите тип награды: stars или tickets")
    await state.set_state(AddTaskStates.waiting_for_reward_type)


# =========================================
# Ввод типа награды
# =========================================
@router.message(AddTaskStates.waiting_for_reward_type)
async def input_reward_type(message: Message, state: FSMContext):
    reward_type = message.text.strip().lower()
    if reward_type not in ["stars", "tickets"]:
        return await message.answer("⚠️ Тип награды должен быть 'stars' или 'tickets'")
    await state.update_data(reward_type=reward_type)
    await message.answer("Введите количество награды:")
    await state.set_state(AddTaskStates.waiting_for_reward_amount)


# =========================================
# Ввод количества награды
# =========================================
@router.message(AddTaskStates.waiting_for_reward_amount)
async def input_reward_amount(message: Message, state: FSMContext):
    try:
        reward_amount = int(message.text.strip())
        if reward_amount < 0:
            raise ValueError
    except ValueError:
        return await message.answer("⚠️ Введите корректное число для награды")
    await state.update_data(reward_amount=reward_amount)
    await message.answer("Введите максимальное количество выполнений:")
    await state.set_state(AddTaskStates.waiting_for_max_completions)


# =========================================
# Ввод максимального количества выполнений
# =========================================
@router.message(AddTaskStates.waiting_for_max_completions)
async def input_max_completions(message: Message, state: FSMContext):
    try:
        max_completions = int(message.text.strip())
        if max_completions < 1:
            raise ValueError
    except ValueError:
        return await message.answer("⚠️ Введите число больше 0")
    await state.update_data(max_completions=max_completions)
    await message.answer("Введите ссылку на канал/чат (например https://t.me/your_channel):")
    await state.set_state(AddTaskStates.waiting_for_channel)


# =========================================
# Ввод ссылки на канал и сохранение задания
# =========================================
@router.message(AddTaskStates.waiting_for_channel)
async def input_channel(message: Message, state: FSMContext):
    channel = message.text.strip()
    if not (channel.startswith("https://") or channel.startswith("http://") or channel.startswith("t.me")):
        return await message.answer("⚠️ Неверная ссылка. Используйте https://, http:// или t.me")
    
    data = await state.get_data()
    title = data["title"]
    reward_type = data["reward_type"]
    reward_amount = data["reward_amount"]
    max_completions = data["max_completions"]

    try:
        with connection_context() as (conn, cur):
            cur.execute(
                "INSERT INTO tasks (title, reward_type, reward_amount, max_completions, channel) VALUES (%s, %s, %s, %s, %s)",
                (title, reward_type, reward_amount, max_completions, channel)
            )
            task_id = cur.lastrowid
            conn.commit()
        await log_message(f"Создано задание: id={task_id}, title={title}, reward={reward_amount} {reward_type}, max={max_completions}, channel={channel}")

        # Красивый HTML для пользователя
        html_content = (
            f"<b>✅ Задание создано!</b>\n"
            f"<b>ID:</b> {task_id}\n"
            f"<b>Название:</b> {title}\n"
            f"<b>Награда:</b> {reward_amount} {reward_type}\n"
            f"<b>Максимум выполнений:</b> {max_completions}\n"
            f"<b>Канал/чат:</b> {channel}"
        )

        await message.answer(html_content, parse_mode="HTML")
        await state.clear()

    except Exception as e:
        await log_message(f"Ошибка при добавлении задания: {e}")
        await message.answer("⚠️ Ошибка при создании задания, попробуйте позже.")
        await state.clear()


def send_admin_notification(admin_id: int, user: dict, item: dict):
    text = (
        f"👤 Пользователь @{user['username']} (id: {user['telegram_id']}) "
        f"запросил вывод подарка: {item['name']}"
    )
    keyboard = {
        "inline_keyboard": [
            [
                {"text": "✅ Принять", "callback_data": f"approve_{user['telegram_id']}_{item['id']}"},
                {"text": "❌ Отклонить", "callback_data": f"reject_{user['telegram_id']}_{item['id']}"}
            ]
        ]
    }
    requests.post(f"{TELEGRAM_API_URL}/sendMessage", json={
        "chat_id": admin_id,
        "text": text,
        "reply_markup": keyboard
    })



@router.callback_query(lambda c: c.data and (c.data.startswith("approve_") or c.data.startswith("reject_")))
async def handle_approve_reject(callback: types.CallbackQuery):
    data = callback.data  # пример: "approve_123456789_5" или "reject_123456789_5"
    callback_id = callback.id
    admin_telegram_id = callback.from_user.id

    # Парсим данные
    try:
        action, user_tg_str, item_id_str = data.split("_", 2)
        user_telegram = int(user_tg_str)
        item_id = int(item_id_str)
    except Exception:
        await callback.answer("Неверный формат команды", show_alert=True)
        return

    # Проверка прав администратора
    with connection_context() as (conn, cur):
        cur.execute("SELECT is_admin FROM users WHERE telegram_id = %s LIMIT 1", (admin_telegram_id,))
        r = cur.fetchone()
        if not r or not r[0]:
            await callback.answer("У вас нет прав администратора", show_alert=True)
            return

    # Получим имя предмета для сообщений (необязательно, но удобно)
    with connection_context() as (conn, cur):
        cur.execute("SELECT name FROM items WHERE id = %s", (item_id,))
        row = cur.fetchone()
        item_name = row[0] if row else f"#{item_id}"

    if action == "approve":
        # Оповещаем админа (убираем крутилку)
        await callback.answer("Заявка принята", show_alert=False)

        # опционально: редактируем сообщение администратора — убираем клавиатуру
        try:
            if callback.message:
                await callback.message.edit_reply_markup(reply_markup=None)
        except Exception:
            pass

        # Сообщаем пользователю, что заявка принята
        try:
            await bot.send_message(user_telegram, f"✅ Ваша заявка на вывод «{item_name}» принята администратором.")
        except Exception:
            # если не получилось отправить — просто логируем/игнорируем
            pass

    elif action == "reject":
        # Вернуть предмет в инвентарь (инкремент или вставка)
        with connection_context() as (conn, cur):
            cur.execute(
                "SELECT id, quantity FROM inventory WHERE telegram_id = %s AND item_id = %s",
                (user_telegram, item_id)
            )
            inv = cur.fetchone()
            if inv:
                inv_id, qty = inv
                cur.execute("UPDATE inventory SET quantity = %s WHERE id = %s", (qty + 1, inv_id))
            else:
                cur.execute(
                    "INSERT INTO inventory (telegram_id, item_id, quantity) VALUES (%s, %s, %s)",
                    (user_telegram, item_id, 1)
                )
            conn.commit()

        # Оповещаем админа
        await callback.answer("Заявка отклонена, предмет возвращён", show_alert=False)

        # Убираем клавиатуру у сообщения админу
        try:
            if callback.message:
                await callback.message.edit_reply_markup(reply_markup=None)
        except Exception:
            pass

        # Сообщаем пользователю
        try:
            await bot.send_message(user_telegram, f"❌ Ваша заявка на вывод «{item_name}» отклонена. Предмет возвращён в инвентарь.")
        except Exception:
            pass

    else:
        await callback.answer("Неизвестное действие", show_alert=True)
        return








def process_db_operation(
    telegram_id: int,
    action: str,
    delta_stars: int,
    withdraw_id: int  # Сделал required, без Optional
) -> Dict[str, Any]:
    """
    Возвращает словарь с ключом 'error' при ошибке, иначе user_text/admin_text и дополнительные поля.
    Теперь withdraw_id обязателен для обновления заявки (защита от дублей).
    """
    try:
        with connection_context() as (conn, cur):
            # Блокируем строку пользователя и заявку для конкурентной обработки

            cur.execute(
                "SELECT pending_stars FROM users WHERE telegram_id = %s",
                (telegram_id,)
            )
            row = cur.fetchone()
            if not row:
                return {"error": "Пользователь не найден!"}

            pending_stars = row[0]
            if pending_stars < delta_stars:
                return {"error": "Недостаточно звёзд в обработке!"}

            # Проверяем заявку: статус pending и amount совпадает (валидация)
            cur.execute(
            "SELECT status, amount FROM withdraw_requests WHERE id = %s AND telegram_id = %s",
            (withdraw_id, telegram_id)
            )
            wrow = cur.fetchone()
            if not wrow:
                return {"error": "Заявка не найдена."}
            status, db_amount = wrow
            if status != "pending":
                return {"error": f"Заявка уже обработана (status={status})."}
            if db_amount != delta_stars:
                return {"error": "Сумма в заявке не совпадает (возможна подделка или ошибка)."}

            # Логика для reject и approve
            if action == "reject_withdraw":
                new_pending = pending_stars - delta_stars

                # Обновляем pending и stars в одном запросе (возврат на баланс)
                cur.execute(
                    """
                    UPDATE users
                    SET pending_stars = %s,
                        balance_stars = balance_stars + %s
                    WHERE telegram_id = %s
                    """,
                    (new_pending, delta_stars, telegram_id)
                )

                # Помечаем заявку как rejected
                cur.execute(
                    """
                    UPDATE withdraw_requests
                    SET status = %s, processed_at = NOW()
                    WHERE id = %s AND telegram_id = %s AND status = 'pending'
                    """,
                    ("rejected", withdraw_id, telegram_id)
                )

                if cur.rowcount == 0:
                    conn.rollback()
                    return {"error": "Не удалось пометить заявку как обработанную."}

                conn.commit()

                return {
                    "user_text": f"❌ Запрос на вывод {delta_stars} звёзд отклонён.\nСумма {delta_stars} возвращена на ваш баланс звёзд.",
                    "admin_text": f"✅ Запрос на вывод {delta_stars} звёзд для (ID: {telegram_id}) отклонён. Сумма возвращена на баланс.",
                    "new_pending": new_pending,
                    "withdraw_id": withdraw_id
                }




            elif action == "approve_withdraw":
                new_pending = pending_stars - delta_stars
                if new_pending < 0:
                    return {"error": "Неверная операция: pending стал отрицательным."}

                # Обновляем pending
                cur.execute(
                    "UPDATE users SET pending_stars = %s WHERE telegram_id = %s",
                    (new_pending, telegram_id)
                )

                # Помечаем заявку как approved
                cur.execute(
                    "UPDATE withdraw_requests SET status = %s, processed_at = NOW() WHERE id = %s AND telegram_id = %s",
                    ("approved", withdraw_id, telegram_id)
                )
                if cur.rowcount == 0:
                    conn.rollback()
                    return {"error": "Не удалось пометить заявку как обработанную."}


                conn.commit()

                return {
                    "user_text": f"✅ Запрос на вывод {delta_stars} звёзд принят.\nСумма выведена из обработки.",
                    "admin_text": f"✅ Запрос на вывод {delta_stars} звёзд для (ID: {telegram_id}) принят.",
                    "new_pending": new_pending,
                    "withdraw_id": withdraw_id
                }

            else:
                return {"error": "Неизвестное действие!"}

    except Exception as e:
        print("[ERROR] process_db_operation exception:", e)
        traceback.print_exc()
        return {"error": "Произошла ошибка при обработке запроса!"}

@router.callback_query(lambda c: c.data and c.data.startswith(('approve_withdraw', 'reject_withdraw')))
async def process_callback_withdraw(callback_query: CallbackQuery):
    """Обработка нажатий на инлайн-кнопки"""
    try:
        callback_data = (callback_query.data or '').split(':')
        if len(callback_data) != 4:
            raise ValueError("Неверный формат callback_data")

        action = callback_data[0]
        telegram_id = int(callback_data[1])
        amount = int(callback_data[2])
        withdraw_id = int(callback_data[3])

        # Выполняем операцию
        loop = asyncio.get_event_loop()
        result = await loop.run_in_executor(None, process_db_operation, telegram_id, action, amount, withdraw_id)

        if "error" in result:
            await bot.answer_callback_query(callback_query.id, text=result["error"])
            return

        if callback_query.message is None:
            print("[ERROR] callback_query.message is None")
            return

        # Оповещение пользователя и админа
        await bot.send_message(telegram_id, result["user_text"])
        await bot.send_message(callback_query.message.chat.id, result["admin_text"])

        # Удаляем кнопки
        await bot.edit_message_reply_markup(
            chat_id=callback_query.message.chat.id,
            message_id=callback_query.message.message_id,
            reply_markup=None
        )

    except Exception as e:
        print("[ERROR] process_callback_withdraw:", e)
        await bot.answer_callback_query(callback_query.id, text="Ошибка обработки запроса")

@dp.pre_checkout_query()
async def precheck(event: PreCheckoutQuery) -> None:
    await event.answer(True)

@dp.message(F.successful_payment)
async def successful_payment(message: Message) -> None:
    try:
        # --- проверка отправителя ---
        if not message.from_user:
            await message.answer("❌ Ошибка: не удалось определить отправителя.")
            return
        telegram_id = message.from_user.id
        username = message.from_user.username or "unknown"

        # --- проверка оплаты ---
        payment = message.successful_payment
        if not payment:
            await message.answer("❌ Ошибка: данные об оплате не найдены.")
            return

        payload = payment.invoice_payload
        if not payload:
            await message.answer("❌ Ошибка: не найден payload платежа.")
            return

        amount = payment.total_amount
        if not isinstance(amount, int) or amount <= 0:
            await message.answer("❌ Ошибка: некорректная сумма платежа.")
            return

        # ⚠️ Telegram Payments передаёт в минимальных единицах
        stars = amount
 

        # --- 1. Отмечаем донат как оплаченный ---
        try:
            await mark_donation_paid(payload)
        except Exception as e:
            await message.answer("⚠️ Оплата прошла, но возникла ошибка при фиксации доната. Свяжитесь с поддержкой.")
            print(f"[mark_donation_paid ERROR] {e}")
            return

        # --- 2. Обновляем баланс через API ---
        try:
            async with httpx.AsyncClient() as client:
                resp = await client.post(
                    f"{API_URL}/users/{telegram_id}/change_balances",
                    json={"delta_stars": stars, "delta_tickets": 0},
                    timeout=10.0
                )
        except Exception as e:
            await message.answer("⚠️ Оплата прошла, но не удалось подключиться к серверу для обновления баланса.")
            print(f"[HTTPX ERROR] {e}")
            return

        if resp.status_code != 200:
            await message.answer("⚠️ Оплата прошла, но баланс не обновлён. Напиши в поддержку.")
            print(f"[API ERROR] {resp.status_code} {resp.text}")
            return

        # --- 3. Успешный ответ пользователю ---
        await message.answer(
            f"✅ Спасибо за донат, {username}!\nНа твой баланс зачислено {stars} ⭐"
        )

    except Exception as e:
        # Ловим любые неожиданные ошибки
        await message.answer("❌ Непредвиденная ошибка при обработке платежа.")
        print(f"[UNHANDLED ERROR] {e}")

async def mark_donation_paid(payload: str):
    query = """
        UPDATE donations
        SET status = 'paid'
        WHERE invoice_payload = %s
    """
    with connection_context() as (conn, cur):
        cur.execute(query, (payload,))
        conn.commit()

def run_migrations():
    connection = mysql.connector.connect(
        host="localhost",
        user="root",
        password=password_casino
    )
    cursor = connection.cursor()

    with open('backend/app/database/migrations.sql', 'r', encoding='utf-8') as f:
        sql_commands = f.read().split(";")

    for command in sql_commands:
        if command.strip():  # Пропускаем пустые строки
            cursor.execute(command)

    connection.commit()
    cursor.close()
    connection.close()

async def main():
    await log_message("Запуск бота...")
    try:
        run_migrations()
        await log_message("Миграции успешно выполнены.")

        while True:
            try:
                await log_message("Start polling")
                await dp.start_polling(bot)
                break  # Успешный запуск — выходим
            except TelegramNetworkError as e:
                await log_message(f"Сетевая ошибка Telegram: {e}. Повторная попытка через 5 секунд...")
                await asyncio.sleep(5)
    except (KeyboardInterrupt, SystemExit):
        await log_message("Получен сигнал завершения, закрываем пул соединений...")
    except Exception as e:
        await log_message(f"Ошибка при запуске бота: {e}")
    finally:
        await close_connection_pool()
        await log_message("Пул соединений успешно закрыт")

if __name__ == "__main__":
    asyncio.run(main())