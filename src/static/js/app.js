// static/app.js
window.AppState = {
    sessionId: null,
    ws: null,
    isConnected: false,

    async init() {
        try {
            console.log("🔧 Инициализация приложения...");

            // Запускаем сессию
            const response = await fetch("/api/start_session", {
                method: "POST",
                headers: {
                    "Content-Type": "application/json",
                },
            });

            const data = await response.json();

            if (data.success) {
                this.sessionId = data.session_id;
                console.log("✅ Сессия создана:", this.sessionId);

                // Подключаем WebSocket
                await this.connectWebSocket();

                // Обновляем UI
                this.updateUI();

                return true;
            } else {
                console.error("❌ Ошибка создания сессии:", data);
                return false;
            }
        } catch (error) {
            console.error("❌ Ошибка инициализации:", error);
            return false;
        }
    },

    async connectWebSocket() {
        return new Promise((resolve, reject) => {
            try {
                const wsUrl = `ws://${window.location.host}/ws/${this.sessionId}`;
                console.log("🔌 Подключение к WebSocket:", wsUrl);

                this.ws = new WebSocket(wsUrl);

                this.ws.onopen = () => {
                    console.log("✅ WebSocket connected");
                    this.isConnected = true;

                    // Регистрируем сессию
                    this.ws.send(
                        JSON.stringify({
                            type: "register",
                            session_id: this.sessionId,
                        }),
                    );

                    resolve(true);
                };

                this.ws.onmessage = (event) => {
                    try {
                        const data = JSON.parse(event.data);
                        this.handleWebSocketMessage(data);
                    } catch (e) {
                        console.error("❌ Ошибка парсинга сообщения:", e);
                    }
                };

                this.ws.onerror = (error) => {
                    console.error("❌ WebSocket error:", error);
                    this.isConnected = false;
                    reject(error);
                };

                this.ws.onclose = () => {
                    console.log("🔌 WebSocket disconnected");
                    this.isConnected = false;

                    // Пытаемся переподключиться через 3 секунды
                    setTimeout(() => {
                        if (!this.isConnected) {
                            console.log("🔄 Попытка переподключения...");
                            this.connectWebSocket();
                        }
                    }, 3000);
                };
            } catch (error) {
                console.error("❌ Ошибка создания WebSocket:", error);
                reject(error);
            }
        });
    },

    handleWebSocketMessage(data) {
        console.log("📩 WebSocket message:", data);

        switch (data.type) {
            case "connected":
                console.log(
                    "✅ WebSocket зарегистрирован для сессии:",
                    data.session_id,
                );
                this.showNotification("Соединение установлено", "success");
                break;

            case "chat_processing":
                if (window.showTypingIndicator) {
                    window.showTypingIndicator(true);
                }
                break;

            case "chat_response":
                if (window.showTypingIndicator) {
                    window.showTypingIndicator(false);
                }
                if (window.addChatMessage) {
                    window.addChatMessage(data.content, "bot");
                }
                break;

            case "analysis_started":
                this.showNotification(
                    `Запущен анализ: ${data.analysis_type}`,
                    "info",
                );
                break;

            case "analysis_result":
                this.showNotification(
                    `Анализ ${data.analysis_type} завершен`,
                    "success",
                );
                // Триггер для обновления редакторов
                window.dispatchEvent(
                    new CustomEvent("analysis_completed", {
                        detail: data,
                    }),
                );
                break;

            case "error":
                this.showNotification(`Ошибка: ${data.content}`, "error");
                break;
        }
    },

    async sendChatMessage(message) {
        if (!this.isConnected || !this.ws) {
            this.showNotification("Соединение не установлено", "error");
            return false;
        }

        try {
            this.ws.send(
                JSON.stringify({
                    type: "chat",
                    content: message,
                }),
            );
            return true;
        } catch (error) {
            console.error("❌ Ошибка отправки сообщения:", error);
            return false;
        }
    },

    async startAnalysis(type) {
        if (!this.isConnected || !this.ws) {
            this.showNotification("Соединение не установлено", "error");
            return false;
        }

        try {
            this.ws.send(
                JSON.stringify({
                    type: "analysis",
                    analysis_type: type,
                }),
            );
            return true;
        } catch (error) {
            console.error("❌ Ошибка запуска анализа:", error);
            return false;
        }
    },

    updateUI() {
        // Обновляем UI элементы
        const sessionIndicator = document.getElementById("sessionIndicator");
        if (sessionIndicator) {
            sessionIndicator.textContent = `Сессия: ${this.sessionId.slice(0, 8)}...`;
        }

        const connectionStatus = document.getElementById("connectionStatus");
        if (connectionStatus) {
            connectionStatus.textContent = this.isConnected
                ? "✅ Подключено"
                : "❌ Отключено";
            connectionStatus.className = this.isConnected
                ? "connected"
                : "disconnected";
        }
    },

    showNotification(message, type = "info") {
        // Простая реализация уведомлений
        const notification = document.createElement("div");
        notification.style.cssText = `
            position: fixed;
            top: 20px;
            right: 20px;
            padding: 12px 20px;
            background: ${type === "error" ? "#ef4444" : type === "success" ? "#10b981" : "#3b82f6"};
            color: white;
            border-radius: 8px;
            z-index: 10000;
            animation: slideIn 0.3s ease;
        `;

        notification.textContent = message;
        document.body.appendChild(notification);

        setTimeout(() => {
            notification.style.animation = "slideOut 0.3s ease";
            setTimeout(() => notification.remove(), 300);
        }, 3000);
    },
};

