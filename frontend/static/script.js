// Класс для управления модальными окнами (регистрирует модалки, открывает/закрывает их)
class ModalManager {
    constructor() {
        this.modals = {};
    }

    register(modalSelector, openBtnSelector, closeOnOverlay = true) {
        const modal = document.querySelector(modalSelector);
        const openBtn = document.querySelector(openBtnSelector);
        if (!modal) {
            console.error(`[MODAL] ${modalSelector} not found`);
            return;
        }
        if (openBtn) {
            openBtn.addEventListener('click', () => this.open(modalSelector));
        }
        if (closeOnOverlay) {
            modal.addEventListener('click', (e) => {
                if (e.target === modal) this.close(modalSelector);
            });
        }
        this.modals[modalSelector] = modal;
    }

    open(modalSelector) {
        const modal = this.modals[modalSelector];
        if (modal) modal.classList.add('active');
    }

    close(modalSelector) {
        const modal = this.modals[modalSelector];
        if (modal) modal.classList.remove('active');
    }
}

// Класс для API-запросов (общий метод fetch с timeout и обработкой ошибок)
class ApiService {
    static async fetch(url, options = {}) {
        const controller = new AbortController();
        const timeoutId = setTimeout(() => controller.abort(), 5000);
        try {
            const resp = await fetch(url, { ...options, signal: controller.signal });
            if (!resp.ok) throw new Error(`Error ${resp.status}`);
            return await resp.json();
        } catch (err) {
            console.error(`[API] Fetch error: ${url}`, err);
            return null;
        } finally {
            clearTimeout(timeoutId);
        }
    }

    static async post(url, data = {}) {
        return this.fetch(url, {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify(data)
        });
    }
}

// Класс для управления WebSocket (подключение, обработка сообщений, переподключение с backoff)
class WebSocketManager {
    constructor(url, onMessage) {
        this.url = url;
        this.onMessage = onMessage;
        this.ws = null;
        this.reconnectAttempts = 0;
        this.maxAttempts = 5;
        this.baseDelay = 2000;
        this.connect();
    }

    connect() {
        if (this.reconnectAttempts >= this.maxAttempts) return;
        this.ws = new WebSocket(this.url);
        this.ws.onopen = () => {
            console.log("✅ WebSocket connected");
            this.reconnectAttempts = 0;
            this.ws.send(JSON.stringify({ action: "get_balance" }));
        };
        this.ws.onmessage = (event) => {
            try {
                this.onMessage(JSON.parse(event.data));
            } catch (err) {
                console.error("[WS] Parse error:", err);
            }
        };
        this.ws.onclose = () => {
            console.warn("⚠️ WebSocket closed. Reconnecting...");
            this.reconnectAttempts++;
            const delay = Math.min(this.baseDelay * Math.pow(2, this.reconnectAttempts), 30000);
            setTimeout(() => this.connect(), delay);
        };
        this.ws.onerror = (err) => {
            console.error("❌ WebSocket error:", err);
            this.ws.close();
        };
    }
}

// Основной класс приложения
class App {
    constructor() {
        this.tg = window.Telegram?.WebApp;
        this.telegramId = this.tg?.initDataUnsafe?.user?.id;
        this.modalManager = new ModalManager();
        this.wsManager = null;
        this.hasVisited = sessionStorage.getItem("hasVisited");
        this.spinning = false;
        this.selectedRoulette = null;
        this.initElements();
        this.selectedSpinCost = null;
    }

    initElements() {
        this.preloader = document.getElementById("preloader");
        this.app = document.getElementById("app");
        this.modal = document.getElementById("modal");
        this.modalContent = this.modal?.querySelector(".modal-content, .modal-contents");
        this.copyBtn = document.querySelector(".copy");
        this.notification = document.getElementById("copy-notification");
        this.linkBtn = document.querySelector(".link");
        this.confirmModal = document.getElementById("modal-confirm-roll");
        this.rouletteModal = document.getElementById("modal-rolling");
        this.confirmTitleSpan = this.confirmModal?.querySelector("h1 span");
        this.closeBtn = this.confirmModal?.querySelector("#close-modal");
        this.yesBtn = this.confirmModal?.querySelector("#yes-modal");
        this.rouletteItems = document.querySelectorAll(".roulette-free, .roulette-Budget, .roulette-Economy, .roulette-Available");
        this.topupBanner = document.getElementById("topup-banner") || this.createBanner();
        this.promoModal = document.querySelector('.promocode');
        this.promoButton = document.getElementById('promo-bth');
        this.addButton = document.querySelector('.add-btn');
        this.addModal = document.querySelector('.buy-stars-modal');
        this.applyPromoButton = document.querySelector('.apply-promocode');
        this.promoInput = document.getElementById('promo-input');
        this.outStars = document.getElementById("Out_stars");
        this.outStarsModal = document.querySelector(".withdraw-stars-modal");
        this.withdrawButton = document.querySelector(".withdraw-stars-button");
        this.withdrawInput = document.getElementById("withdraw-stars-input");
        this.buyStars = document.getElementById("buy_stars");
        this.ourChannel = document.getElementById("Our_channel");
        this.topUpBalance = document.getElementById("Top_up_balance");
        this.adminBtn = document.getElementById('admin-bth');
        this.inventoryBlock = document.getElementById('inventory');
        this.historyBlock = document.getElementById('histore');
        this.inventoryBtn = document.getElementById('inventory-bth');
        this.historyBtn = document.getElementById('history-bth');
        this.buyStarsButton = document.querySelector('.buy-stars-button');
        this.buyStarsInput = document.getElementById('buy-stars-input');
        this.friendBtn = document.getElementById("friend-btn");
        this.buttons = document.querySelectorAll(".roulette-container button[data-roulette-id]");
        this.spinButtons = document.querySelectorAll(".spin-btn");
        this.spinCrut = document.querySelector(".spin-crut");
        this.spinModal = document.querySelector(".spin-modal");
        this.list = this.spinModal?.querySelector(".slot-inner") || null;
        this.container = this.spinModal?.querySelector(".slot-column") || null;
        this.symbols = {
            "7": "/static/spins/7.png",
            "bar": "/static/spins/bar.png",
            "груша": "/static/spins/груша.png",
            "клубника": "/static/spins/клубника.png"
        };
    }

    createBanner() {
        const banner = document.createElement("div");
        banner.id = "topup-banner";
        banner.style.cssText = `
            position: fixed;
            top: -100px;
            left: 50%;
            transform: translateX(-50%);
            background: #e90000ff;
            color: #fff;
            padding: 12px 24px;
            border-radius: 10px;
            z-index: 1001;
            visibility: hidden;
            transition: top 0.4s ease, visibility 0.4s ease;
            font-size: 15px;
            font-weight: 500;
            text-align: center;
        `;
        document.body.appendChild(banner);
        return banner;
    }


    showBanner(text, duration = 5000) {
        this.topupBanner.textContent = text;
        this.topupBanner.style.visibility = "visible";
        this.topupBanner.style.top = "20px";
        this.topupBanner.style.zIndex = "100000"
        setTimeout(() => {
            this.topupBanner.style.top = "-100px";
            setTimeout(() => this.topupBanner.style.visibility = "hidden", 400);
        }, duration);
    }

