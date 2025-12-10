// src/static/js/app-state.js
// Общее состояние приложения
window.AppState = {
    // Панели
    leftPanelCollapsed: false,
    rightPanelCollapsed: false,

    // Данные
    currentDrawing: null,
    drawings: [],

    // Редакторы
    currentEditorTab: "tables", // 'tables' или 'nodes'

    // Данные таблиц
    tables: [],

    // Данные узлов
    nodes: [],

    // Инициализация
    init() {
        // Восстановление из localStorage
        const saved = localStorage.getItem("cad-assistant-state");
        if (saved) {
            try {
                Object.assign(this, JSON.parse(saved));
            } catch (e) {
                console.log("Не удалось восстановить состояние");
            }
        }

        // Автосохранение
        setInterval(() => {
            localStorage.setItem("cad-assistant-state", JSON.stringify(this));
        }, 5000);
    },

    // Обновление состояния
    update(updates) {
        Object.assign(this, updates);
    },
};

// Инициализация
document.addEventListener("DOMContentLoaded", () => {
    window.AppState.init();
});
