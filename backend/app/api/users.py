from backend.app.database.connection import connection_context
from backend.app.models.valida import (
    SpinPlay,
    BalanceUpdate,
    BalanceDelta,
    PromoRequest,
    WithdrawRequest,
    SellGiftRequest,
    OutGiftRequest,
)
from backend.logg import log_message

from dotenv import load_dotenv
from fastapi import APIRouter, HTTPException, WebSocket, WebSocketDisconnect, Request
from fastapi.responses import JSONResponse

from functools import wraps
from mysql.connector import Error

import asyncio
import aiohttp
import httpx
import json
import os
import random
import time
import uuid
import datetime

from typing import Any, Optional

from backend.bot import bot,send_admin_notification
from aiogram.methods import CreateInvoiceLink
from aiogram.types import LabeledPrice
from aiogram import F


# Загружаем токен из .env
load_dotenv()
BOT_TOKEN = os.getenv("BOT_TOKEN")


# Инициализируем роутер
router = APIRouter()


# Хранилище активных веб-сокет соединений (по telegram_id)
websocket_connections: dict[Any, Any] = {}

# Хранилище активных соединений для истории спинов
history_spin_connections: dict[int, WebSocket] = {}



# ------------------------- USERS -----------------------------------
@router.get("/users/roulettes", tags=["Рулетки"], summary="Главная страница казино")
async def get_roulette_data(telegram_id: int):
    try:
        with connection_context() as (conn, cur):
            cur.execute("SELECT username FROM mandatory_subscriptions")
            channels = [{"username": row[0]} for row in cur.fetchall()]

        user_data_task = asyncio.create_task(get_user_data(telegram_id))
        check_sub_task = asyncio.create_task(check_user_subscription(telegram_id, channels))


        user_data = await user_data_task
        is_subscribed = await check_sub_task


        photo_file_id = user_data.get("photo_file_id") or None
        if photo_file_id:
            photo_url = await get_user_avatar_url(photo_file_id)
        else:
            photo_url = "/static/image/default-avatar.png"

        # 6) Формируем ответ
        data = {
            "photo_url": photo_url,
            "balance_stars": user_data["balance_stars"],
            "balance_tickets": user_data["balance_tickets"],
            "first_name": user_data["first_name"],
            "username": user_data["username"],
            "signed": is_subscribed,
            "channels": channels if not is_subscribed else []
        }
        return data

    except HTTPException:
        raise
    except Exception as e:
        await log_message(f"Ошибка при обработке /users/roulettes для {telegram_id}: {str(e)}")
        raise HTTPException(status_code=500, detail="Внутренняя ошибка сервера")

@router.get("/users/friends", tags=["Друзья"], summary="Страница друзей")
async def get_friends_data(telegram_id: int):
    try:

        with connection_context() as (conn, cur):
            cur.execute("SELECT username FROM mandatory_subscriptions")
            channels = [{"username": row[0]} for row in cur.fetchall()]

        user_data_task = asyncio.create_task(get_user_data(telegram_id))
        check_sub_task = asyncio.create_task(check_user_subscription(telegram_id, channels))

        user_data = await user_data_task
        is_subscribed = await check_sub_task


        photo_file_id = user_data.get("photo_file_id") or None

        if photo_file_id:
            photo_url = await get_user_avatar_url(photo_file_id)
        else:
            photo_url = None

        if not photo_url:
            photo_url = "/static/image/default-avatar.png"


        # 5) Формируем ответ
        data = {
            "photo_url": photo_url,
            "balance_stars": user_data["balance_stars"],
            "balance_tickets": user_data["balance_tickets"],
            "first_name": user_data["first_name"],
            "username": user_data["username"],
            "signed": is_subscribed,
            "channels": channels if not is_subscribed else []
        }


        return data

    except HTTPException:
        raise
    except Exception as e:
        await log_message(f"Ошибка при обработке /users/friends для {telegram_id}: {str(e)}")
        raise HTTPException(status_code=500, detail="Внутренняя ошибка сервера")
    
@router.get("/users/friends/invite", tags=["Друзья"], summary="Кнопка пригласить друзей", description="Выдаёт реферальную ссылку пользователя")
async def invite_friends(telegram_id: int):
    try:
        with connection_context() as (conn, cur):
            # Проверяем, существует ли пользователь
            cur.execute("SELECT id FROM users WHERE telegram_id = %s", (telegram_id,))
            if not cur.fetchone():
                await log_message(f"Попытка получить ссылку для несуществующего пользователя {telegram_id}")
                raise HTTPException(status_code=404, detail="Пользователь не найден")

        invite_link = f"https://t.me/GiftsTrustBot?start={telegram_id}"
        await log_message(f"Выдана реферальная ссылка для пользователя {telegram_id}: {invite_link}")
        return {"invite_link": invite_link}
    except HTTPException:
        raise
    except Exception as e:
        await log_message(f"Ошибка при генерации ссылки для {telegram_id}: {e}")
        raise HTTPException(status_code=500, detail="Ошибка сервера при генерации ссылки")

@router.post("/users/{telegram_id}/update_balances", tags=["Users"], summary="Обновить балансы пользователя", description="Обновляет баланс звёзд и билетов у пользователя и рассылает обновления через WebSocket")
async def update_balances(telegram_id: int, balances: BalanceUpdate):
    try:
        with connection_context() as (conn, cur):
            cur.execute("SELECT balance_stars, balance_tickets FROM users WHERE telegram_id = %s", (telegram_id,))
            row = cur.fetchone()
            if not row:
                await log_message(f"Попытка обновить баланс для несуществующего пользователя {telegram_id}")
                raise HTTPException(status_code=404, detail="Пользователь не найден")

            current_stars, current_tickets = row
            new_stars = balances.balance_stars if balances.balance_stars is not None else current_stars
            new_tickets = balances.balance_tickets if balances.balance_tickets is not None else current_tickets

            cur.execute(
                "UPDATE users SET balance_stars = %s, balance_tickets = %s WHERE telegram_id = %s",
                (new_stars, new_tickets, telegram_id)
            )
            conn.commit()

        await broadcast_balance_update(telegram_id, new_stars, new_tickets)
        await log_message(f"Балансы для {telegram_id} обновлены: stars={new_stars}, tickets={new_tickets}")
        return {"telegram_id": telegram_id, "balance_stars": new_stars, "balance_tickets": new_tickets}
    except HTTPException:
        raise
    except Exception as e:
        await log_message(f"Ошибка при обновлении балансов для {telegram_id}: {e}")
        raise HTTPException(status_code=500, detail="Ошибка при обновлении балансов")

@router.post("/users/{telegram_id}/change_balances", tags=["Users"], summary="Изменить балансы пользователя (дельта)")
async def change_balances(telegram_id: int, delta: BalanceDelta):
    try:
        with connection_context() as (conn, cur):
            cur.execute("SELECT balance_stars, balance_tickets FROM users WHERE telegram_id = %s", (telegram_id,))
            row = cur.fetchone()
            if not row:
                raise HTTPException(status_code=404, detail="Пользователь не найден")
            current_stars, current_tickets = row

            new_stars = current_stars + (delta.delta_stars or 0)
            new_tickets = current_tickets + (delta.delta_tickets or 0)

            if new_stars < 0 or new_tickets < 0:
                raise HTTPException(status_code=400, detail="Недостаточно средств")

            cur.execute(
                "UPDATE users SET balance_stars = %s, balance_tickets = %s WHERE telegram_id = %s",
                (new_stars, new_tickets, telegram_id)
            )
            conn.commit()

        await broadcast_balance_update(telegram_id, new_stars, new_tickets)
        return {"telegram_id": telegram_id, "balance_stars": new_stars, "balance_tickets": new_tickets}
    except HTTPException:
        raise
    except Exception as e:
        await log_message(f"Ошибка при изменении балансов для {telegram_id}: {e}")
        raise HTTPException(status_code=500, detail="Ошибка при изменении балансов")

