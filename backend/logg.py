import logging
import urllib.parse
from aiogram import types

# Настроить логгер
def setup_logger(log_file: str = 'bot_log.txt', log_level: int = logging.INFO):
    """
    Настраивает логгер для записи в файл и вывода в консоль.
    
    :param log_file: Имя файла для записи логов.
    :param log_level: Уровень логирования (например, logging.DEBUG, logging.INFO).
    """
    logging.basicConfig(
        level=log_level,
        format='%(asctime)s - %(levelname)s - %(message)s',
        handlers=[
            logging.FileHandler(log_file, encoding='utf-8'),
            logging.StreamHandler()
        ]
    )
    logging.info("Логгер успешно настроен.")

# Логирование расшифрованного сообщения
async def log_message(encoded_message: str):
    """
    Логирует расшифрованное сообщение.
    
    :param encoded_message: URL-кодированное сообщение.
    """
    try:
        decoded_message = urllib.parse.unquote(encoded_message)
        # Поскольку логирование синхронно, можно просто использовать его в асинхронной функции
        logging.info(f"Отправка сообщения: {decoded_message}")
    except Exception as e:
        logging.error(f"Ошибка при расшифровке сообщения: {e}")


# Настроим логгер
setup_logger()  # Настройка логирования