    async init() {
        console.log(new Date().toISOString(), "[APP]", "Telegram.WebApp available?", !!this.tg, "telegramId:", this.telegramId);

        if (this.preloader) {
            this.preloader.style.display = "flex";
            this.preloader.style.visibility = "visible";
            this.preloader.style.opacity = "1";
        }
        if (this.app) {
            this.app.style.display = "none";
            this.app.style.opacity = "0";
        }

        this.modalManager.register('.promocode', '#promo-bth');
        this.modalManager.register('.buy-stars-modal', '.add-btn');
        this.modalManager.register('.withdraw-stars-modal', '#Out_stars');

        if (this.withdrawButton && this.withdrawInput) {
            this.withdrawButton.addEventListener('click', async () => {
                if (this.withdrawButton.disabled) return;
                this.withdrawButton.disabled = true;
                setTimeout(() => this.withdrawButton.disabled = false, 3000);

                const delta_stars = parseInt(this.withdrawInput.value, 10);
                if (isNaN(delta_stars) || delta_stars <= 0) {
                    this.showBanner("Введите корректное количество звёзд для вывода");
                    return;
                }

                const payload = { telegram_id: this.telegramId, delta_stars };
                try {
                    const data = await ApiService.fetch("/output_stars", {
                        method: "POST",
                        headers: { "Content-Type": "application/json" },
                        body: JSON.stringify(payload)
                    });

                    if (data && data.message) {
                        this.showBanner(data.message);
                        this.withdrawInput.value = "";
                        this.modalManager.close('.withdraw-stars-modal');
                    } else {
                        this.showBanner("Ошибка при выводе звёзд");
                    }
                } catch (err) {
                    console.error('[Withdraw] Ошибка:', err);
                    this.showBanner("Ошибка при выводе звёзд");
                }
            });
        }

        let rouletteData = {}, profileData = {}, historyData = {};
        try {
            [rouletteData, profileData, historyData] = await Promise.all([
                ApiService.fetch(`/users/roulettes?telegram_id=${this.telegramId}`),
                ApiService.fetch(`/profile?telegram_id=${this.telegramId}`),
                ApiService.fetch(`/history?telegram_id=${this.telegramId}`)
            ]);
        } catch (err) {
            console.error('[APP] Ошибка загрузки данных:', err);
            this.showBanner('Ошибка загрузки данных, попробуйте позже');
        }

        if (rouletteData) {
            this.updateUI(rouletteData);
            if (!rouletteData.signed && rouletteData.channels?.length) {
                this.showSubscriptionModal(rouletteData.channels);
            } else {
                this.hideSubscriptionModal();
            }
        }

        const combinedData = { ...rouletteData, ...profileData };
        this.updateProfileInfo(combinedData);
        localStorage.setItem('is_admin', combinedData.is_admin || 0);
        if (historyData) this.updateHistory(historyData);

        this.initWebSocket();
        this.initMenuNavigation();
        this.initDonate();
        this.initSpinHistory();
        this.attachSellHandlers(combinedData);
        this.attachReferralHandlers();
        this.attachRouletteHandlers();
        this.highlightFooter();
        this.bindSpecialButtons();
        this.activatePromo();
        this.initSpinButtons();
        this.initSpinPlay();
        this.loadTasks();

        const hidePreloader = () => {
            if (this.preloader && this.app) {
                this.preloader.style.transition = 'opacity 0.5s ease';
                this.preloader.style.opacity = '0';
                setTimeout(() => {
                    this.preloader.style.visibility = 'hidden';
                    this.preloader.style.display = 'none';
                    this.app.style.display = 'block';
                    this.app.style.transition = 'opacity 0.5s ease';
                    this.app.style.opacity = '1';
                    sessionStorage.setItem('hasVisited', 'true');
                }, 500);
            }
        };

        setTimeout(hidePreloader, this.hasVisited ? 0 : 1000);
        setTimeout(hidePreloader, 5000);
    }

    async activatePromo() {
        if (!this.applyPromoButton || !this.promoInput) return;

        this.applyPromoButton.addEventListener('click', async () => {
            if (this.applyPromoButton.disabled) return;
            this.applyPromoButton.disabled = true;

            const code = this.promoInput.value.trim();
            if (!code) {
                this.showBanner('Введите промокод');
                this.applyPromoButton.disabled = false;
                return;
            }

            if (!this.telegramId) {
                this.showBanner('Внутренняя ошибка: нет telegram_id');
                this.applyPromoButton.disabled = false;
                return;
            }

            const payload = {
                code,
                telegram_id: parseInt(this.telegramId, 10)
            };

            const url = '/activate_promocodes'; // или абсолютный URL, если нужно

            // универсальная функция извлечения сообщения об ошибке
            const extractErrorMessage = (body) => {
                if (!body) return null;
                if (typeof body === 'string') return body;
                // FastAPI обычно отдаёт { "detail": ... }
                if (body.detail) {
                    if (typeof body.detail === 'string') return body.detail;
                    // если detail — объект: { error: "..." } или { message: "..." }
                    if (typeof body.detail === 'object') {
                        return body.detail.error || body.detail.message || body.detail.detail || null;
                    }
                }
                return body.error || body.message || null;
            };

            try {
                console.info('[Promo] POST', url, payload);

                const res = await fetch(url, {
                    method: 'POST',
                    headers: { 'Content-Type': 'application/json', 'Accept': 'application/json' },
                    body: JSON.stringify(payload),
                    credentials: 'same-origin'
                });

                const contentType = res.headers.get('content-type') || '';
                let body = null;
                if (contentType.includes('application/json')) {
                    body = await res.json().catch(() => null);
                } else {
                    body = await res.text().catch(() => null);
                }

                console.info('[Promo] fetch status', res.status, 'body:', body);

                if (res.ok) {
                    // успех
                    if (body && body.message) {
                        this.showBanner(body.message);
                    } else {
                        this.showBanner('Промокод успешно активирован');
                    }
                    this.modalManager.close('.promocode');
                    this.promoInput.value = '';
                    return;
                }

                // обработка ошибок по статусу с вытаскиванием понятного сообщения
                const serverMsg = extractErrorMessage(body);

                if (res.status === 404) {
                    // А) явный промокод не найден (404) — показать понятный текст
                    this.showBanner(serverMsg || 'Промокод не найден');
                } else if (res.status === 400) {
                    // В) бизнес-ошибки: уже активирован / исчерпан
                    this.showBanner(serverMsg || 'Невозможно активировать промокод');
                } else if (res.status >= 500) {
                    this.showBanner('Внутренняя ошибка сервера');
                } else {
                    this.showBanner(serverMsg || `Ошибка ${res.status}`);
                }
            } catch (err) {
                console.error('[Promo] Ошибка при запросе:', err);
                this.showBanner('Ошибка сети или сервера');
            } finally {
                setTimeout(() => this.applyPromoButton.disabled = false, 1000);
            }
        });
    }

// загрузка и рендер заданий
async loadTasks() {
    this.taskInner = this.taskInner || document.querySelector('.task-inner');
    if (!this.taskInner) return;

    this.taskInner.innerHTML = '<div class="loading">Загрузка заданий...</div>';

    const url = `/tasks?telegram_id=${encodeURIComponent(this.telegramId)}`;
    console.log('[loadTasks] URL:', url);

    try {
        // Получаем данные
        let data = await ApiService.fetch(url).catch(() => null);
        if (!data) {
            const res = await fetch(url, { method: 'GET', headers: { 'Accept': 'application/json' }, credentials: 'same-origin' });
            data = await res.json().catch(() => null);
            if (!res.ok) throw new Error(data?.detail || `Ошибка ${res.status}`);
        }

        const tasks = data?.tasks || [];
        this.user = data?.user || {};

        this.taskInner.innerHTML = '';
        if (!tasks.length) {
            this.taskInner.innerHTML = `<div class="empty">Нет доступных заданий</div>`;
            return;
        }

        // Рисуем карточки
        tasks.forEach(task => {
            const card = document.createElement('div');
            card.className = 'tack';

            const info = document.createElement('div');
            info.className = 'task-info';

            // Заголовок
            const title = document.createElement('h2');
            title.textContent = task.title || 'Задание';

            // Подзаголовок с наградой
            const sub = document.createElement('p');
            sub.className = 'task-sub';
            sub.appendChild(document.createTextNode('За выполнение '));

            const reward = document.createElement('span');
            reward.className = 'reward';
            reward.textContent = String(task.reward_amount ?? '');

            const icon = document.createElement('img');
            icon.className = 'reward-icon';
            if (task.reward_type === 'stars') {
                icon.src = '/static/image/star.png';
                icon.alt = 'stars';
            } else {
                icon.src = '/static/image/ticket.png';
                icon.alt = 'ticket';
            }

            sub.appendChild(reward);
            sub.appendChild(document.createTextNode(' '));
            sub.appendChild(icon);

            info.appendChild(title);
            info.appendChild(sub);

            // Кнопка выполнения
            const btn = document.createElement('button');
            btn.className = 'task-btn-complete';
            btn.type = 'button';
            btn.textContent = 'выполнить';
            btn.dataset.taskId = task.id;

            btn.addEventListener('click', () => this.handleTaskClick(task, card, btn));

            card.appendChild(info);
            card.appendChild(btn);
            this.taskInner.appendChild(card);
        });

    } catch (err) {
        console.error('[loadTasks] Ошибка:', err);
        this.showBanner(err.message || 'Ошибка при загрузке заданий');
        this.taskInner.innerHTML = `<div class="empty">Ошибка при загрузке</div>`;
    }
}

// обработчик кнопки задания
async handleTaskClick(task, card, btn) {
    console.log("[handleTaskClick] task:", task);
    console.log("[handleTaskClick] this.telegramId:", this.telegramId);

    // 1. Открываем канал в новой вкладке
    if (task.channel) {
        console.log("[handleTaskClick] Открываю канал:", task.channel);
        window.open(task.channel, "_blank");
    }

    try {
        // 2. Отправляем запрос на выполнение задания
        const url = `/tasks/complete?telegram_id=${this.telegramId}&task_id=${task.id}`;
        console.log("[handleTaskClick] POST ->", url);

        const response = await fetch(url, { method: "POST" });
        const body = await response.json().catch(() => ({}));
        console.log("[handleTaskClick] response:", response.status, body);

        if (!response.ok) {
            this.showBanner(body.detail || "Не удалось выполнить задание");
            return;
        }

        this.showBanner(body.message || "Задание выполнено!");

        // можно обновить баланс
        if (body.balance_stars !== undefined) this.user.balance_stars = body.balance_stars;
        if (body.balance_tickets !== undefined) this.user.balance_tickets = body.balance_tickets;

    } catch (err) {
        console.error("Ошибка выполнения задания:", err);
        this.showBanner("Ошибка соединения с сервером");
    }
}