# ------------------------- Вывод -----------------------------------

@router.post("/output_stars", tags=["Вывод"], summary="Запрос на вывод звёзд")
async def output_stars(request: WithdrawRequest):
    telegram_id = request.telegram_id
    delta_stars = request.delta_stars

    # 1) Проверки пользователя и баланса
    with connection_context() as (conn, cur):
        cur.execute(
            "SELECT username, balance_stars FROM users WHERE telegram_id = %s",
            (telegram_id,)
        )
        row = cur.fetchone()
        if not row:
            raise HTTPException(status_code=404, detail="Пользователь не найден")
        username, balance_stars = row

        if balance_stars < delta_stars:
            raise HTTPException(status_code=400, detail="Недостаточно звёзд для вывода")

    # 2) Списываем с основного баланса (через существующий эндпоинт change_balances)
    try:
        await change_balances(telegram_id, BalanceDelta(delta_stars=-delta_stars))
    except HTTPException:
        # пробрасываем 4xx/5xx из change_balances как есть
        raise
    except Exception as e:
        await log_message(f"Ошибка списания при выводе {telegram_id}: {e}")
        raise HTTPException(status_code=500, detail="Не удалось списать звёзды с баланса")

    # 3) Одной транзакцией: +pending и INSERT заявки
    try:
        with connection_context() as (conn, cur):
            # увеличиваем pending_stars
            cur.execute(
                "UPDATE users SET pending_stars = pending_stars + %s WHERE telegram_id = %s",
                (delta_stars, telegram_id)
            )

            # создаём заявку В ПРАВИЛЬНУЮ таблицу: withdraw_requests
            cur.execute(
                """
                INSERT INTO withdraw_requests (telegram_id, amount, status)
                VALUES (%s, %s, 'pending')
                """,
                (telegram_id, delta_stars)
            )
            withdraw_id = cur.lastrowid  # MySQL way
            conn.commit()
    except Exception as e:
        # если тут упали — откатываем pending и пробуем вернуть деньги на баланс
        try:
            await change_balances(telegram_id, BalanceDelta(delta_stars=delta_stars))
        except Exception as ee:
            await log_message(f"CRITICAL: откат баланса не удался для {telegram_id}: {ee}")
        await log_message(f"Ошибка создания заявки на вывод для {telegram_id}: {e}")
        raise HTTPException(status_code=500, detail="Ошибка при создании заявки на вывод")

    # 4) Уведомление админов (не ломаем ответ пользователю, если админов нет/ошибка отправки)
    try:
        with connection_context() as (conn, cur):
            cur.execute("SELECT telegram_id FROM users WHERE is_admin = TRUE")
            admins = [r[0] for r in cur.fetchall()]

        if admins:
            # хорошо бы передать и withdraw_id
            await notify_admins_about_withdrawal(admins, username, telegram_id, delta_stars, withdraw_id=withdraw_id)
        else:
            await log_message("Нет админов для обработки вывода")
    except Exception as e:
        await log_message(f"Не удалось уведомить админов о выводе #{withdraw_id}: {e}")
        # НЕ падаем 500 — заявка уже создана, pending обновлён.

    return {
        "message": "Запрос на вывод принят и отправлен админам",
        "delta_stars": delta_stars,
        "withdraw_id": withdraw_id
    }

async def notify_admins_about_withdrawal(admin_ids, username, telegram_id, amount, withdraw_id):
    """Отправляет сообщение админам о запросе вывода"""
    text = (
        f"💸 Запрос на вывод звёзд\n\n"
        f"👤 Пользователь: @{username if username else 'Без username'}\n"
        f"🆔 ID: {telegram_id}\n"
        f"⭐ Сумма: {amount}\n"
        f"📌 ID заявки: {withdraw_id}\n\n"
        f"Что делаем?"
    )

    # inline кнопки с привязкой к withdraw_id
    reply_markup = {
        "inline_keyboard": [
            [
                {"text": "✅ Вывел", "callback_data": f"approve_withdraw:{telegram_id}:{amount}:{withdraw_id}"},
                {"text": "❌ Отказать", "callback_data": f"reject_withdraw:{telegram_id}:{amount}:{withdraw_id}"}
            ]
        ]
    }

    async with aiohttp.ClientSession() as session:
        for admin_id in admin_ids:
            url = f"https://api.telegram.org/bot{BOT_TOKEN}/sendMessage"
            payload = {
                "chat_id": admin_id,
                "text": text,
                "reply_markup": reply_markup
            }
            try:
                async with session.post(url, json=payload) as resp:
                    if resp.status != 200:
                        print(f"[ERROR] Не удалось отправить админу {admin_id}: {await resp.text()}")
            except Exception as e:
                print(f"[ERROR] notify_admins: {e}")

# ------------------------- Продажа подарков -----------------------------------

@router.post("/sell_gifts", tags=["Продажа подарков"], summary="Продажа подарков за звезды")
async def sell_gifts(payload: SellGiftRequest):
    try:
        if payload.stars_value <= 0:
            raise HTTPException(status_code=400, detail="Цена предмета должна быть положительной")

        with connection_context() as (conn, cur):
            # Проверяем, что юзер существует
            cur.execute("SELECT telegram_id FROM users WHERE telegram_id = %s", (payload.telegram_id,))
            user = cur.fetchone()
            if not user:
                raise HTTPException(status_code=404, detail="Пользователь не найден")

            # Проверяем наличие предмета
            cur.execute(
                "SELECT quantity FROM inventory WHERE telegram_id = %s AND item_id = %s",
                (payload.telegram_id, payload.item_id)
            )
            item = cur.fetchone()
            if not item:
                raise HTTPException(status_code=400, detail="У вас нет этого предмета")
            
            quantity = item[0]
            if quantity <= 0:
                raise HTTPException(status_code=400, detail="Количество предмета равно 0")

            # Уменьшаем количество
            new_quantity = quantity - 1
            if new_quantity > 0:
                cur.execute(
                    "UPDATE inventory SET quantity = %s WHERE telegram_id = %s AND item_id = %s",
                    (new_quantity, payload.telegram_id, payload.item_id)
                )
            else:
                # Если стало 0 — удаляем запись
                cur.execute(
                    "DELETE FROM inventory WHERE telegram_id = %s AND item_id = %s",
                    (payload.telegram_id, payload.item_id)
                )

            conn.commit()

        # Пополняем баланс через твой метод
        delta = BalanceDelta(delta_stars=payload.stars_value)
        result = await change_balances(payload.telegram_id, delta)

        return {
            "status": "success",
            "message": f"Вы продали {payload.item_name} за {payload.stars_value}⭐",
            "new_balance": result,
            "remaining_quantity": new_quantity
        }

    except HTTPException:
        raise
    except Exception as e:
        await log_message(f"[SELL_GIFT_ERROR] {e}")
        raise HTTPException(status_code=500, detail="Ошибка при продаже подарка")

