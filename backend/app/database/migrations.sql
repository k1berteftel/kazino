CREATE DATABASE IF NOT EXISTS casino 
  CHARACTER SET utf8mb4
  COLLATE utf8mb4_unicode_ci;
-- Используем созданную базу
USE casino;

CREATE TABLE IF NOT EXISTS users (
    id INT AUTO_INCREMENT PRIMARY KEY,              -- Внутренний ID
    telegram_id BIGINT NOT NULL UNIQUE,             -- ID из Telegram
    username VARCHAR(32),                           -- Username в Telegram
    first_name VARCHAR(64),                         -- Имя пользователя
    registered_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,  -- Дата регистрации
    photo_file_id TEXT,                             -- file_id аватарки Telegram
    balance_tickets INT DEFAULT 0,                  -- Баланс билетов
    balance_stars INT DEFAULT 0,                    -- Баланс звёзд
    pending_stars INT DEFAULT 0,                    -- Баланс звёзд в обработке
    is_admin BOOLEAN DEFAULT FALSE                  -- Является ли админом
);
CREATE TABLE IF NOT EXISTS tasks (
  id INT AUTO_INCREMENT PRIMARY KEY,
  title VARCHAR(255) NOT NULL,
  reward_type ENUM('tickets', 'stars') NOT NULL,
  reward_amount INT NOT NULL DEFAULT 0,
  max_completions INT DEFAULT 1,
  channel VARCHAR(255) NULL,  -- Ссылка на канал/чат для подписки (одна строка)
  created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);