    updateUI(data) {
        const profileName = document.getElementById("profile-name");
        const balanceStars = document.getElementById("balance-stars");
        const balanceTickets = document.getElementById("balance-tickets");
        const profileAvatar = document.getElementById("profile-avatar");

        if (profileName) profileName.textContent = data.first_name || data.username || "Без имени";
        if (balanceStars) balanceStars.textContent = data.balance_stars ?? 0;
        if (balanceTickets) balanceTickets.textContent = data.balance_tickets ?? 0;
        if (profileAvatar) profileAvatar.src = (data.photo_url || "").trim() || "/static/image/default-avatar.png";
    }

    updateProfileInfo(data) {
        const ava = document.getElementById('ava');
        const username = document.getElementById('username');
        const userId = document.getElementById('user-id');
        const inventoryItems = document.querySelector('#inventory .inventory-items');
        const adminBtn = document.getElementById('admin-bth');

        if (ava) ava.src = data.photo_url || '/static/image/default-avatar.png';
        if (username) username.textContent = data.username || 'Не указано';
        if (userId) userId.textContent = `USER ID: ${data.telegram_id}`;
        if (inventoryItems) {
            if (!data.inventory || data.inventory.length === 0) {
                inventoryItems.innerHTML = `
                    <div id="empty-inventory-block" style="position: absolute; bottom: 250px; left: 50%; transform: translateX(-50%); text-align: center;">
                        <h1 id="empty-inventory-title" style="font-size: 24px; color: #fff; margin: 0 0 8px 0;">
                            Ваш инвентарь пуст
                        </h1>
                        <p id="empty-inventory-subtitle" style="font-size: 14px; color: #666; margin: 0;">
                            Нужно это исправить!
                        </p>
                    </div>
                `;
            } else {
                const fragment = document.createDocumentFragment();
                data.inventory.forEach(item => {
                    const div = document.createElement("div");
                    div.className = "item-card";
                   div.innerHTML = `
                    <div class="item-row">
                        <div class="quantity">${item.quantity}шт</div>
                        <img src="/static/${item.image_path}" alt="${item.name}" class="item-image">
                        <button class="sell-button">
                            Продать за ${item.stars_value} 
                            <img src="/static/image/star.png" alt="⭐" class="star-icon">
                        </button>
                        <button class="out-button">Вывести</button>
                    </div>
                `;
                    fragment.appendChild(div);
                });
                inventoryItems.appendChild(fragment);
            }
        }
        if (adminBtn) adminBtn.classList.toggle('hidden', data.is_admin !== 1);
    }

    updateHistory(data) {
    const historyItems = document.querySelector('#histore .history-items');

    if (!historyItems) return;

    // Очищаем старые записи перед добавлением новых
    historyItems.innerHTML = '';

    if (!data.roulette_history.length && !data.slot_machine_history.length) {
        historyItems.innerHTML = `
            <div id="story-start-block" style="position: absolute; bottom: 250px; left: 50%; transform: translateX(-50%); text-align: center; min-width: 400px;">
                <h1 id="story-start-title" style="font-size: 24px; color: #ffffff; margin: 0 0 10px 0;">
                    Ваша история только началась
                </h1>
                <p id="story-start-subtitle" style="font-size: 14px; color: rgba(255, 255, 255, 0.7); margin: 0;">
                    Впереди еще много интересного..
                </p>
            </div>
        `;
    } else {
        const fragment = document.createDocumentFragment();

        function formatDate(isoDate) {
            const date = new Date(isoDate);
            const day = String(date.getDate()).padStart(2, '0');
            const month = String(date.getMonth() + 1).padStart(2, '0');
            const year = date.getFullYear();
            return `${day}.${month}.${year}`;
        }

        data.roulette_history.forEach(item => {
            const div = document.createElement("div");
            const currencyImage = item.cost_tickets > 0 ? '/static/image/ticket.png' : '/static/image/star.png';
            div.className = "history-item roul-item";
            div.innerHTML = `
                <span class="roul-id">Рулетка <br>#${item.id}</span>
                <div class="type">
                    <span class="label">Тип:</span>
                    <span class="value">${item.type}</span>
                </div>
                <div class="purchase-info">
                    <span class="label">Цена:</span>
                    <span class="value">
                        ${item.cost_tickets || item.cost_stars}
                        <img src="${currencyImage}" alt="валюта" class="currency">
                    </span>
                </div>
                <div class="won">
                    <span class="label">Выиграно:</span>
                    <span class="value">${item.item_won}</span>
                </div>
                <div class="date">
                    <span class="label">Дата:</span>
                    <span class="value">${formatDate(item.played_at)}</span>
                </div>
            `;
            fragment.appendChild(div);
        });

        data.slot_machine_history.forEach(item => {
            const div = document.createElement("div");
            div.className = "history-item slot-item";
            div.innerHTML = `
                <span>Спин <br><span>#${item.id}</span></span>
                <span id="prc-container">
                    <span id="prc">Цена:</span>
                    <span class="price-value">${item.cost_stars} <img src="/static/image/star.png" alt="⭐" class="currency-icon"></span>
                </span>
                <div class="reels">
                    <img src="${item.left_reel}" alt="left" class="reel-image">
                    <img src="${item.center_reel}" alt="center" class="reel-image">
                    <img src="${item.right_reel}" alt="right" class="reel-image">
                </div>
                <span><span id="won">Выиграл: <br><span id="yes_or_no" class="${item.won ? 'won' : 'lost'}">${item.won ? 'Да' : 'Нет'}</span></span></span>
                <span><span class="date">Дата: <br>${formatDate(item.played_at)}</span></span>
            `;
            fragment.appendChild(div);
        });

        historyItems.appendChild(fragment);
    }
}