@router.post("/out_gifts", tags=["Вывод подарков"], summary="Запрос на вывод подарка")
async def request_out_gift(data: OutGiftRequest):
    with connection_context() as (conn, cur):
        # 🔹 Проверка пользователя
        cur.execute("SELECT telegram_id, username FROM users WHERE telegram_id = %s", (data.telegram_id,))
        user = cur.fetchone()
        if not user:
            raise HTTPException(status_code=404, detail="Пользователь не найден")
        telegram_id, username = user

        # 🔹 Проверка предмета
        cur.execute("SELECT id, name FROM items WHERE id = %s", (data.item_id,))
        item = cur.fetchone()
        if not item:
            raise HTTPException(status_code=404, detail="Предмет не найден")
        item_id, item_name = item

        # 🔹 Проверка инвентаря
        cur.execute(
            "SELECT id, quantity FROM inventory WHERE telegram_id = %s AND item_id = %s",
            (data.telegram_id, data.item_id)
        )
        inventory_item = cur.fetchone()
        if not inventory_item:
            raise HTTPException(status_code=400, detail="У пользователя нет такого предмета")

        inv_id, quantity = inventory_item

        # 🔹 Списание или удаление
        if quantity > 1:
            cur.execute("UPDATE inventory SET quantity = quantity - 1 WHERE id = %s", (inv_id,))
        else:
            cur.execute("DELETE FROM inventory WHERE id = %s", (inv_id,))

        conn.commit()

        # 🔹 Ищем админа
        cur.execute("SELECT telegram_id FROM users WHERE is_admin = TRUE LIMIT 1")
        admin = cur.fetchone()
        if not admin:
            raise HTTPException(status_code=500, detail="Админ не найден")
        admin_id = admin[0]

    # 🚀 Уведомление админу
    user_data = {"telegram_id": telegram_id, "username": username}
    item_data = {"id": item_id, "name": item_name}
    send_admin_notification(admin_id, user_data, item_data)

    return {"status": "ok", "message": "Заявка на вывод отправлена админу"}















# ------------------------- Рулетка -----------------------------------

@router.get("/roulette/select", tags=["Рулетки"], summary="Выбор рулетки")
async def select_roulette(telegram_id: int, rouletteId: str):
    try:
        with connection_context() as (conn, cur):
            # Проверяем пользователя
            cur.execute("SELECT id FROM users WHERE telegram_id = %s", (telegram_id,))
            user = cur.fetchone()
            if user is None:
                await log_message(f"Попытка крутить рулетку несуществующим пользователем {telegram_id}")
                raise HTTPException(status_code=404, detail="Пользователь не найден")

            # Получаем рулетку
            cur.execute("""
                SELECT id, slug, name, currency, price 
                FROM roulette_types 
                WHERE slug = %s
            """, (rouletteId,))
            roulette = cur.fetchone()
            if roulette is None:
                await log_message(f"Попытка крутить несуществующую рулетку '{rouletteId}' пользователем {telegram_id}")
                raise HTTPException(status_code=404, detail="Рулетка не найдена")
            
            cur.execute("SELECT image_path FROM items")
            image_paths = [row[0] for row in cur.fetchall()]


            await log_message(f"Пользователь {telegram_id} выбил предмет {roulette[2]} из рулетки {rouletteId}")
            # Формируем данные рулетки
            roulette_data = {
                "id": roulette[0],
                "slug": roulette[1],
                "name": roulette[2],
                "currency": roulette[3],
                "price": roulette[4],
                "image_paths": image_paths  # Если нужно, можно добавить пути к изображениям предметов
            }

        return roulette_data

    except HTTPException:
        raise  # пробрасываем ошибку дальше, чтобы FastAPI отработал корректно

    except Exception as e:
        await log_message(f"Ошибка при выбор рулетки для пользователя {telegram_id}: {e}")
        raise HTTPException(status_code=500, detail="Внутренняя ошибка сервера")


@router.post("/roulette/play", tags=["Рулетки"], summary="Крутить рулетку")
async def play_roulette(telegram_id: int, rouletteId: str):
    with connection_context() as (conn, cur):
        # Проверяем пользователя
        cur.execute(
            "SELECT balance_stars, balance_tickets FROM users WHERE telegram_id = %s",
            (telegram_id,)
        )
        user = cur.fetchone()
        if not user:
            raise HTTPException(status_code=404, detail="Пользователь не найден")
        user_stars, user_tickets = user

        # Получаем рулетку
        cur.execute(
            "SELECT slug, currency, price FROM roulette_types WHERE slug = %s",
            (rouletteId,)
        )
        roulette = cur.fetchone()
        if not roulette:
            raise HTTPException(status_code=404, detail="Рулетка не найдена")
        slug, currency, price = roulette

    # Проверяем баланс
    if currency == "stars" and user_stars < price:
        raise HTTPException(status_code=400, detail="Недостаточно звёзд.")
    if currency == "tickets" and user_tickets < price:
        raise HTTPException(status_code=400, detail="Недостаточно билетов.")

    # Списываем стоимость
    delta = {
        "delta_stars": -price if currency == "stars" else None,
        "delta_tickets": -price if currency == "tickets" else None,
    }
    await change_balances(telegram_id, BalanceDelta(**delta))

    # Работаем с рулеткой
    with connection_context() as (conn, cur):
        # Получаем список предметов с весами
        cur.execute("""
            SELECT i.id, i.image_path, i.name, ri.weight
            FROM items i
            JOIN roulette_items ri ON ri.item_id = i.id
            WHERE ri.roulette_slug = %s
        """, (slug,))
        items = cur.fetchall()
        if not items:
            raise HTTPException(status_code=404, detail="В этой рулетке нет доступных предметов.")

        # Выбор предмета с весами
        weights = [row[3] for row in items]
        selected_item = random.choices(items, weights=weights, k=1)[0]

        item_id, item_image, item_name, _ = selected_item

        # Добавляем в инвентарь
        cur.execute("SELECT quantity FROM inventory WHERE telegram_id = %s AND item_id = %s",
                    (telegram_id, item_id))
        inv = cur.fetchone()
        if inv:
            cur.execute(
                "UPDATE inventory SET quantity = quantity + 1 WHERE telegram_id = %s AND item_id = %s",
                (telegram_id, item_id)
            )
        else:
            cur.execute(
                "INSERT INTO inventory (telegram_id, item_id, quantity) VALUES (%s, %s, 1)",
                (telegram_id, item_id)
            )

        # История — сохраняем название предмета
        cur.execute("""
            INSERT INTO roulette_history (telegram_id, roulette_type, cost_stars, cost_tickets, item_won)
            VALUES (%s, %s, %s, %s, %s)
        """, (
            telegram_id,
            slug,
            price if currency == "stars" else None,
            price if currency == "tickets" else None,
            item_name   # название предмета вместо id
        ))
        conn.commit()

        await log_message(
            f"Пользователь {telegram_id} выиграл предмет {item_name} ({item_image}) из рулетки {slug}"
        )

        return {"item_image": item_image}

# ------------------------- TASKS -----------------------------------

