import mysql.connector
from mysql.connector import pooling
from contextlib import contextmanager
from dotenv import load_dotenv
import os
from backend.logg import log_message
load_dotenv()

password_casino = os.getenv("PASSWORD_CASINO")

# Конфиг подключения к БД
db_config = {
    "host": "localhost",
    "user": "admin",
    "password": password_casino,
    "database": "casino",
}

# Создание пула соединений
connection_pool = pooling.MySQLConnectionPool(
    pool_name="pool",
    pool_size=10,
    pool_reset_session=True,
    **db_config
)

def get_connection():
    """
    Получает соединение из пула и создает курсор.
    Возвращает кортеж (соединение, курсор).
    """
    conn = connection_pool.get_connection()
    cur = conn.cursor()
    return conn, cur

def close_connection(conn, cur):
    """
    Закрывает курсор и соединение (возвращает соединение в пул).
    """
    if cur:
        cur.close()
    if conn and conn.is_connected():
        conn.close()

# Закрытие пула соединений
async def close_connection_pool():
    try:
        connection_pool._remove_connections()
        await log_message("Пул соединений успешно закрыт")
    except Exception as e:
        await log_message(f"Ошибка при закрытии пула соединений: {e}")

@contextmanager
def connection_context():
    conn = None
    cur = None
    try:
        conn, cur = get_connection()  # Получаем соединение и курсор
        yield conn, cur
    finally:
        close_connection(conn, cur) # Закрываем оба