    initWebSocket() {
        this.wsManager = new WebSocketManager(`${location.protocol === "https:" ? "wss" : "ws"}://${location.host}/users/balance/${this.telegramId}`, (msg) => {
            const balanceStars = document.getElementById("balance-stars");
            const balanceTickets = document.getElementById("balance-tickets");
            if (msg.balance_stars !== undefined && balanceStars) balanceStars.textContent = msg.balance_stars;
            if (msg.balance_tickets !== undefined && balanceTickets) balanceTickets.textContent = msg.balance_tickets;
        });
    }

    initMenuNavigation() {
        if (this.inventoryBlock && this.historyBlock && this.inventoryBtn && this.historyBtn) {
            this.inventoryBlock.style.display = 'block';
            this.historyBlock.style.display = 'none';
            this.inventoryBtn.classList.add('active');
            this.historyBtn.classList.remove('active');

            this.inventoryBtn.addEventListener('click', () => {
                this.inventoryBlock.style.display = 'block';
                this.historyBlock.style.display = 'none';
                this.inventoryBtn.classList.add('active');
                this.historyBtn.classList.remove('active');
            });

            this.historyBtn.addEventListener('click', async () => {
                this.inventoryBlock.style.display = 'none';
                this.historyBlock.style.display = 'block';
                this.inventoryBtn.classList.remove('active');
                this.historyBtn.classList.add('active');
                const historyData = await ApiService.fetch(`/history?telegram_id=${this.telegramId}`);
                if (historyData) this.updateHistory(historyData);
            });
        }
    }

    initDonate() {
        if (this.buyStarsButton && this.buyStarsInput) {
            this.buyStarsInput.addEventListener("input", () => {
                let value = this.buyStarsInput.value.replace(/\D/g, "");
                if (!value) return this.buyStarsInput.value = "";
                let amount = parseInt(value, 10);
                if (amount > 15000) {
                    this.buyStarsInput.value = 15000;
                    this.showBanner("Нельзя ввести больше 15 000 звёзд");
                } else {
                    this.buyStarsInput.value = amount;
                }
            });

            this.buyStarsButton.addEventListener('click', async () => {
                const amount = parseInt(this.buyStarsInput.value, 10);
                if (!amount || amount < 1) return this.showBanner("Введите корректное количество звёзд");
                const data = await ApiService.fetch('/donate', {
                    method: 'POST',
                    body: JSON.stringify({
                        amount,
                        user_id: this.telegramId,
                        username: this.tg.initDataUnsafe?.user?.username || "unknown"
                    })
                });
                if (data && data.invoice_link) {
                    window.open(data.invoice_link, "_blank");
                    this.buyStarsInput.value = "";
                    this.modalManager.close('.buy-stars-modal');
                } else {
                    this.showBanner('Ошибка при создании доната');
                }
            });
        }
    }

    async fetchSpinData(page = 1, limit = 20) {
        try {
            return await ApiService.fetch(
                `/spin?telegram_id=${this.telegramId}&page=${page}&limit=${limit}`
            );
        } catch (e) {
            console.error("[Spin] Ошибка получения данных:", e);
            return null;
        }
    }

    async loadSpinHistory(page = 1) {
        const historyContainer = document.querySelector("#histore-spins .history-items");
        if (!historyContainer) return;

        if (this.isLoading) return;
        this.isLoading = true;

        try {
            const data = await this.fetchSpinData(page);
            if (data) {
                if (page === 1) historyContainer.innerHTML = "";
                data.slot_machine_history.forEach(item => {
                    if (!item.left_reel || !item.center_reel || !item.right_reel) return;
                    historyContainer.prepend(this.renderHistoryItem(item));
                });
                if (data.current_spin) {
                    this.renderCurrentSpin(data.current_spin);
                }
            }
        } finally {
            this.isLoading = false;
        }
    }

    renderCurrentSpin(currentSpin) {
        const reels = ["left_reel", "center_reel", "right_reel"];
        const columns = document.querySelectorAll(".slot-column .slot-inner");

        if (!currentSpin || columns.length < 3) {
            console.warn("[Spin] Нет данных для рендера current_spin");
            return;
        }

        reels.forEach((reelKey, index) => {
            const reel = currentSpin[reelKey];
            const column = columns[index];
            if (!column) return;

            column.innerHTML = "";
            reel.forEach(src => {
                const li = document.createElement("li");
                const img = document.createElement("img");
                img.src = src;
                li.appendChild(img);
                column.appendChild(li);
            });
        });
    }

    renderHistoryItem(item) {
        const currencyImage = "/static/image/star.png";
        const div = document.createElement("div");
        div.className = "history-item slot-item";
        div.innerHTML = `
            <span>Спин <br><span>#${item.id}</span></span>
            <span id="prc-container">
                <span id="prc">Цена:</span>
                <span class="price-value">${item.cost_stars}
                    <img src="${currencyImage}" alt="⭐" class="currency-icon">
                </span>
            </span>
            <div class="reels">
                <img src="${item.left_reel}" alt="left" class="reel-image">
                <img src="${item.center_reel}" alt="center" class="reel-image">
                <img src="${item.right_reel}" alt="right" class="reel-image">
            </div>
            <span>
                <span id="won">Выиграл: <br>
                    <span id="yes_or_no" class="${item.won ? 'won' : 'lost'}">
                        ${item.won ? 'Да' : 'Нет'}
                    </span>
                </span>
            </span>
            <span>
                <span class="date">Дата: <br>${this.formatDate(item.played_at)}</span>
            </span>
        `;
        return div;
    }

    formatDate(dateString) {
        const d = new Date(dateString);
        const months = [
            "Января", "Февраля", "Марта", "Апреля", "Мая", "Июня",
            "Июля", "Августа", "Сентября", "Октября", "Ноября", "Декабря"
        ];
        return `${d.getDate()} ${months[d.getMonth()]}<br>${String(d.getHours()).padStart(2, '0')}:${String(d.getMinutes()).padStart(2, '0')}`;
    }

    setupSpinSocket() {
        const historyContainer = document.querySelector("#histore-spins .history-items");
        if (!historyContainer) return;

        const MAX_RECONNECT_ATTEMPTS = 5;
        const BASE_RECONNECT_DELAY = 2000;
        let reconnectAttempts = 0;

        const connect = () => {
            if (reconnectAttempts >= MAX_RECONNECT_ATTEMPTS) return;

            const protocol = window.location.protocol === "https:" ? "wss" : "ws";
            const socket = new WebSocket(`${protocol}://${window.location.host}/ws/history/spins`);

            socket.onopen = () => reconnectAttempts = 0;

            socket.onmessage = (event) => {
                const item = JSON.parse(event.data);
                if (!item.left_reel || !item.center_reel || !item.right_reel) return;
                historyContainer.prepend(this.renderHistoryItem(item));
            };

            socket.onclose = () => {
                reconnectAttempts++;
                const delay = Math.min(BASE_RECONNECT_DELAY * Math.pow(2, reconnectAttempts), 30000);
                setTimeout(connect, delay);
            };

            socket.onerror = () => socket.close();
        };

        connect();
    }