@router.get("/tasks", tags=["Задания"], summary="Страница Заданий", description="Возвращает список доступных заданий и данные пользователя")
async def get_tasks(telegram_id: int):
    try:
        with connection_context() as (conn, cur):
            cur.execute("SELECT id, title, reward_type, reward_amount, channel FROM tasks")
            tasks = cur.fetchall()

        user_data = await get_user_data(telegram_id)

        await log_message(f"Получен список заданий: {len(tasks)} заданий и данные пользователя {telegram_id}")

        return {
            "tasks": [
                {
                    "id": task[0],
                    "title": task[1],
                    "reward_type": task[2],
                    "reward_amount": task[3],
                    "channel": task[4]   # <-- добавил ссылку на канал
                }
                for task in tasks
            ],
            "user": user_data
        }

    except Exception as e:
        await log_message(f"Ошибка получения заданий: {e}")
        raise HTTPException(status_code=500, detail="Ошибка сервера при получении заданий")


@router.post("/tasks/create", tags=["Задания"], summary="Создать задание", description="Добавляет новое задание в таблицу tasks")
async def create_task(
    telegram_id: int,
    title: str,
    reward_type: str,
    reward_amount: int,
    max_completions: int = 1,
    channel: Optional[str] = None,  # <- явно Optional
):
    # Проверка прав
    with connection_context() as (conn, cur):
        cur.execute("SELECT is_admin FROM users WHERE telegram_id = %s", (telegram_id,))
        result = cur.fetchone()
        if not result or not result[0]:
            raise HTTPException(status_code=403, detail="Недостаточно прав для создания задания")

    # Валидация входных данных
    title = (title or "").strip()
    channel = (channel or "").strip()

    if not title:
        raise HTTPException(status_code=400, detail="title обязателен")
    if len(title) > 255:
        raise HTTPException(status_code=400, detail="title слишком длинный (макс 255 символов)")

    if reward_type not in ["stars", "tickets"]:
        raise HTTPException(status_code=400, detail="reward_type должен быть 'stars' или 'tickets'")

    if reward_amount < 0:
        raise HTTPException(status_code=400, detail="reward_amount не может быть отрицательным")

    if max_completions < 1:
        raise HTTPException(status_code=400, detail="max_completions должно быть больше 0")

    if not channel:
        raise HTTPException(status_code=400, detail="channel обязателен (ссылка на канал/чат)")

    if len(channel) > 255:
        raise HTTPException(status_code=400, detail="channel слишком длинная (макс 255 символов)")

    # Простейшая проверка формата ссылки (поддерживаем https://, http:// и bare t.me/links)
    ok_prefix = (
        channel.startswith("http://")
        or channel.startswith("https://")
        or channel.startswith("t.me")
        or channel.startswith("telegram.me")
    )
    if not ok_prefix:
        raise HTTPException(status_code=400, detail="channel должен быть ссылкой (например https://t.me/your_channel)")

    try:
        with connection_context() as (conn, cur):
            cur.execute(
                "INSERT INTO tasks (title, reward_type, reward_amount, max_completions, channel) VALUES (%s, %s, %s, %s, %s)",
                (title, reward_type, reward_amount, max_completions, channel)
            )
            task_id = cur.lastrowid  # получить id вставленной записи
            conn.commit()

        await log_message(f"Создано задание: id={task_id}, title={title}, type={reward_type}, reward={reward_amount}, channel={channel}")
        return {"message": "Задание создано", "id": task_id, "title": title}

    except Exception as e:
        await log_message(f"Ошибка создания задания: {e}")
        raise HTTPException(status_code=500, detail="Ошибка сервера при создании задания")



@router.post("/tasks/complete", tags=["Задания"], summary="Выполнить задание")
async def complete_task(telegram_id: int, task_id: int):
    try:
        # 1. Проверяем, что задание существует
        with connection_context() as (conn, cur):
            cur.execute(
                "SELECT id, reward_type, reward_amount, max_completions, channel FROM tasks WHERE id = %s",
                (task_id,)
            )
            task = cur.fetchone()
            if not task:
                raise HTTPException(status_code=404, detail="Задание не найдено")

            task_id, reward_type, reward_amount, max_completions, channel = task

        # 2. Проверяем подписку на канал (если нужно)
        if channel:
            channel_username = channel.replace("https://t.me/", "").replace("@", "").strip()
            if not await check_user_subscription_single(telegram_id, channel_username):
                raise HTTPException(status_code=400, detail="Для выполнения задания необходимо подписаться на канал")

        # 3. Пытаемся записать выполнение
        with connection_context() as (conn, cur):
            try:
                cur.execute(
                    "INSERT INTO user_tasks (telegram_id, task_id) VALUES (%s, %s)",
                    (telegram_id, task_id)
                )
                conn.commit()
            except Exception as db_err:
                if "Duplicate entry" in str(db_err) or "unique constraint" in str(db_err).lower():
                    raise HTTPException(status_code=400, detail="Вы уже выполняли это задание")
                raise

        # 4. Начисляем награду
        delta = BalanceDelta(delta_stars=0, delta_tickets=0)
        if reward_type == "stars":
            delta.delta_stars = reward_amount
        elif reward_type == "tickets":
            delta.delta_tickets = reward_amount

        if reward_amount > 0:
            await change_balances(telegram_id=telegram_id, delta=delta)

        # 5. Обновляем max_completions
        with connection_context() as (conn, cur):
            cur.execute(
                "UPDATE tasks SET max_completions = max_completions - 1 WHERE id = %s",
                (task_id,)
            )
            conn.commit()

            # Проверяем, стало ли 0
            cur.execute("SELECT max_completions FROM tasks WHERE id = %s", (task_id,))
            row = cur.fetchone()
            if row and row[0] <= 0:
                cur.execute("DELETE FROM tasks WHERE id = %s", (task_id,))
                conn.commit()

        return {"message": "Задание выполнено"}

    except HTTPException:
        raise
    except Exception as e:
        await log_message(f"Ошибка при выполнении задания {task_id} пользователем {telegram_id}: {e}")
        raise HTTPException(status_code=500, detail=f"Ошибка сервера при выполнении задания: {e}")

# ------------------------- PROFILE -----------------------------------

@router.get("/profile", tags=["Профиль"], summary="Страница Профиля", description="Возвращает полные данные пользователя")
async def get_profile(telegram_id: int):
    try:
        with connection_context() as (conn, cur):
            # Получаем данные пользователя
            cur.execute("""
                SELECT 
                    telegram_id,
                    is_admin
                FROM users
                WHERE telegram_id = %s
            """, (telegram_id,))
            user_data = cur.fetchone()

            if not user_data:
                raise HTTPException(status_code=404, detail="Пользователь не найден")

            # Получаем предметы пользователя, добавляем item_id
            cur.execute("""
                SELECT 
                    inv.item_id,       -- <== вот он нужный ID
                    i.name,
                    i.description,
                    i.stars_value,
                    i.image_path,
                    inv.quantity
                FROM inventory inv
                JOIN items i ON inv.item_id = i.id
                WHERE inv.telegram_id = %s
            """, (telegram_id,))
            inventory_items = cur.fetchall()

            inventory = None
            if inventory_items:
                inventory = []
                for item in inventory_items:
                    inventory.append({
                        "item_id": item[0],      # нужный ID
                        "name": item[1],
                        "description": item[2],
                        "stars_value": item[3],
                        "image_path": item[4],
                        "quantity": item[5]
                    })

            # Формируем ответ
            return {
                "telegram_id": user_data[0],
                "is_admin": user_data[1],
                "inventory": inventory  # будет null, если предметов нет
            }

    except HTTPException:
        raise
    except Exception as e:
        await log_message(f"Ошибка при получении профиля пользователя {telegram_id}: {e}")
        raise HTTPException(status_code=500, detail="Внутренняя ошибка сервера")