CREATE TABLE IF NOT EXISTS user_tasks (
    id INT AUTO_INCREMENT PRIMARY KEY,
    telegram_id BIGINT NOT NULL,
    task_id INT NOT NULL,
    completed_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,

    FOREIGN KEY (telegram_id) REFERENCES users(telegram_id) ON DELETE CASCADE,
    FOREIGN KEY (task_id) REFERENCES tasks(id) ON DELETE CASCADE,
    UNIQUE KEY uniq_user_task (telegram_id, task_id)   -- 🔒 запрет дублирования
);
CREATE TABLE IF NOT EXISTS items (
    id INT AUTO_INCREMENT PRIMARY KEY,
    name VARCHAR(64) NOT NULL UNIQUE,           -- Название предмета
    description TEXT,                           -- Описание предмета
    stars_value INT NOT NULL DEFAULT 0,         -- Стоимость в звёздах
    image_path VARCHAR(255)                     -- Путь к картинке
);
CREATE TABLE IF NOT EXISTS inventory (
    id INT AUTO_INCREMENT PRIMARY KEY,
    telegram_id BIGINT NOT NULL,                   -- Telegram ID пользователя
    item_id INT NOT NULL,                      -- ID предмета из таблицы items
    quantity INT DEFAULT 1,                    -- Сколько у него таких предметов

    FOREIGN KEY (item_id) REFERENCES items(id),
    FOREIGN KEY (telegram_id) REFERENCES users(telegram_id)
);
CREATE TABLE IF NOT EXISTS roulette_history (
  id INT AUTO_INCREMENT PRIMARY KEY,                           -- Внутренний ID записи
  telegram_id BIGINT NOT NULL,                                  -- Telegram ID пользователя
  roulette_type ENUM('free', 'Budget', 'Economy', 'Available') NOT NULL, -- Тип рулетки
  cost_stars INT DEFAULT NULL,                                  -- Стоимость в звёздах (может быть NULL, если не применяется)
  cost_tickets INT DEFAULT NULL,                                -- Стоимость в билетах (может быть NULL, если не применяется)
  item_won VARCHAR(128) DEFAULT NULL,                           -- Название выигранного предмета (NULL, если не выиграл)
  played_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,               -- Дата и время игры

  FOREIGN KEY (telegram_id) REFERENCES users(telegram_id) ON DELETE CASCADE -- Связь с пользователем, удаление при удалении пользователя
);
CREATE TABLE IF NOT EXISTS slot_machine_history (
  id INT AUTO_INCREMENT PRIMARY KEY,                           -- Внутренний ID записи
  telegram_id BIGINT NOT NULL,                                  -- Telegram ID пользователя
  cost_stars INT NOT NULL CHECK (cost_stars IN (39, 79, 149, 399)), -- Стоимость в звёздах (допустимые значения: 39, 79, 149, 399)
  
  left_reel VARCHAR(64) NOT NULL,                               -- Символ левого барабана -- Путь к картинке
  center_reel VARCHAR(64) NOT NULL,                             -- Символ центрального барабана -- Путь к картинке
  right_reel VARCHAR(64) NOT NULL,                              -- Символ правого барабана -- Путь к картинке

  won BOOLEAN NOT NULL,                                         -- Результат: выигрыш (TRUE) или проигрыш (FALSE)
  played_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,               -- Дата и время сыгранной игры

  FOREIGN KEY (telegram_id) REFERENCES users(telegram_id) ON DELETE CASCADE -- Связь с пользователем, удаление при удалении пользователя
);
CREATE TABLE IF NOT EXISTS promo_codes (
    id INT AUTO_INCREMENT PRIMARY KEY,
    code VARCHAR(64) UNIQUE NOT NULL,               -- Сам промокод
    max_activations INT NOT NULL,                   -- Максимальное количество активаций
    activated_telegram_ids TEXT,                    -- Список активировавших через запятую
    reward INT NOT NULL,                   -- Что даёт промокод (например: "15 звёзд", "1 билет", "скидка 50%")
    created_at DATETIME DEFAULT CURRENT_TIMESTAMP,  -- Дата создания
    exhausted_at DATETIME DEFAULT NULL              -- Дата, когда исчерпаны активации
);
CREATE TABLE IF NOT EXISTS mandatory_subscriptions (
  id SERIAL PRIMARY KEY, -- Уникальный идентификатор записи
  type TEXT CHECK (type IN ('channel', 'chat')) NOT NULL, -- Тип подписки (канал или чат)
  link TEXT NOT NULL, -- Ссылка на подписку
  username TEXT NOT NULL -- Имя канала или чата что бы бот по нему проверял подписку
);
CREATE TABLE IF NOT EXISTS users_referrals (
    telegram_id BIGINT PRIMARY KEY,  -- ID пользователя (пригласившего)
    referred_ids TEXT                -- Список ID приглашённых через запятую
);
CREATE TABLE IF NOT EXISTS roulette_types (
  id SERIAL PRIMARY KEY, -- Внутренний ID
  slug VARCHAR(50) UNIQUE NOT NULL, -- Уникальный идентификатор типа рулетки например: "free", "budget", "economy", "available" передаеться в rouletteId
  name VARCHAR(100) NOT NULL, -- Человекочитаемое название типа рулетки
  currency VARCHAR(20) NOT NULL CHECK (currency IN ('stars', 'tickets')), -- Валюта, используемая в рулетке (например: "tickets", "stars")
  price INT NOT NULL -- Стоимость участия в рулетке
);
CREATE TABLE IF NOT EXISTS roulette_items (
    id INT AUTO_INCREMENT PRIMARY KEY,
    roulette_slug VARCHAR(50) NOT NULL,
    item_id INT NOT NULL,
    weight INT NOT NULL DEFAULT 1,
    FOREIGN KEY (item_id) REFERENCES items(id) ON DELETE CASCADE,
    INDEX (roulette_slug),
    UNIQUE KEY unique_roulette_item (roulette_slug, item_id)
);
CREATE TABLE IF NOT EXISTS donations (
    id INT AUTO_INCREMENT PRIMARY KEY,
    user_id BIGINT NOT NULL,
    username VARCHAR(255),
    invoice_payload VARCHAR(255) NOT NULL,
    amount_stars INT NOT NULL,
    status ENUM('pending','paid','failed') DEFAULT 'pending',
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP
);
CREATE TABLE IF NOT EXISTS withdraw_requests (
  id BIGINT UNSIGNED NOT NULL AUTO_INCREMENT PRIMARY KEY,
  telegram_id BIGINT NOT NULL,
  amount INT NOT NULL,
  status ENUM('pending','approved','rejected') NOT NULL DEFAULT 'pending',
  created_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
  updated_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
  processed_at TIMESTAMP NULL,  -- Добавлено для маркировки времени обработки
  KEY idx_telegram_id (telegram_id),
  KEY idx_status (status),
  KEY idx_created_at (created_at)  -- Для сортировки заявок
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;