    initSpinHistory() {
        this.loadSpinHistory();
        this.setupSpinSocket();
    }

attachSellHandlers(data) {
    const inventoryBlock = document.getElementById('inventory');
    if (!inventoryBlock || inventoryBlock.style.visibility === 'hidden' || inventoryBlock.style.display === 'none') {
        console.log('[SellHandlers] Страница инвентаря не активна, пропускаем привязку обработчиков');
        return;
    }

    const sellButtons = document.querySelectorAll(".sell-button");
    const outButtons = document.querySelectorAll(".out-button"); // Добавили селектор для кнопок вывода

    if (!data?.inventory || !sellButtons.length || !outButtons.length) {
        console.error('[SellHandlers] Данные инвентаря или кнопки отсутствуют', { inventory: data?.inventory, sellButtonCount: sellButtons.length, outButtonCount: outButtons.length });
        this.showBanner('Ошибка: данные инвентаря недоступны');
        return;
    }

    // Обработчики для кнопок продажи
    sellButtons.forEach((btn, index) => {
        const item = data.inventory[index];
        if (!item?.item_id || !item.name || !item.stars_value) {
            console.error(`[SellHandlers] Некорректные данные предмета на индексе ${index}`, item);
            this.showBanner('Ошибка: некорректные данные предмета');
            return;
        }

        btn.addEventListener('click', async () => {
            if (btn.disabled) return;
            btn.disabled = true;

            const payload = {
                telegram_id: this.telegramId,
                item_id: parseInt(item.item_id, 10),
                item_name: item.name.trim(),
                stars_value: parseInt(item.stars_value, 10)
            };

            console.log('[SellHandlers] Отправляем на сервер /sell_gifts:', payload);

            if (!payload.telegram_id || isNaN(payload.item_id) || !payload.item_name || isNaN(payload.stars_value)) {
                console.error('[SellHandlers] Неверный формат payload:', payload);
                this.showBanner('Ошибка: неверные данные для продажи');
                btn.disabled = false;
                return;
            }

            try {
                const respData = await ApiService.fetch("/sell_gifts", {
                    method: "POST",
                    headers: { "Content-Type": "application/json" },
                    body: JSON.stringify(payload)
                });

                if (respData) {
                    this.showBanner(respData.message || `Вы успешно продали ${item.name}`);
                    setTimeout(() => location.reload(), 800);
                } else {
                    console.error('[SellHandlers] Ответ от сервера пустой или некорректный:', respData);
                    this.showBanner('Ошибка при продаже подарка');
                    btn.disabled = false;
                }
            } catch (error) {
                console.error('[SellHandlers] Ошибка при продаже:', error, 'Payload:', payload);
                const errorMessage = error?.response?.data?.message || 'Ошибка при продаже подарка';
                this.showBanner(errorMessage);
                btn.disabled = false;
            }
        }, { once: false });
    });

    // Обработчики для кнопок вывода (новая логика для /out_gifts)
    outButtons.forEach((btn, index) => {
        const item = data.inventory[index];
        let isProcessing = false; // флаг для этого btn

        btn.addEventListener('click', async () => {
            if (isProcessing || btn.disabled) return;

            isProcessing = true;
            btn.disabled = true;

            const payload = {
                telegram_id: this.telegramId,
                item_id: parseInt(item.item_id, 10)
            };

            try {
                const respData = await ApiService.fetch("/out_gifts", {
                    method: "POST",
                    headers: { "Content-Type": "application/json" },
                    body: JSON.stringify(payload)
                });

                if (respData) {
                    this.showBanner(respData.message || `Заявка на вывод ${item.name} отправлена админу`);
                    setTimeout(() => location.reload(), 800);
                } else {
                    this.showBanner('Ошибка при выводе подарка');
                    btn.disabled = false;
                    isProcessing = false;
                }
            } catch (error) {
                console.error('[OutHandlers] Ошибка при выводе:', error, 'Payload:', payload);
                const errorMessage = error?.response?.data?.message || 'Ошибка при выводе подарка';
                this.showBanner(errorMessage);
                btn.disabled = false;
                isProcessing = false;
            }
        });
    });
}

    attachReferralHandlers() {
        if (this.copyBtn) this.copyBtn.addEventListener("click", async () => {
            const data = await ApiService.fetch(`/referral_link?telegram_id=${this.telegramId}`);
            if (data && data.referral_link) {
                await navigator.clipboard.writeText(data.referral_link);
                this.notification.style.opacity = "1";
                this.notification.style.pointerEvents = "auto";
                setTimeout(() => {
                    this.notification.style.opacity = "0";
                    this.notification.style.pointerEvents = "none";
                }, 2500);
            }
        });
        if (this.linkBtn) this.linkBtn.addEventListener("click", async () => {
            const data = await ApiService.fetch(`/referral_link?telegram_id=${this.telegramId}`);
            if (data && data.referral_link) {
                const inviteText = "Заходи и получай награды!";
                const shareLink = `https://t.me/share/url?url=${encodeURIComponent(data.referral_link)}&text=${encodeURIComponent(inviteText)}`;
                window.location.href = shareLink;
            }
        });
    }

  attachRouletteHandlers() {
    if (this.buttons && this.confirmModal && this.closeBtn && this.yesBtn) {
        this.buttons.forEach(button => {
            button.addEventListener("click", async () => {
                if (button.disabled || this.spinning) return;
                button.disabled = true;
                const rouletteId = button.dataset.rouletteId;
                const data = await ApiService.fetch(`/roulette/select?telegram_id=${this.telegramId}&rouletteId=${rouletteId}`);
                if (data) {
                    this.selectedRoulette = data;
                    if (this.confirmTitleSpan) this.confirmTitleSpan.textContent = data.name;
                    this.yesBtn.textContent = `Да, ${data.price} ${data.currency}`;
                    this.confirmModal.classList.add("show");
                }
                setTimeout(() => (button.disabled = false), 2000);
            });
        });

        this.closeBtn.addEventListener("click", () => {
            this.confirmModal.classList.remove("show");
            this.selectedRoulette = null;
        });

        // ---- обновлённый слушатель ----
        this.yesBtn.addEventListener("click", async () => {
            if (!this.selectedRoulette || this.spinning || !this.rouletteModal) return;
            this.spinning = true;
            this.yesBtn.disabled = true;

            try {
                const url = `/roulette/play?telegram_id=${this.telegramId}&rouletteId=${encodeURIComponent(this.selectedRoulette.slug)}`;
                const res = await fetch(url, { method: "POST", headers: { "Accept": "application/json" } });

                // попытка распарсить ответ как JSON, иначе — как текст
                const contentType = res.headers.get("content-type") || "";
                let body = null;
                if (contentType.includes("application/json")) {
                    body = await res.json().catch(() => null);
                } else {
                    body = await res.text().catch(() => null);
                }

                if (res.ok) {
                    // успешный ответ: ожидаем { item_image: "..." }
                    const itemImage = body && body.item_image ? body.item_image : null;
                    if (itemImage) {
                        this.generateRouletteItems(this.selectedRoulette.image_paths, itemImage);
                        this.confirmModal.classList.remove("show");
                        this.rouletteModal.classList.add("show");
                        this.scrollToWinItem(16);
                    } else {
                        // Нет item_image — считаем это ошибкой сервера
                        this.showBanner("Ошибка сервера");
                        this.spinning = false;
                    }
                } else {
                    // Не-2xx ответ: если сервер прислал детализированную ошибку (FastAPI -> {"detail": "..."}), покажем её
                    let message = null;
                    if (body) {
                        if (typeof body === "object") {
                            message = body.detail || body.message || body.error || null;
                        } else if (typeof body === "string" && body.trim().length) {
                            message = body;
                        }
                    }
                    // Только если есть понятное сообщение от сервера — показываем его, иначе общая ошибка
                    if (message) this.showBanner(message);
                    else this.showBanner("Ошибка сервера");
                    this.spinning = false;
                }
            } catch (err) {
                console.error("Ошибка при запросе /roulette/play:", err);
                this.showBanner("Ошибка сети или сервера");
                this.spinning = false;
            } finally {
                // всегда разблокируем кнопку
                this.yesBtn.disabled = false;
            }
        });
    }
}


    generateRouletteItems(images, winningImage) {
        const list = this.rouletteModal?.querySelector(".roulette-items");
        if (!list) {
            console.warn("[Roulette] List container not found");
            return;
        }
        list.innerHTML = "";
        const pool = images.filter(p => p !== winningImage);
        const fragment = document.createDocumentFragment();
        for (let i = 0; i < 31; i++) {
            const li = document.createElement("li");
            li.className = "roulette-item";
            const img = document.createElement("img");
            if (i === 15) {
                img.src = `/static/${winningImage}`;
                li.classList.add("win-slot");
            } else {
                img.src = `/static/${pool[Math.floor(Math.random() * pool.length)] || images[0]}`;
            }
            li.appendChild(img);
            fragment.appendChild(li);
        }
        list.appendChild(fragment);
        // Сбрасываем позицию и скрываем кнопку "Забрать"
        list.style.transition = 'none';
        list.style.transform = 'translateX(0)';
        const claimBtn = this.rouletteModal?.querySelector("#claim-item-btn");
        if (claimBtn) {
            claimBtn.style.display = "none";
        }
    }