# ------------------------- донат -----------------------------------

@router.post(
    "/donate",
    tags=["Донат"],
    summary="Задонатить",
    description="Пользователь может задонатить звезды в бота"
)
async def donate(request: Request) -> JSONResponse:
    try:
        # --- читаем JSON ---
        try:
            data = await request.json()
        except Exception:
            raise HTTPException(status_code=400, detail="Некорректный JSON в запросе")

        # --- валидируем входные данные ---
        try:
            amount = int(data.get("amount", 0))
            user_id = int(data.get("user_id"))
            username = data.get("username", "unknown")
        except Exception:
            raise HTTPException(status_code=400, detail="Неверные параметры запроса")

        if amount < 1:
            raise HTTPException(status_code=400, detail="Минимальное количество звёзд: 1")

        # --- генерируем payload ---
        payload = f"topup:{user_id}:{amount}:{uuid.uuid4().hex}"


        # --- сохраняем запись в БД ---
        try:
            donation_id = await create_donation(user_id, username, amount, payload)
        except Exception as e:
            print(f"[DB ERROR] {e}")
            raise HTTPException(status_code=500, detail="Ошибка сохранения доната в БД")

        # --- создаём invoice через Telegram API ---
        try:
            invoice_link = await bot(
                CreateInvoiceLink(
                    title="Donate",
                    description="donate @GiftsTrustBot!",
                    payload=payload,   # вернётся в successful_payment
                    currency="XTR",
                    prices=[LabeledPrice(label="XTR", amount=amount)]
                )
            )
        except Exception as e:
            print(f"[TELEGRAM INVOICE ERROR] {e}")
            raise HTTPException(status_code=500, detail="Ошибка при создании инвойса")

        # --- успешный ответ ---
        return JSONResponse({"invoice_link": invoice_link, "donation_id": donation_id})

    except HTTPException:
        # пробрасываем осознанные ошибки выше
        raise
    except Exception as e:
        # на всякий случай отлавливаем неожиданные
        print(f"[UNHANDLED DONATE ERROR] {e}")
        raise HTTPException(status_code=500, detail="Внутренняя ошибка сервера при создании доната")


# ------------------------- HISTORY -----------------------------------

@router.get("/history", tags=["История"], summary="Данные истории", description="Возвращает полную историю пользователя")
async def get_user_history(telegram_id: int):
    try:
        with connection_context() as (conn, cur):
            # Получение истории рулеток
            cur.execute("""
                SELECT
                    id,
                    roulette_type,
                    COALESCE(cost_tickets, 0) AS cost_tickets,
                    COALESCE(cost_stars, 0) AS cost_stars,
                    item_won,
                    played_at
                FROM roulette_history
                WHERE telegram_id = %s
                ORDER BY played_at DESC
            """, (telegram_id,))
            roulette_history = cur.fetchall()

            roulette_result = [
                {
                    "id": row[0],
                    "type": row[1],
                    "cost_tickets": row[2],
                    "cost_stars": row[3],
                    "item_won": row[4],
                    "played_at": row[5].isoformat()
                }
                for row in roulette_history
            ]

            # Получение истории однорукого бандита
            cur.execute("""
                SELECT
                    id,
                    cost_stars,
                    left_reel,
                    center_reel,
                    right_reel,
                    won,
                    played_at
                FROM slot_machine_history
                WHERE telegram_id = %s
                ORDER BY played_at DESC
            """, (telegram_id,))
            slot_history = cur.fetchall()

            slot_result = [
                {
                    "id": row[0],
                    "cost_stars": row[1],
                    "left_reel": row[2],
                    "center_reel": row[3],
                    "right_reel": row[4],
                    "won": bool(row[5]),
                    "played_at": row[6].isoformat()
                }
                for row in slot_history
            ]

            return {
                "telegram_id": telegram_id,
                "roulette_history": roulette_result,
                "slot_machine_history": slot_result
            }

    except Exception as e:
        await log_message(f"Ошибка при получении истории пользователя {telegram_id}: {e}")
        raise HTTPException(status_code=500, detail="Внутренняя ошибка сервера")


MAX_HISTORY = 1000  # максимальное количество записей для отправки

@router.get("/history/spin/all", tags=["История"], summary="Данные истории всех пользователей", description="Возвращает историю всех пользователей с ограничением")
async def get_all_history_spin():
    try:
        with connection_context() as (conn, cur):

            # Получение всей истории всех пользователей
            cur.execute("""
                SELECT
                    id,
                    cost_stars,
                    left_reel,
                    center_reel,
                    right_reel,
                    won,
                    played_at
                FROM slot_machine_history
                ORDER BY played_at DESC
            """)
            all_history = cur.fetchall()

            all_data_sent = True
            if len(all_history) > MAX_HISTORY:
                all_history = all_history[:MAX_HISTORY]  # обрезаем до лимита
                all_data_sent = False

            # Преобразуем в список словарей
            result = [
                {
                    "id": row[0],
                    "cost_stars": row[1],
                    "left_reel": row[2],
                    "center_reel": row[3],
                    "right_reel": row[4],
                    "won": bool(row[5]),
                    "played_at": row[6].isoformat()
                }
                for row in all_history
            ]

            return {
                "slot_machine_history": result,
                "all_data_sent": all_data_sent,
                "message": None if all_data_sent else f"История слишком большая, показаны только последние {MAX_HISTORY} записей"
            }

    except Exception as e:
        await log_message(f"Ошибка при получении истории всех пользователей: {e}")
        raise HTTPException(status_code=500, detail="Внутренняя ошибка сервера")


# ------------------------- promo_codes -----------------------------------

@router.post("/create_promo", tags=["Промокоды"], summary="Создание промокода")
async def create_promo(
    code: str,
    max_activations: int,
    reward: int,  # <-- теперь это число
    telegram_id: int
):
    try:
        with connection_context() as (conn, cur):
            # Проверка, является ли пользователь админом
            cur.execute("""
                SELECT is_admin FROM users WHERE telegram_id = %s
            """, (telegram_id,))
            result = cur.fetchone()

            if not result or not result[0]:  # Если нет записи или is_admin = 0
                raise HTTPException(status_code=403, detail="Недостаточно прав для создания промокода")

            # Создание промокода с числовым вознаграждением
            cur.execute("""
                INSERT INTO promo_codes (code, max_activations, reward)
                VALUES (%s, %s, %s)
            """, (code, max_activations, reward))
            conn.commit()

        return {"status": "ok", "message": "Промокод успешно создан"}

    except HTTPException:
        raise
    except Exception as e:
        await log_message(f"Ошибка при создании промокода {code} от {telegram_id}: {e}")
        raise HTTPException(status_code=500, detail="Ошибка сервера при создании промокода")