// Добавляем CSS для анимаций
const style = document.createElement("style");
style.textContent = `
    @keyframes slideIn {
        from { transform: translateX(100%); opacity: 0; }
        to { transform: translateX(0); opacity: 1; }
    }
    @keyframes slideOut {
        from { transform: translateX(0); opacity: 1; }
        to { transform: translateX(100%); opacity: 0; }
    }
    .connected { color: #10b981; }
    .disconnected { color: #ef4444; }
`;
document.head.appendChild(style);

// Инициализация при загрузке страницы
document.addEventListener("DOMContentLoaded", async () => {
    console.log("🚀 Загрузка страницы завершена");

    const success = await window.AppState.init();
    if (success) {
        console.log("🎉 Приложение успешно инициализировано");

        // Добавляем кнопки для тестирования
        const testDiv = document.createElement("div");
        testDiv.style.cssText = `
            position: fixed;
            bottom: 20px;
            left: 20px;
            background: #1e293b;
            padding: 10px;
            border-radius: 8px;
            border: 1px solid #334155;
            z-index: 1000;
        `;

        testDiv.innerHTML = `
            <div style="margin-bottom: 10px; color: #94a3b8; font-size: 12px;">Тестирование:</div>
            <button onclick="testChat()" style="margin-right: 5px; padding: 5px 10px; background: #0d9488; color: white; border: none; border-radius: 4px; cursor: pointer;">
                💬 Тест чата
            </button>
            <button onclick="testAnalysis('cost')" style="margin-right: 5px; padding: 5px 10px; background: #3b82f6; color: white; border: none; border-radius: 4px; cursor: pointer;">
                📊 Тест сметы
            </button>
            <button onclick="testAnalysis('process')" style="padding: 5px 10px; background: #10b981; color: white; border: none; border-radius: 4px; cursor: pointer;">
                ⚙️ Тест техпроцесса
            </button>
        `;

        document.body.appendChild(testDiv);

        window.testChat = async () => {
            await window.AppState.sendChatMessage(
                "Привет! Протестируй соединение.",
            );
        };

        window.testAnalysis = async (type) => {
            await window.AppState.startAnalysis(type);
        };
    }
});