    scrollToWinItem(winIndex) {
    const list = this.rouletteModal?.querySelector(".roulette-items");
    const container = this.rouletteModal?.querySelector(".modal-roll-animation");
    if (!list || !container) {
        console.warn("[Roulette] List or container not found");
        this.spinning = false;
        return;
    }

    const items = list.children;
    const target = items[winIndex - 1];
    if (!target) {
        console.warn("[Roulette] Target item not found");
        this.spinning = false;
        return;
    }

    const itemWidth = target.offsetWidth;
    const initialOffset = itemWidth * 10; // Сдвигаем на 10 элементов влево для старта
    const targetCenter = target.offsetLeft + itemWidth / 2;
    const containerCenter = container.clientWidth / 2;
    const randomOffset = Math.floor(Math.random() * 21) - 10;
    const translate = Math.max(0, targetCenter - containerCenter + randomOffset);

    // Сбрасываем позицию
    list.style.transition = 'none';
    list.style.transform = `translateX(${initialOffset}px)`;

    // Устанавливаем начальную прозрачность кнопки
    const claimBtn = this.rouletteModal?.querySelector("#claim-item-btn");
    if (claimBtn) {
        claimBtn.style.display = "none";
        claimBtn.style.opacity = "0";
        claimBtn.style.transition = "opacity 0.5s ease";
    }

    // Запускаем анимацию
    setTimeout(() => {
        list.style.transition = 'transform 6s cubic-bezier(0.25, 0.8, 0.25, 1)';
        list.style.transform = `translateX(-${translate}px)`;
    }, 50);

    // Обработчик завершения анимации
    const onTransitionEnd = () => {
        if (claimBtn) {
            claimBtn.style.display = "block";
            setTimeout(() => {
                claimBtn.style.opacity = "1"; // Плавное появление кнопки
            }, 10);
            claimBtn.addEventListener("click", () => {
                this.rouletteModal.classList.remove("show");
                this.spinning = false;
            }, { once: true });
        } else {
            console.warn("[Roulette] Claim button not found");
            this.spinning = false;
        }
        list.removeEventListener("transitionend", onTransitionEnd);
    };
    list.addEventListener("transitionend", onTransitionEnd, { once: true });
}

    showSubscriptionModal(channels) {
        if (this.modal) this.modal.classList.add("show");
        const joinTelegramBtn = document.getElementById("join-telegram");
        const joinGroupBtn = document.getElementById("join-grop");
        const proverkaBtn = document.getElementById("proverka-btn");

        if (joinTelegramBtn && channels[0]) {
            joinTelegramBtn.addEventListener("click", () => {
                if (this.tg) this.tg.openLink(`https://t.me/${channels[0].username}`);
                else window.open(`https://t.me/${channels[0].username}`, "_blank");
            });
        }
        if (joinGroupBtn && channels[1]) {
            joinGroupBtn.addEventListener("click", () => {
                if (this.tg) this.tg.openLink(`https://t.me/${channels[1].username}`);
                else window.open(`https://t.me/${channels[1].username}`, "_blank");
            });
        }
        if (proverkaBtn) {
            proverkaBtn.addEventListener("click", async () => {
                const data = await ApiService.fetch(`/users/roulettes?telegram_id=${this.telegramId}`);
                if (data && data.signed) {
                    this.hideSubscriptionModal();
                } else {
                    this.showBanner("Пожалуйста, подпишитесь на все каналы!");
                }
            });
        }
    }

    hideSubscriptionModal() {
        if (this.modal) this.modal.classList.remove("show");
    }

    highlightFooter() {
        const currentPath = window.location.pathname.split("/").pop();
        document.querySelectorAll(".footer-item").forEach(item => {
            const itemPath = (item.getAttribute("href") || "").split("?")[0];
            item.classList.toggle("active", itemPath === currentPath);
        });
    }

bindSpecialButtons() {
    if (this.buyStars) {
        this.buyStars.addEventListener("click", () => {
            window.open("https://t.me/TrustStarsBot", "_blank");
        });
    }

    if (this.friendBtn) {
        this.friendBtn.addEventListener("click", () => {
            window.open("https://t.me/TrustStarsBot", "_blank");
        });
    }

    if (this.topUpBalance) {
        this.topUpBalance.addEventListener("click", () => {
            this.showBanner("Нажмите на + в шапке, чтобы пополнить баланс");
        });
    }

    if (this.ourChannel) {
        this.ourChannel.addEventListener("click", () => {
            window.open("https://t.me/TrustGiftNews", "_blank");
        });
    }

if (this.adminBtn) {
    this.adminBtn.addEventListener("click", () => {
        const message = `Чтобы открыть админку, перейдите в @GiftsTrustBot и отправьте команду:\n\n/admpanel`;
        this.showBanner(message); // если у тебя уже есть функция для баннеров
        // или можно просто alert
        // alert(message);
    });
}



}









    async performSpin() {
        const price = parseInt(this.spinCrut.dataset.price, 10);
        if (!price) {
            console.warn("[Spin] Цена не указана");
            return;
        }

        try {
            const res = await ApiService.post("/spin_play", {
                telegram_id: this.telegramId,
                cost: price
            });

            if (res.error) {
                this.showBanner(res.message);
                return;
            }

            console.log("[Spin] Данные от API:", res);

            this.lastSpinResult = {
                reels: res.reels,
                won: res.won,
                reward: res.reward
            };

            const columns = document.querySelectorAll(".slot-column .slot-inner");
            const pool = Object.values(this.symbols || {});
            const finalSymbols = [res.reels.left, res.reels.center, res.reels.right];

            await Promise.all(
                Array.from(columns).map((col, i) =>
                    this.generateSpinsItems(col, pool, finalSymbols[i])
                )
            );

            if (this.spinModal) this.spinModal.classList.add("show");

            await this.scrollToWinSpinItems(16);

            setTimeout(() => {
                if (this.lastSpinResult.won && this.lastSpinResult.reward) {
                    this.showWinOverlay(this.lastSpinResult);
                } else {
                    console.log("[Spin] Выигрыша нет");
                }
            }, 1000);

        } catch (e) {
            console.error("[Spin] Ошибка:", e);
            this.showBanner(e.message || "Ошибка при запуске спина");
        }
    }