@router.post("/activate_promocodes", tags=["Промокоды"], summary="Активация промокода")
async def activate_promo(request: PromoRequest):
    code: str | None = None
    telegram_id: int | None = None

    try:
        # Извлекаем данные из валидированной модели
        code = request.code
        telegram_id = request.telegram_id

        with connection_context() as (conn, cur):
            cur.execute("""
                SELECT id, max_activations, activated_telegram_ids, exhausted_at, reward
                FROM promo_codes
                WHERE code = %s
                FOR UPDATE
            """, (code,))
            promo = cur.fetchone()
            if not promo:
                raise HTTPException(status_code=404, detail={"error": "Промокод не найден"})

            promo_id, max_activations, activated_ids_raw, exhausted_at, reward = promo
            activated_ids = activated_ids_raw.split(",") if activated_ids_raw else []

            if str(telegram_id) in activated_ids:
                raise HTTPException(status_code=400, detail={"error": "Вы уже активировали этот промокод"})

            if exhausted_at is not None:
                raise HTTPException(status_code=400, detail={"error": "Промокод уже исчерпан"})

            if len(activated_ids) >= max_activations:
                cur.execute("UPDATE promo_codes SET exhausted_at = CURRENT_TIMESTAMP WHERE id = %s", (promo_id,))
                conn.commit()
                raise HTTPException(status_code=400, detail={"error": "Промокод уже исчерпан"})

            cur.execute("SELECT balance_stars, balance_tickets FROM users WHERE telegram_id = %s FOR UPDATE", (telegram_id,))
            user_row = cur.fetchone()
            if not user_row:
                raise HTTPException(status_code=404, detail={"error": "Пользователь не найден"})
            current_stars, current_tickets = user_row

            activated_ids.append(str(telegram_id))
            updated_ids = ",".join(activated_ids)
            cur.execute("UPDATE promo_codes SET activated_telegram_ids = %s WHERE id = %s", (updated_ids, promo_id))

            cur.execute("UPDATE users SET balance_stars = balance_stars + %s WHERE telegram_id = %s", (reward, telegram_id))

            cur.execute("SELECT balance_stars, balance_tickets FROM users WHERE telegram_id = %s", (telegram_id,))
            new_row = cur.fetchone()

            conn.commit()

        new_stars, new_tickets = new_row
        await broadcast_balance_update(telegram_id, new_stars, new_tickets)
        await log_message(f"Промокод {code} активирован пользователем {telegram_id}, начислено {reward} звёзд")
        return {"status": "ok", "message": f"Промокод успешно активирован. Начислено {reward} звёзд"}

    except HTTPException as http_exc:
        raise http_exc
    except Exception as e:
        await log_message(f"Ошибка при активации промокода {code or 'N/A'} пользователем {telegram_id or 'N/A'}: {e}")
        raise HTTPException(status_code=500, detail={"error": "Внутренняя ошибка сервера"})

# ------------------------- спины -----------------------------------

symbols = {
    "7": "/static/spins/7.png",
    "bar": "/static/spins/bar.png",
    "груша": "/static/spins/груша.png",
    "клубника": "/static/spins/клубника.png"
}

@router.get("/spin", tags=["Спины"], summary="Страница однорукого бандита", description="Возвращает данные пользователя и историю спинов всех пользователей")
async def get_spin_data(telegram_id: int):
    try:
        with connection_context() as (conn, cur):
            # Получение истории игры в слот-машину всех пользователей
            cur.execute("""
                SELECT
                    id,
                    telegram_id,
                    cost_stars,
                    left_reel,
                    center_reel,
                    right_reel,
                    won,
                    played_at
                FROM slot_machine_history
                ORDER BY RAND()
                LIMIT 100
            """)
            slot_history = cur.fetchall()

            slot_result = [
                {
                    "id": row[0],
                    "telegram_id": row[1],
                    "cost_stars": row[2],
                    "left_reel": row[3],
                    "center_reel": row[4],
                    "right_reel": row[5],
                    "won": bool(row[6]),
                    "played_at": row[7].isoformat()
                }
                for row in slot_history
            ]

            all_symbols = list(symbols.values())

            # Для каждого барабана делаем по 3 случайные картинки
            left_reel = random.sample(all_symbols, 3)
            center_reel = random.sample(all_symbols, 3)
            right_reel = random.sample(all_symbols, 3)

            # Проверка, чтобы по центру не совпало 3 одинаковых
            while left_reel[1] == center_reel[1] == right_reel[1]:
                right_reel = random.sample(all_symbols, 3)

            user_data = await get_user_data(telegram_id)

            return {
                "telegram_id": telegram_id,
                **user_data,
                "slot_machine_history": slot_result,
                "current_spin": {
                    "left_reel": left_reel,
                    "center_reel": center_reel,
                    "right_reel": right_reel
                }
            }

    except Exception as e:
        await log_message(f"Ошибка при получении данных слота для {telegram_id}: {e}")
        raise HTTPException(status_code=500, detail="Внутренняя ошибка сервера")

@router.post("/spin_play", tags=["Спины"], summary="Игра в однорукого бандита")
async def play_spin(spin: SpinPlay):
    valid_spins = {39: 0.04, 79: 0.06, 149: 0.08, 399: 0.20}
    telegram_id = spin.telegram_id
    cost = spin.cost

    try:
        if cost not in valid_spins:
            return JSONResponse(status_code=400, content={"error": True, "message": f"Недопустимая стоимость спина: {cost}"})

        with connection_context() as (conn, cur):
            # Проверяем пользователя
            cur.execute("SELECT balance_stars FROM users WHERE telegram_id = %s", (telegram_id,))
            user = cur.fetchone()
            if not user:
                return JSONResponse(status_code=404, content={"error": True, "message": f"Пользователь с telegram_id {telegram_id} не найден"})

            balance = float(user[0] or 0.0)
            if balance < cost:
                return JSONResponse(status_code=400, content={"error": True, "message": f"Недостаточно звёзд: ваш баланс {balance}, нужно {cost}"})

            # Определяем результат спина
            win_chance = valid_spins[cost]
            is_win = random.random() < win_chance

            symbols = {
                "7": "/static/spins/7.png",
                "bar": "/static/spins/bar.png",
                "груша": "/static/spins/груша.png",
                "клубника": "/static/spins/клубника.png"
            }
            all_symbols = list(symbols.keys())

            reward_items = {
                "7": ["4", "3", "1"],
                "bar": ["2", "5", "3"],
                "груша": ["9", "6", "5"],
                "клубника": ["7", "9", "6"]
            }

            reward_image_path: str | None = None
            reward_id: int | None = None

            if is_win:
                chosen_symbol = random.choice(all_symbols)
                reels = [chosen_symbol] * 3
                raw_reward = random.choice(reward_items[chosen_symbol])

                try:
                    reward_id = int(raw_reward)
                except ValueError:
                    return JSONResponse(status_code=500, content={"error": True, "message": f"Ошибка конвертации награды '{raw_reward}' в число"})

                cur.execute("SELECT image_path FROM items WHERE id = %s", (reward_id,))
                item = cur.fetchone()
                if not item:
                    return JSONResponse(status_code=400, content={"error": True, "message": f"Предмет с ID {reward_id} не найден"})
                reward_image_path = item[0]
                if not reward_image_path:
                    return JSONResponse(status_code=400, content={"error": True, "message": f"У предмета с ID {reward_id} отсутствует image_path"})
            else:
                reels = random.sample(all_symbols, 3)

            # Транзакция
            try:
                cur.execute("UPDATE users SET balance_stars = balance_stars - %s WHERE telegram_id = %s", (cost, telegram_id))

                if is_win and reward_id is not None:
                    cur.execute("SELECT quantity FROM inventory WHERE telegram_id = %s AND item_id = %s", (telegram_id, reward_id))
                    existing_item = cur.fetchone()
                    if existing_item:
                        cur.execute("UPDATE inventory SET quantity = quantity + 1 WHERE telegram_id = %s AND item_id = %s", (telegram_id, reward_id))
                    else:
                        cur.execute("INSERT INTO inventory (telegram_id, item_id, quantity) VALUES (%s, %s, 1)", (telegram_id, reward_id))

                cur.execute(
                    """
                    INSERT INTO slot_machine_history 
                    (telegram_id, cost_stars, left_reel, center_reel, right_reel, won, played_at)
                    VALUES (%s, %s, %s, %s, %s, %s, %s)
                    """,
                    (telegram_id, cost, symbols[reels[0]], symbols[reels[1]], symbols[reels[2]], is_win, datetime.datetime.utcnow())
                )
                spin_id = cur.lastrowid
                conn.commit()
            except Exception as e:
                conn.rollback()
                return JSONResponse(status_code=500, content={"error": True, "message": f"Ошибка транзакции: {str(e)}"})

            # Обновляем баланс и отправляем WS
            try:
                cur.execute("SELECT balance_stars, balance_tickets FROM users WHERE telegram_id = %s", (telegram_id,))
                balance_data = cur.fetchone()
                stars = float(balance_data[0] or 0.0)
                tickets = float(balance_data[1] or 0.0)
                await broadcast_balance_update(telegram_id, stars, tickets)
            except Exception as e:
                return JSONResponse(status_code=500, content={"error": True, "message": f"Ошибка обновления баланса: {str(e)}"})

            # Отправка нового спина через WS
            spin_data = {
                "id": spin_id,
                "cost_stars": cost,
                "left_reel": symbols[reels[0]],
                "center_reel": symbols[reels[1]],
                "right_reel": symbols[reels[2]],
                "won": is_win,
                "played_at": datetime.datetime.utcnow().isoformat()
            }
            import asyncio
            asyncio.create_task(broadcast_new_spin(spin_data))

            return {
                "error": False,
                "reels": {"left": symbols[reels[0]], "center": symbols[reels[1]], "right": symbols[reels[2]]},
                "won": is_win,
                "reward": reward_image_path
            }

    except Exception as e:
        return JSONResponse(status_code=500, content={"error": True, "message": f"Неожиданная ошибка: {str(e)}"})

