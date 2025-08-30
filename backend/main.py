from fastapi import FastAPI
from fastapi.responses import RedirectResponse
from fastapi.middleware.cors import CORSMiddleware
import uvicorn
from backend.app.database.connection import connection_pool
from backend.logg import log_message
from backend.app.api import users
from fastapi.staticfiles import StaticFiles
import os

# Асинхронное закрытие пула соединений
async def close_connection_pool():
    try:
        connection_pool._remove_connections()
        await log_message("Пул соединений успешно закрыт")
    except Exception as e:
        await log_message(f"Ошибка при закрытии пула соединений: {e}")

# Создание приложения FastAPI
app = FastAPI(
    title="Casino NFT Gift API",
    description="API для управления пользователями, подарками и заказами в казино",
    version="1.0.0",
    on_shutdown=[close_connection_pool]
)

# Настройка CORS
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# Подключение маршрутов пользователей
app.include_router(users.router)

# Раздаём статику и HTML
app.mount("/static", StaticFiles(directory="frontend/static", html=True), name="static")

# Главная страница (редирект на /static/index.html)
@app.get("/")
async def root():
    return RedirectResponse(url="/static/index.html")

# Запуск сервера
if __name__ == "__main__":
    uvicorn.run("backend.main:app", host="0.0.0.0", port=8000)