    initSpinButtons() {
        // Ноды (подстраховка если не были сохранены)
        this.spinCrut    = this.spinCrut || document.querySelector(".spin-crut");
        this.spinButtons = this.spinButtons?.length ? this.spinButtons
                        : Array.from(document.querySelectorAll("[data-spin]"));

        console.groupCollapsed("[Init] initSpinButtons");
        console.log("spinCrut:", this.spinCrut);
        console.log("spinButtons count:", this.spinButtons?.length || 0);
        console.groupEnd();

        if (!this.spinCrut || !this.spinButtons || !this.spinButtons.length) {
            console.error("[Init] Нет spinCrut или кнопок со ставками");
            return;
        }

        // Единый флаг состояния (совместим с твоим initSpinPlay, где используется this.spinning)
        if (typeof this.spinning !== "boolean") this.spinning = false;

        // Анти-даблклик на spin-crut
        const ANTIDBL_MS = 1500;
        this._spinClickCooldownUntil = 0;

        // Стартовое состояние главной кнопки
        this.spinCrut.classList.add("inactive");
        this.spinCrut.innerText = "Выберите цену";

        // Гейт нажатия по spin-crut (ставим capture: true, чтобы отрубать другие обработчики, если нельзя)
        this.spinCrut.addEventListener("click", (e) => {
            const now = Date.now();
            const inactive = this.spinCrut.classList.contains("inactive");
            const cooldownLeft = Math.max(0, this._spinClickCooldownUntil - now);

            console.log("[SpinCrutClick] state:", {
                inactive, spinning: this.spinning, disabled: this.spinCrut.disabled, cooldownLeft
            });

            // 1) нет ставки
            if (inactive) {
                e.preventDefault();
                e.stopImmediatePropagation();
                console.warn("[SpinCrutClick] Кнопка неактивна — ставка не выбрана");
                this.showBanner("Сначала выберите ставку!", 2500);
                return;
            }

            // 2) уже крутится
            if (this.spinning) {
                e.preventDefault();
                e.stopImmediatePropagation();
                console.warn("[SpinCrutClick] Спин уже крутится — глушу клик");
                this.showBanner("Воу-воу, полегче! Спин уже крутится 🔄", 2500);
                return;
            }

            // 3) анти-даблклик
            if (now < this._spinClickCooldownUntil) {
                e.preventDefault();
                e.stopImmediatePropagation();
                console.warn(`[SpinCrutClick] Анти-даблклик: осталось ${cooldownLeft}мс`);
                this.showBanner("Подождите чуть-чуть…", 1200);
                return;
            }

            // Пропускаем событие дальше (до твоего initSpinPlay), но сразу ставим локальную защиту
            this._spinClickCooldownUntil = now + ANTIDBL_MS;
            this.spinCrut.disabled = true;
            console.log("[SpinCrutClick] Пропускаю к initSpinPlay. Включил локальный cooldown на", ANTIDBL_MS, "мс");

            // Вернём возможность нажимать спустя анти-дабл период
            setTimeout(() => {
                this.spinCrut.disabled = false;
                console.log("[SpinCrutClick] Cooldown окончен, кнопка разблокирована");
            }, ANTIDBL_MS);
            // ВАЖНО: НЕ вызываем performSpin/инициацию здесь — это делает твой initSpinPlay
        }, { capture: true });

        // Обработчики кнопок ставок
        this.spinButtons.forEach((btn, idx) => {
            btn.addEventListener("click", () => {
                const raw = btn.getAttribute("data-spin");
                console.log(`[StakeClick#${idx}] data-spin:`, raw, "spinning:", this.spinning);

                if (this.spinning) {
                    console.warn(`[StakeClick#${idx}] Спин крутится — менять ставку нельзя`);
                    this.showBanner("Спин крутится — смена ставки недоступна ⚠️", 2000);
                    return;
                }

                if (!raw) {
                    console.error(`[StakeClick#${idx}] Нет атрибута data-spin`);
                    this.showBanner("Ошибка: у кнопки нет data-spin", 3000);
                    return;
                }

                const numeric = raw.replace(/\D/g, "");
                if (!numeric) {
                    console.error(`[StakeClick#${idx}] В data-spin нет чисел:`, raw);
                    this.showBanner("Ошибка: цена не содержит числа", 3000);
                    return;
                }

                // UI обновление
                this.spinButtons.forEach(b => b.classList.remove("active"));
                btn.classList.add("active");

                this.spinCrut.dataset.price = numeric;
                this.spinCrut.innerText = `Крутить за ${raw}`;
                this.spinCrut.classList.remove("inactive");

                console.log(`[StakeClick#${idx}] Выбрана ставка:`, { display: raw, numeric });
            });
        });

        console.log("[Init] initSpinButtons готов. Ждём клика по .spin-crut → дальше отработает initSpinPlay");
    }

    generateSpinsItems(list, pool, finalSymbol) {
        if (!list || !pool.length) return;

        list.innerHTML = "";
        const fragment = document.createDocumentFragment();

        // 15 случайных до выигрыша
        for (let i = 0; i < 15; i++) {
            const li = document.createElement("li");
            const img = document.createElement("img");
            img.src = pool[Math.floor(Math.random() * pool.length)];
            li.appendChild(img);
            fragment.appendChild(li);
        }

        // 16-й элемент - выигрышный
        const liWin = document.createElement("li");
        const imgWin = document.createElement("img");
        imgWin.src = finalSymbol;
        liWin.appendChild(imgWin);
        fragment.appendChild(liWin);

        // 15 случайных после
        for (let i = 0; i < 15; i++) {
            const li = document.createElement("li");
            const img = document.createElement("img");
            img.src = pool[Math.floor(Math.random() * pool.length)];
            li.appendChild(img);
            fragment.appendChild(li);
        }

        list.appendChild(fragment);

        // Сбрасываем трансформацию
        list.style.transition = "none";
        list.style.transform = "translateY(0)";
        list.style.opacity = "1";
        list.style.display = "flex";
    }