# ------------------------- ОП -----------------------------------

@router.get("/op", tags=["обязательная подписка"], summary="Проверка подписан ли пользователь", description="Возвращает данные пользователя: подписан или нет")
async def user_subscription(telegram_id: int):
    try:
        with connection_context() as (conn, cur):
            cur.execute("SELECT username FROM mandatory_subscriptions")
            channels = [{"username": row[0]} for row in cur.fetchall()]

        is_subscribed = await check_user_subscription(telegram_id, channels)

        return {
            "signed": is_subscribed,
            "channels": [] if is_subscribed else channels
        }

    except HTTPException:
        raise
    except Exception as e:
        await log_message(f"Ошибка при проверке подписки пользователя {telegram_id}: {e}")
        raise HTTPException(status_code=500, detail="Внутренняя ошибка сервера")

# ------------------------- реф -----------------------------------

# Новый эндпоинт для реферальной ссылки
@router.get("/referral_link")
async def get_referral_link(telegram_id: str):
    if not telegram_id or not telegram_id.isdigit():
        raise HTTPException(status_code=400, detail="Invalid telegram_id")
    
    try:
        with connection_context() as (conn, cur):
            cur.execute("SELECT id FROM users WHERE telegram_id = %s", (telegram_id,))
            user = cur.fetchone()
            if not user:
                raise HTTPException(status_code=404, detail="Пользователь не найден")
    except Exception as e:
        await log_message(f"Ошибка при проверке пользователя {telegram_id}: {e}")
        raise HTTPException(status_code=500, detail="Ошибка сервера при проверке пользователя")
    
    referral_link = f"https://t.me/GiftsTrustBot?start={telegram_id}"
    return {"referral_link": referral_link}

# ------------------------ WEBSOCKET -----------------------------------

@router.websocket("/users/balance/{telegram_id}")
async def websocket_balance(websocket: WebSocket, telegram_id: int):
    await websocket.accept()
    if telegram_id not in websocket_connections:
        websocket_connections[telegram_id] = []
    websocket_connections[telegram_id].append(websocket)
    try:
        balance = await get_user_balance(telegram_id)
        await websocket.send_json({
            "telegram_id": telegram_id,
            "balance_stars": balance["balance_stars"],
            "balance_tickets": balance["balance_tickets"]
        })
        while True:
            data = await websocket.receive_text()
            try:
                request = json.loads(data)
                if request.get("action") == "get_balance":
                    balance = await get_user_balance(telegram_id)
                    await websocket.send_json({
                        "telegram_id": telegram_id,
                        "balance_stars": balance["balance_stars"],
                        "balance_tickets": balance["balance_tickets"]
                    })
                elif request.get("action") == "ping":
                    await websocket.send_json({"action": "pong"})
                    await log_message(f"Получен пинг от {telegram_id}")
            except json.JSONDecodeError:
                await websocket.send_json({"error": "Неверный формат данных"})
    except WebSocketDisconnect:
        websocket_connections[telegram_id].remove(websocket)
        if not websocket_connections[telegram_id]:
            del websocket_connections[telegram_id]
        await log_message(f"Клиент {telegram_id} отключился от веб-сокета")
    except Exception as e:
        await log_message(f"Ошибка веб-сокета для {telegram_id}: {e}")
        await websocket.send_json({"error": f"Ошибка сервера: {str(e)}"})


@router.websocket("/ws/history/spins")
async def history_spins_ws(websocket: WebSocket):
    await websocket.accept()
    connection_id = id(websocket)  # уникальный ключ для соединения
    history_spin_connections[connection_id] = websocket

    try:
        while True:
            # Ждём сообщений от клиента, если нужно
            await websocket.receive_text()
    except WebSocketDisconnect:
        # удаляем соединение при отключении
        history_spin_connections.pop(connection_id, None)

# ------------------------- ВСПОМОГАТЕЛЬНЫЕ ФУНКЦИИ ----------------------

# Декоратор для логирования времени выполнения
def log_execution_time(func):
    @wraps(func)
    async def wrapper(*args, **kwargs):
        start_time = time.perf_counter()
        result = await func(*args, **kwargs)
        end_time = time.perf_counter()
        execution_time = end_time - start_time
        await log_message(f"Функция {func.__name__} выполнена за {execution_time:.4f} секунд")
        return result
    return wrapper

@log_execution_time
async def get_user_avatar_url(photo_file_id: str) -> str | None:
    if not photo_file_id:
        return None
    try:
        async with httpx.AsyncClient() as client:
            # Запрашиваем file_path через Telegram API
            response = await client.get(
                f"https://api.telegram.org/bot{BOT_TOKEN}/getFile?file_id={photo_file_id}"
            )
            if response.status_code != 200 or not response.json().get("ok"):
                await log_message(f"Ошибка Telegram API для file_id {photo_file_id}: {response.text}")
                return None
            file_path = response.json()["result"]["file_path"]
            # Формируем URL для скачивания
            return f"https://api.telegram.org/file/bot{BOT_TOKEN}/{file_path}"
    except Exception as e:
        await log_message(f"Ошибка при получении аватарки: {e}")
        return None

@log_execution_time
async def get_user_data(telegram_id: int):
    try:
        with connection_context() as (conn, cur):
            cur.execute(
                "SELECT photo_file_id, balance_stars, balance_tickets, first_name, username FROM users WHERE telegram_id = %s",
                (telegram_id,)
            )
            user_data = cur.fetchone()
            if user_data:
                return {
                    "photo_file_id": user_data[0],
                    "balance_stars": float(user_data[1]) if user_data[1] is not None else 0.0,
                    "balance_tickets": float(user_data[2]) if user_data[2] is not None else 0.0,
                    "first_name": user_data[3],
                    "username": user_data[4]
                }
            raise HTTPException(status_code=404, detail="Пользователь не найден")
    except HTTPException:
        raise
    except Exception as e:
        await log_message(f"Ошибка при получении данных пользователя {telegram_id}: {e}")
        raise HTTPException(status_code=500, detail="Внутренняя ошибка сервера")

@log_execution_time
async def get_user_balance(telegram_id: int):
    try:
        with connection_context() as (conn, cur):
            cur.execute(
                "SELECT balance_stars, balance_tickets FROM users WHERE telegram_id = %s",
                (telegram_id,)
            )
            result = cur.fetchone()
            if result:
                return {
                    "balance_stars": float(result[0]) if result[0] is not None else 0.0,
                    "balance_tickets": float(result[1]) if result[1] is not None else 0.0
                }
            return {"balance_stars": 0.0, "balance_tickets": 0.0}
    except Error as e:
        await log_message(f"Ошибка при получении баланса для {telegram_id}: {e}")
        return {"balance_stars": 0.0, "balance_tickets": 0.0}

@log_execution_time
async def broadcast_balance_update(telegram_id: int, balance_stars: float, balance_tickets: float):
    if telegram_id in websocket_connections:
        for websocket in websocket_connections[telegram_id]:
            try:
                await websocket.send_json({
                    "telegram_id": telegram_id,
                    "balance_stars": balance_stars,
                    "balance_tickets": balance_tickets
                })
            except Exception as e:
                await log_message(f"Ошибка при отправке обновления баланса для {telegram_id}: {e}")

@log_execution_time
async def process_referral(new_user_id: int, start_param: str):
    try:
        # start_param — это telegram_id пригласившего
        inviter_id = int(start_param)

        if new_user_id == inviter_id:
            return  # сам себя пригласить нельзя

        with connection_context() as (conn, cur):
            # Проверяем, что пригласивший существует
            cur.execute("SELECT id FROM users WHERE telegram_id = %s", (inviter_id,))
            if not cur.fetchone():
                return

            # Проверяем, не был ли этот пользователь уже приглашён
            cur.execute("SELECT referred_ids FROM users_referrals WHERE telegram_id = %s", (inviter_id,))
            row = cur.fetchone()

            if row:
                referred_ids = row[0].split(",") if row[0] else []
                if str(new_user_id) in referred_ids:
                    return  # уже приглашён
                referred_ids.append(str(new_user_id))
                cur.execute(
                    "UPDATE users_referrals SET referred_ids = %s WHERE telegram_id = %s",
                    (",".join(referred_ids), inviter_id)
                )
            else:
                cur.execute(
                    "INSERT INTO users_referrals (telegram_id, referred_ids) VALUES (%s, %s)",
                    (inviter_id, str(new_user_id))
                )

            # Дать 1 билет
            cur.execute(
                "UPDATE users SET balance_tickets = balance_tickets + 1 WHERE telegram_id = %s",
                (inviter_id,)
            )
            conn.commit()

        # Обновить баланс по WebSocket
        balance = await get_user_balance(inviter_id)
        if inviter_id in websocket_connections:
            for ws in websocket_connections[inviter_id]:
                await ws.send_json({
                    "telegram_id": inviter_id,
                    "balance_stars": balance["balance_stars"],
                    "balance_tickets": balance["balance_tickets"]
                })

        await log_message(f"Новый пользователь {new_user_id} пришёл по рефке {inviter_id}")

    except Exception as e:
        await log_message(f"Ошибка при обработке реферала {new_user_id} → {start_param}: {e}")

@log_execution_time
async def check_user_subscription(telegram_id: int, channels: list):
    async with httpx.AsyncClient() as client:
        async def check_channel(channel):
            url = (
                f"https://api.telegram.org/bot{BOT_TOKEN}/getChatMember"
                f"?chat_id=@{channel['username']}&user_id={telegram_id}"
            )
            try:
                response = await client.get(url, timeout=5.0)
                if response.status_code != 200:
                    await log_message(f"Ошибка API Telegram для канала {channel['username']}: {response.text}")
                    return False

                data = response.json()
                return data.get("ok") and data["result"]["status"] in ["member", "administrator", "creator"]
            except Exception as e:
                await log_message(f"Ошибка при проверке канала {channel['username']}: {e}")
                return False

        # Запускаем все проверки параллельно
        results = await asyncio.gather(*(check_channel(ch) for ch in channels))

        # Если хотя бы один канал не пройден → False
        return all(results)

@log_execution_time
async def create_donation(user_id: int, username: str, amount_stars: int, payload: str):
    query = """
        INSERT INTO donations (user_id, username, amount_stars, invoice_payload, status)
        VALUES (%s, %s, %s, %s, 'pending')
    """
    with connection_context() as (conn, cur):
        cur.execute(query, (user_id, username, amount_stars, payload))
        conn.commit()
        return cur.lastrowid

@log_execution_time
async def check_user_subscription_single(telegram_id: int, channel: str):
    # Достаём username из ссылки
    channel_username = channel.replace("https://t.me/", "").replace("@", "").strip()

    async with httpx.AsyncClient() as client:
        url = (
            f"https://api.telegram.org/bot{BOT_TOKEN}/getChatMember"
            f"?chat_id=@{channel_username}&user_id={telegram_id}"
        )
        try:
            response = await client.get(url, timeout=5.0)
            if response.status_code != 200:
                await log_message(f"Ошибка API Telegram для канала {channel_username}: {response.text}")
                return False

            data = response.json()
            return data.get("ok") and data["result"]["status"] in ["member", "administrator", "creator"]
        except Exception as e:
            await log_message(f"Ошибка при проверке канала {channel_username}: {e}")
            return False

@log_execution_time
async def broadcast_new_spin(spin_data: dict):
    """
    spin_data = {
        "id": 123,
        "cost_stars": 10,
        "left_reel": "🍒",
        "center_reel": "🍋",
        "right_reel": "7️⃣",
        "won": True,
        "played_at": "2025-08-21T07:00:00"
    }
    """
    # Добавляем задержку в 10 секунд перед рассылкой
    await asyncio.sleep(10)
    
    disconnected = []
    for conn_id, websocket in history_spin_connections.items():
        try:
            await websocket.send_json(spin_data)
        except Exception:
            # если соединение закрылось
            disconnected.append(conn_id)
    # удаляем отключённые соединения
    for conn_id in disconnected:
        history_spin_connections.pop(conn_id, None)