    async scrollToWinSpinItems(winIndex = 16) {
    const columns = document.querySelectorAll(".slot-column .slot-inner");
    if (!columns.length) return;

    // Большая коллекция кривых для экспериментов (50+ штук)
    const bezierCurves = [
        "cubic-bezier(0.25, 0.1, 0.25, 1)",   // ease (стандарт)
        "cubic-bezier(0.42, 0, 1, 1)",        // ease-in
        "cubic-bezier(0, 0, 0.58, 1)",        // ease-out
        "cubic-bezier(0.42, 0, 0.58, 1)",     // ease-in-out

        "cubic-bezier(0.77, 1.5, 0.23, 1)",   // лёгкая пружинка
        "cubic-bezier(0.34, 1.56, 0.64, 1)",  // выстрел с замедлением
        "cubic-bezier(0.68, -0.55, 0.27, 1.55)", // bounce-like
        "cubic-bezier(0.55, 1.6, 0.2, 1)",    // мягкая пружинка
        "cubic-bezier(0.3, -0.5, 0.7, 1.5)",  // агрессивный отскок
        "cubic-bezier(0.15, 1.4, 0.6, 1)",    // овердрайв

        "cubic-bezier(0.86, 0, 0.07, 1)",     // easeInOutQuart
        "cubic-bezier(0.95, 0.05, 0.795, 0.035)", // easeInQuint
        "cubic-bezier(0.23, 1, 0.32, 1)",     // easeOutCubic
        "cubic-bezier(0.445, 0.05, 0.55, 0.95)", // easeInOutSine
        "cubic-bezier(0.165, 0.84, 0.44, 1)", // easeOutQuart
        "cubic-bezier(0.68, -0.6, 0.32, 1.6)", // crazy bounce
        "cubic-bezier(0.25, 1, 0.5, 1)",      // easeOutExpo
        "cubic-bezier(0.76, 0, 0.24, 1)",     // easeInOutCirc
        "cubic-bezier(0.47, 0, 0.745, 0.715)", // easeInSine
        "cubic-bezier(0.39, 0.575, 0.565, 1)", // easeOutSine

        "cubic-bezier(0.37, -0.2, 0.6, 1.5)", // эластичный старт
        "cubic-bezier(0.2, 1.8, 0.2, 1)",     // сильная пружина
        "cubic-bezier(0.5, 1.5, 0.5, 1)",     // двойной bounce
        "cubic-bezier(0.8, -0.5, 0.2, 1.4)",  // резкий перелёт
        "cubic-bezier(0.2, -0.3, 0.8, 1.3)",  // упругая
        "cubic-bezier(0.6, -0.3, 0.4, 1.3)",  // мягкий перелёт
        "cubic-bezier(0.9, 0.1, 0.1, 0.9)",   // экспоненциальная
        "cubic-bezier(0.25, 1, 0.5, 1)",      // плавный овершут
        "cubic-bezier(0.75, -0.5, 0.25, 1.5)", // жёсткая пружина
        "cubic-bezier(0.1, 0.9, 0.2, 1)",     // мягкая ease-out

        "cubic-bezier(0.33, 1, 0.68, 1)",     // быстрый старт → мягкая остановка
        "cubic-bezier(0.9, 0, 0.1, 1)",       // зеркалка
        "cubic-bezier(0.5, -1, 0.5, 2)",      // безумный bounce
        "cubic-bezier(0.45, 0.05, 0.55, 0.95)", // classic smooth
        "cubic-bezier(0.25, 0.46, 0.45, 0.94)", // easeInQuad
        "cubic-bezier(0.55, 0.085, 0.68, 0.53)", // easeInCubic
        "cubic-bezier(0.55, 0.055, 0.675, 0.19)", // easeInQuart
        "cubic-bezier(0.895, 0.03, 0.685, 0.22)", // easeInBack
        "cubic-bezier(0.6, -0.28, 0.735, 0.045)", // easeInBack strong
        "cubic-bezier(0.175, 0.885, 0.32, 1.275)", // easeOutBack

        "cubic-bezier(0.68, -0.75, 0.265, 1.55)", // super elastic
        "cubic-bezier(0.77, 0, 0.175, 1)",    // easeInOutBack
        "cubic-bezier(0.5, 1.25, 0.75, 1)",   // лёгкий перелёт вверх
        "cubic-bezier(0.35, -0.35, 0.65, 1.35)", // симметричный bounce
        "cubic-bezier(0.7, -0.6, 0.3, 1.6)",  // жёсткий овершут
        "cubic-bezier(0.25, 1.25, 0.5, 1)",   // короткий bounce
        "cubic-bezier(0.4, 0, 0.2, 1)",       // sharp ease
        "cubic-bezier(0.2, 0.8, 0.2, 1)",     // мягкий ease-in
        "cubic-bezier(0.1, 1.2, 0.3, 1)",     // затухающая пружина
        "cubic-bezier(0.9, -0.3, 0.1, 1.3)",  // перевал
        "cubic-bezier(0.45, 1.6, 0.55, 1)"    // долгий bounce
    ];

    // Функция выбора случайной кривой
    function getRandomCurve() {
        return bezierCurves[Math.floor(Math.random() * bezierCurves.length)];
    }


    const itemHeight = 180;
    const gap = 10;
    const containerHeight = 360;

    for (const [index, list] of Array.from(columns).entries()) {
        const items = list.children;
        if (!items.length) continue;

        const target = items[winIndex - 1];
        if (!target) continue;

        // чтобы выигрышный был по центру
        const translate = (itemHeight + gap) - (containerHeight - itemHeight) / 1;

        // стартовое положение
        list.style.transition = "none";
        list.style.transform = `translateY(2700px)`;
        list.style.opacity = "1";
        list.style.display = "flex";

        await new Promise(resolve => requestAnimationFrame(resolve));

                // Анимация
        setTimeout(() => {
            const curve = getRandomCurve(); // выбираем рандом
            console.log(`[Spin] Используем кривую: ${curve}`);
            
            list.style.transition = `transform ${6 + index * 0.5}s ${curve}`;
            list.style.transform = `translateY(-${translate}px)`;
        }, 50 + index * 150);
    }

    // обработчик конца анимации для последнего барабана
    const lastColumn = columns[columns.length - 1];
    if (lastColumn) {
        const onTransitionEnd = () => {
            this.spinning = false;
            if (this.spinModal) this.spinModal.classList.remove("show");
            console.log("[Spin] Анимация завершена, выигрышный элемент центрирован");

            // через 1 сек показываем оверлей
            setTimeout(() => {
                if (typeof this.showWinOverlay === "function") {
                    this.showWinOverlay();
                }
            }, 1000);

            lastColumn.removeEventListener("transitionend", onTransitionEnd);
        };
        lastColumn.addEventListener("transitionend", onTransitionEnd, { once: true });
    }
    }

    showWinOverlay() {
        const res = this.lastSpinResult;
        console.log("[Overlay] Вызов showWinOverlay с результатом:", res);

        if (!res) {
            console.warn("[Overlay] lastSpinResult отсутствует");
            return;
        }
        if (!res.won) {
            console.warn("[Overlay] Результат есть, но won = false");
            return;
        }
        if (!res.reward) {
            console.warn("[Overlay] Нет reward в результате:", res);
            return;
        }

        const overlay  = document.getElementById("rewardOverlay");
        const rewardImg = document.getElementById("rewardImg");
        const takeBtn  = document.getElementById("takeRewardBtn");

        if (!overlay) console.error("[Overlay] Не найден элемент #rewardOverlay");
        if (!rewardImg) console.error("[Overlay] Не найден элемент #rewardImg");
        if (!takeBtn) console.warn("[Overlay] Не найден элемент #takeRewardBtn");

        // Бек может прислать "/static/..." или "items/..."
        const rewardPath = (typeof res.reward === "string" && res.reward.startsWith("/"))
            ? res.reward
            : `/static/${res.reward}`;

        console.log("[Overlay] Путь до картинки:", rewardPath);

        if (rewardImg) rewardImg.src = rewardPath;
        if (overlay) overlay.classList.add("show");

        // Кнопка «Забрать»
        const onTake = () => {
            console.log("[Overlay] Нажали 'Забрать'");
            if (overlay) overlay.classList.remove("show");
            setTimeout(() => {
                if (rewardImg) {
                    rewardImg.src = "";
                    console.log("[Overlay] rewardImg очищен");
                }
            }, 120);

            // Сброс барабанов визуально
            const cols = document.querySelectorAll(".slot-column .slot-inner");
            if (!cols.length) console.warn("[Overlay] Не найдено ни одной .slot-inner при сбросе");
            cols.forEach(c => {
                c.style.transition = "none";
                c.style.transform = "translateY(0)";
            });

            if (takeBtn) takeBtn.removeEventListener("click", onTake);
        };

        if (takeBtn) {
            takeBtn.addEventListener("click", onTake, { once: true });
        }
    }

    async initSpinPlay() {
    if (!this.spinCrut) {
        return;
    }

    this.spinCrut.addEventListener("click", async () => {
        if (this.spinning) {
            this.showBanner("Спин уже выполняется");
            return;
        }
        this.spinning = true;

        const price = parseInt(this.spinCrut.dataset.price, 10);
        if (!price) {
            this.showBanner("Цена спина не указана");
            this.spinning = false;
            return;
        }

        try {
            const res = await ApiService.post("/spin_play", {
                telegram_id: this.telegramId,
                cost: price
            });

            if (res.error) {
                this.showBanner(res.message || "Ошибка при выполнении спина");
                this.spinning = false;
                return;
            }

            console.log("[Spin] Данные от API:", res, `время: ${new Date().toISOString()}`);

            // сохраняем результат
            this.lastSpinResult = {
                reels: res.reels,
                won: res.won,
                reward: res.reward
            };

            const columns = document.querySelectorAll(".slot-column .slot-inner");
            if (!columns.length) {
                this.showBanner("Барабаны не найдены");
                this.spinning = false;
                return;
            }

            const pool = Object.values(this.symbols || {});
            if (!pool.length) {
                this.showBanner("Символы не заданы");
                this.spinning = false;
                return;
            }

            const finalSymbols = [
                res.reels.left || null,
                res.reels.center || null,
                res.reels.right || null
            ];

            // генерим барабаны
            await Promise.all(
                Array.from(columns).map((col, i) =>
                    this.generateSpinsItems(col, pool, finalSymbols[i])
                )
            );

            if (this.spinModal) {
                this.spinModal.classList.add("show");
                console.log("[Spin] Модальное окно показано, время:", new Date().toISOString());
            }

            // ждём анимацию
            await this.scrollToWinSpinItems(16);

            // 8 секунд пауза и показываем приз
            await new Promise(r => setTimeout(r, 8000));

            if (this.lastSpinResult.won && this.lastSpinResult.reward) {
                this.showWinOverlay(this.lastSpinResult);
            } else {
                this.showBanner("Попробуй ещё раз!");
                this.spinning = false;
            }

        } catch (e) {
            console.error("[Spin] Ошибка при запуске спина:", e, `время: ${new Date().toISOString()}`);
            this.showBanner("Ошибка, проверьте хватает ли баланса");
            this.spinning = false;
        }
    });
    }












}

document.addEventListener("DOMContentLoaded", () => new App().init());