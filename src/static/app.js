let sessionId = null;
let ws = null;
let isGenerating = false;
let currentAiMessage = null;
let selectedDrawings = new Set();
let allDrawings = [];
let currentDrawingId = null;

let imageState = {
    scale: 1,
    offset: { x: 0, y: 0 },
    naturalSize: { width: 0, height: 0 },
    isPanning: false,
};

let viewerHeightRatio = 0.6;
let isResizing = false;
let resizerType = null;

// Editor state
let editorState = {
    mode: "cards", // 'cards' or 'sheets'
    nodes: [],
    connections: [],
    selectedNode: null,
    isDragging: false,
    dragOffset: { x: 0, y: 0 },
    nextNodeId: 1,
};

function showToast(message, type = "info") {
    const toast = document.createElement("div");
    toast.className = `toast ${type}`;
    toast.textContent = message;
    document.getElementById("toastContainer").appendChild(toast);
    setTimeout(() => toast.classList.add("show"), 10);
    setTimeout(() => {
        toast.classList.remove("show");
        setTimeout(() => toast.remove(), 300);
    }, 3000);
}

function setupResizers() {
    const leftResizer = document.getElementById("leftResizer");
    const rightResizer = document.getElementById("rightResizer");
    const horizontalResizer = document.getElementById("horizontalResizer");
    const leftPanel = document.getElementById("leftPanel");
    const rightPanel = document.getElementById("rightPanel");
    const centerPanel = document.getElementById("centerPanel");

    function startVerticalResize(resizer, e) {
        isResizing = true;
        resizerType = resizer === leftResizer ? "left" : "right";
        const startX = e.clientX;
        const startWidth =
            resizer === leftResizer
                ? leftPanel.offsetWidth
                : rightPanel.offsetWidth;

        document.body.style.cursor = "col-resize";
        document.body.style.userSelect = "none";

        function onMouseMove(e) {
            if (
                !isResizing ||
                resizerType !== (resizer === leftResizer ? "left" : "right")
            )
                return;

            if (resizer === leftResizer) {
                const deltaX = e.clientX - startX;
                const newWidth = Math.max(
                    100,
                    Math.min(500, startWidth + deltaX),
                );
                leftPanel.style.width = newWidth + "px";
                if (newWidth <= 120) collapsePanel("left");
            } else {
                const deltaX = startX - e.clientX;
                const newWidth = Math.max(
                    100,
                    Math.min(500, startWidth + deltaX),
                );
                rightPanel.style.width = newWidth + "px";
                if (newWidth <= 120) collapsePanel("right");
            }
        }

        function onMouseUp() {
            isResizing = false;
            resizerType = null;
            document.body.style.cursor = "";
            document.body.style.userSelect = "";
            document.removeEventListener("mousemove", onMouseMove);
            document.removeEventListener("mouseup", onMouseUp);
        }

        document.addEventListener("mousemove", onMouseMove);
        document.addEventListener("mouseup", onMouseUp);
    }

    function startHorizontalResize(e) {
        e.preventDefault();
        isResizing = true;
        resizerType = "horizontal";
        const drawingViewer = document.getElementById("drawingViewer");
        const tablesContainer = document.getElementById("tablesContainer");
        const startY = e.clientY;
        const startViewerHeight = drawingViewer.offsetHeight;
        const startTablesHeight = tablesContainer.offsetHeight;
        const centerPanelHeight = centerPanel.offsetHeight;

        document.body.style.cursor = "row-resize";
        document.body.style.userSelect = "none";

        function onMouseMove(e) {
            if (!isResizing || resizerType !== "horizontal") return;
            const deltaY = e.clientY - startY;
            const newViewerHeight = startViewerHeight + deltaY;
            const newTablesHeight = startTablesHeight - deltaY;
            const minHeight = 100;

            if (newViewerHeight >= minHeight && newTablesHeight >= minHeight) {
                // Apply new heights
                drawingViewer.style.height = newViewerHeight + "px";
                tablesContainer.style.height = newTablesHeight + "px";

                // Update ratio based on new heights
                viewerHeightRatio = newViewerHeight / centerPanelHeight;

                // Reset image transform to fit new viewer size
                resetImageTransform();
            }
        }

        function onMouseUp() {
            isResizing = false;
            resizerType = null;
            document.body.style.cursor = "";
            document.body.style.userSelect = "";
            document.removeEventListener("mousemove", onMouseMove);
            document.removeEventListener("mouseup", onMouseUp);
        }

        document.addEventListener("mousemove", onMouseMove);
        document.addEventListener("mouseup", onMouseUp);
    }

    leftResizer.addEventListener("mousedown", (e) =>
        startVerticalResize(leftResizer, e),
    );
    rightResizer.addEventListener("mousedown", (e) =>
        startVerticalResize(rightResizer, e),
    );
    horizontalResizer.addEventListener("mousedown", startHorizontalResize);

    [leftResizer, rightResizer, horizontalResizer].forEach((resizer) => {
        resizer.addEventListener("contextmenu", (e) => e.preventDefault());
    });
}

function collapsePanel(side) {
    if (side === "left") {
        document.getElementById("leftPanel").style.display = "none";
        document.getElementById("leftResizer").style.display = "none";
        document
            .getElementById("leftPanelCollapsed")
            .classList.remove("hidden");
    } else if (side === "right") {
        document.getElementById("rightPanel").style.display = "none";
        document.getElementById("rightResizer").style.display = "none";
        document
            .getElementById("rightPanelCollapsed")
            .classList.remove("hidden");
    }
}

function expandPanel(side) {
    if (side === "left") {
        document.getElementById("leftPanel").style.display = "flex";
        document.getElementById("leftPanel").style.width = "160px";
        document.getElementById("leftResizer").style.display = "block";
        document.getElementById("leftPanelCollapsed").classList.add("hidden");
    } else if (side === "right") {
        document.getElementById("rightPanel").style.display = "flex";
        document.getElementById("rightPanel").style.width = "175px";
        document.getElementById("rightResizer").style.display = "block";
        document.getElementById("rightPanelCollapsed").classList.add("hidden");
    }
}

function updateCenterPanelLayout() {
    const centerPanel = document.getElementById("centerPanel");
    const drawingViewer = document.getElementById("drawingViewer");
    const tablesContainer = document.getElementById("tablesContainer");

    if (centerPanel && drawingViewer && tablesContainer) {
        const centerHeight = centerPanel.offsetHeight;
        const viewerHeight = Math.max(100, centerHeight * viewerHeightRatio);
        const tablesHeight = Math.max(100, centerHeight - viewerHeight);

        if (!isResizing || resizerType !== "horizontal") {
            drawingViewer.style.height = viewerHeight + "px";
            tablesContainer.style.height = tablesHeight + "px";
        }
        resetImageTransform();
    }
}

function handleWindowResize() {
    updateCenterPanelLayout();
    resetImageTransform();
}

function setupImagePanZoom() {
    const viewer = document.getElementById("drawingViewer");
    const wrapper = document.getElementById("image-wrapper");
    const image = document.getElementById("drawingImage");

    if (!viewer || !wrapper || !image) return;

    let startPanX, startPanY;
    let initialPanOffset = { x: 0, y: 0 };

    viewer.addEventListener("wheel", (e) => {
        e.preventDefault();
        const delta = e.deltaY > 0 ? -0.1 : 0.1;
        zoomImage(delta, e.clientX, e.clientY);
    });

    viewer.addEventListener("mousedown", (e) => {
        if (e.button === 0) {
            imageState.isPanning = true;
            startPanX = e.clientX;
            startPanY = e.clientY;
            initialPanOffset = { ...imageState.offset };
            wrapper.classList.add("panning");
            e.preventDefault();
        }
    });

    document.addEventListener("mousemove", (e) => {
        if (imageState.isPanning) {
            imageState.offset.x = initialPanOffset.x + (e.clientX - startPanX);
            imageState.offset.y = initialPanOffset.y + (e.clientY - startPanY);
            updateImageTransform();
        }
    });

    document.addEventListener("mouseup", () => {
        imageState.isPanning = false;
        wrapper.classList.remove("panning");
    });
}

function zoomImage(delta, clientX, clientY) {
    const previousScale = imageState.scale;
    imageState.scale = Math.max(
        0.1,
        Math.min(5, imageState.scale * (1 + delta)),
    );

    const viewer = document.getElementById("drawingViewer");
    const rect = viewer.getBoundingClientRect();
    const containerX = clientX - rect.left;
    const containerY = clientY - rect.top;

    const imageX = (containerX - imageState.offset.x) / previousScale;
    const imageY = (containerY - imageState.offset.y) / previousScale;

    imageState.offset.x = containerX - imageX * imageState.scale;
    imageState.offset.y = containerY - imageY * imageState.scale;

    updateImageTransform();
}

function resetImageTransform() {
    const viewer = document.getElementById("drawingViewer");
    const image = document.getElementById("drawingImage");
    const wrapper = document.getElementById("image-wrapper");

    if (image.naturalWidth > 0 && viewer && wrapper) {
        // Calculate scale to fit image in viewer while maintaining aspect ratio
        const scaleX = viewer.clientWidth / image.naturalWidth;
        const scaleY = viewer.clientHeight / image.naturalHeight;
        imageState.scale = Math.min(scaleX, scaleY, 1);

        // Center the image in the viewer
        imageState.offset.x =
            (viewer.clientWidth - image.naturalWidth * imageState.scale) / 2;
        imageState.offset.y =
            (viewer.clientHeight - image.naturalHeight * imageState.scale) / 2;

        // Apply transform to wrapper
        updateImageTransform();

        // Ensure image is visible and properly sized
        image.style.opacity = "1";
        image.style.visibility = "visible";
        wrapper.style.width = viewer.clientWidth + "px";
        wrapper.style.height = viewer.clientHeight + "px";

        // Remove explicit width/height to avoid double scaling
        image.style.width = "";
        image.style.height = "";
    }
}

function updateImageTransform() {
    const wrapper = document.getElementById("image-wrapper");
    if (wrapper) {
        wrapper.style.transform = `translate(${imageState.offset.x}px, ${imageState.offset.y}px) scale(${imageState.scale})`;
    }
}

async function init() {
    try {
        const response = await fetch("/api/start", {
            method: "POST",
            headers: { "Content-Type": "application/json" },
        });
        const data = await response.json();

        if (data.success) {
            sessionId = data.session_id;
            window.AppState = {
                sessionId: sessionId,
                currentSessionId: sessionId,
            };
            connectWebSocket();
            await loadDrawings();

            setTimeout(() => {
                setupResizers();
                setupImagePanZoom();
                updateCenterPanelLayout();
                window.addEventListener("resize", handleWindowResize);
            }, 100);
        } else {
            throw new Error("Ошибка создания сессии");
        }
    } catch (error) {
        console.error("Ошибка инициализации:", error);
        setTimeout(init, 5000);
    }
}

async function loadDrawings() {
    if (!window.AppState?.sessionId) {
        await createSession();
        return;
    }

    try {
        console.log("Loading drawings for session:", window.AppState.sessionId);

        // Try POST first (backend workaround for 405 error)
        let response = await fetch(
            `/api/drawings/${window.AppState.sessionId}`,
            {
                method: "POST",
                headers: { "Content-Type": "application/json" },
                body: JSON.stringify({ session_id: window.AppState.sessionId }),
            },
        );

        // If POST fails with 405, try GET
        if (response.status === 405) {
            console.log("POST failed, trying GET...");
            response = await fetch(
                `/api/drawings/${window.AppState.sessionId}`,
                {
                    method: "GET",
                },
            );
        }

        if (!response.ok) {
            throw new Error(`HTTP error! status: ${response.status}`);
        }

        const data = await response.json();
        console.log("Backend response:", data);

        if (data.success) {
            console.log("Drawings loaded:", data.drawings);
            renderDrawings(data.drawings);
            allDrawings = data.drawings || [];

            if (allDrawings.length > 0) {
                console.log("Switching to first drawing:", allDrawings[0].id);
                switchDrawing(allDrawings[0].id);
            } else {
                console.warn("No drawings found in response");
                document.getElementById("noDrawing").classList.remove("hidden");
                document
                    .getElementById("drawingContainer")
                    .classList.add("hidden");
            }
            // updateAnalyzeButtons();
        } else {
            console.error("Failed to load drawings:", data.error);
            showToast(data.error || "Ошибка загрузки чертежей", "error");
        }
    } catch (error) {
        console.error("Ошибка загрузки чертежей:", error);
        showToast("Ошибка загрузки чертежей", "error");

        // Development fallback - use mock data if backend fails
        if (
            window.location.hostname === "localhost" ||
            window.location.hostname === "127.0.0.1"
        ) {
            console.log("Using mock data for development");
            const mockDrawings = [
                {
                    id: "mock-1",
                    filename: "test_drawing.jpg",
                    base64:
                        "data:image/jpeg;base64," +
                        "aGVsbG8gd29ybGQ=".repeat(100),
                    created_at: new Date().toISOString(),
                },
            ];
            renderDrawings(mockDrawings);
            allDrawings = mockDrawings;
            if (mockDrawings.length > 0) {
                switchDrawing(mockDrawings[0].id);
            }
            updateAnalyzeButtons();
        }
    }
}

async function createSession() {
    try {
        const response = await fetch("/api/start", {
            method: "POST",
            headers: { "Content-Type": "application/json" },
        });
        const data = await response.json();

        if (data.success) {
            window.AppState = {
                sessionId: data.session_id,
                currentSessionId: data.session_id,
            };
            return data.session_id;
        }
    } catch (error) {
        console.error("Ошибка создания сессии:", error);
    }
    return null;
}

function renderDrawings(drawings) {
    const container = document.getElementById("drawingsList");

    if (!drawings || drawings.length === 0) {
        container.innerHTML =
            '<div class="empty-state">Загрузите первый чертеж</div>';
        return;
    }

    container.innerHTML = drawings
        .map(
            (drawing, index) => `
        <div class="drawing-item ${drawing.id === currentDrawingId ? "active" : ""}"
             data-id="${drawing.id}"
             onclick="switchDrawing('${drawing.id}')">
            <div class="drawing-thumbnail">
                ${
                    drawing.base64
                        ? `<img src="data:image/jpeg;base64,${drawing.base64}" alt="${drawing.filename}">`
                        : '<div style="color:var(--text-s);font-size:12px;">Нет превью</div>'
                }
            </div>
            <div class="drawing-name">${drawing.filename}</div>
            <button class="action-btn" onclick="event.stopPropagation(); deleteDrawing('${drawing.id}')"
                    style="position: absolute; top: 8px; right: 8px;">
                <span class="icon icon-close" style="color: var(--del)"></span>
            </button>
        </div>
    `,
        )
        .join("");
}

async function switchDrawing(drawingId) {
    if (!window.AppState?.sessionId) return;

    try {
        currentDrawingId = drawingId;
        const drawing = allDrawings.find((d) => d.id === drawingId);
        if (!drawing) return;

        displayDrawing(
            drawing.base64 ? `data:image/jpeg;base64,${drawing.base64}` : null,
            allDrawings.findIndex((d) => d.id === drawingId) + 1,
            allDrawings.length,
        );
        renderDrawings(allDrawings);
        selectedDrawings.add(drawingId);
        updateAnalyzeButtons();
    } catch (error) {
        console.error("Ошибка переключения чертежа:", error);
    }
}

async function deleteDrawing(drawingId) {
    if (!window.AppState?.sessionId) {
        showToast("Нет активной сессии", "error");
        return;
    }

    const drawing = allDrawings.find((d) => d.id === drawingId);
    if (!drawing) return;

    if (!confirm(`Удалить чертеж "${drawing.filename}"?`)) return;

    try {
        const response = await fetch(
            `/api/drawings/${drawingId}?session_id=${window.AppState.sessionId}`,
            {
                method: "DELETE",
            },
        );

        const data = await response.json();

        if (data.success) {
            allDrawings = allDrawings.filter((d) => d.id !== drawingId);
            renderDrawings(allDrawings);

            if (currentDrawingId === drawingId) {
                if (allDrawings.length > 0) {
                    switchDrawing(allDrawings[0].id);
                } else {
                    document
                        .getElementById("noDrawing")
                        .classList.remove("hidden");
                    document
                        .getElementById("drawingContainer")
                        .classList.add("hidden");
                    currentDrawingId = null;
                }
            }

            selectedDrawings.delete(drawingId);
            updateAnalyzeButtons();
            showToast("Чертеж удален", "success");
        } else {
            throw new Error(data.error || "Ошибка удаления");
        }
    } catch (error) {
        console.error("Ошибка удаления чертежа:", error);
        showToast(error.message || "Ошибка удаления чертежа", "error");
    }
}

async function uploadDrawing() {
    if (!window.AppState?.sessionId) {
        const sessionId = await createSession();
        if (!sessionId) {
            showToast("Не удалось создать сессию", "error");
            return;
        }
    }

    const input = document.createElement("input");
    input.type = "file";
    input.accept = "image/*,.png,.jpg,.jpeg";

    input.onchange = async (e) => {
        const file = e.target.files[0];
        if (!file) return;

        const formData = new FormData();
        formData.append("session_id", window.AppState.sessionId);
        formData.append("file", file);

        try {
            console.log(
                "Uploading drawing to session:",
                window.AppState.sessionId,
            );
            const response = await fetch("/api/upload", {
                method: "POST",
                body: formData,
            });

            console.log("Upload response status:", response.status);
            if (!response.ok)
                throw new Error(`HTTP error! status: ${response.status}`);

            const data = await response.json();
            console.log("Upload response data:", data);

            if (!data.success) {
                throw new Error(data.error || "Ошибка загрузки чертежа");
            }

            await loadDrawings();

            if (data.drawing_id) {
                console.log("Uploaded drawing ID:", data.drawing_id);
                switchDrawing(data.drawing_id);
            } else {
                console.error("No drawing_id returned from upload:", data);
                showToast("Чертеж загружен, но ID не получен", "warning");
            }

            showToast("Чертеж загружен", "success");
        } catch (error) {
            console.error("Ошибка загрузки:", error);
            showToast("Ошибка загрузки", "error");
        }
    };

    input.click();
}

function displayDrawing(url, index, total) {
    const noDrawing = document.getElementById("noDrawing");
    const container = document.getElementById("drawingContainer");
    const image = document.getElementById("drawingImage");
    const counter = document.getElementById("drawingCounter");

    if (url) {
        noDrawing.classList.add("hidden");
        container.classList.remove("hidden");

        // Reset image to default state and image state
        image.style.display = "block";
        image.style.width = "";
        image.style.height = "";
        image.style.maxWidth = "";
        image.style.maxHeight = "";
        image.style.objectFit = "";
        image.style.transform = "";
        image.style.opacity = "1";
        image.style.visibility = "visible";

        // Reset image state
        imageState.scale = 1;
        imageState.offset = { x: 0, y: 0 };

        // Reset wrapper styles
        const wrapper = document.getElementById("image-wrapper");
        if (wrapper) {
            wrapper.style.transform = "";
            wrapper.style.width = "";
            wrapper.style.height = "";
        }

        image.onload = () => {
            imageState.naturalSize = {
                width: image.naturalWidth,
                height: image.naturalHeight,
            };
            resetImageTransform();
        };

        image.onerror = () => {
            image.style.display = "none";
            container.innerHTML =
                '<div style="display:flex;align-items:center;justify-content:center;height:100%;color:var(--text-s);">Не удалось загрузить изображение</div>';
        };

        image.src = url;
        counter.textContent = `${index}/${total}`;

        // Force image to display
        setTimeout(() => {
            if (image.complete) {
                resetImageTransform();
            }
        }, 100);
    } else {
        // No drawing selected - show placeholder
        noDrawing.classList.remove("hidden");
        container.classList.add("hidden");
        image.src = "";
        image.style.display = "none";
    }
}

function updateAnalyzeButtons() {
    const materialsBtn = document.getElementById("analyzeMaterialsBtn");
    const operationsBtn = document.getElementById("analyzeOperationsBtn");

    if (allDrawings.length === 0) {
        materialsBtn.disabled = true;
        operationsBtn.disabled = true;
    } else {
        materialsBtn.disabled = false;
        operationsBtn.disabled = false;
    }
}

async function analyzeMaterials() {
    if (allDrawings.length === 0) {
        showToast("Сначала загрузите чертежи", "warning");
        return;
    }

    const drawingIds =
        selectedDrawings.size > 0
            ? Array.from(selectedDrawings)
            : allDrawings.map((d) => d.id);

    if (drawingIds.length === 0) {
        showToast("Выберите чертежи для анализа", "warning");
        return;
    }

    try {
        const formData = new FormData();
        formData.append("session_id", sessionId);
        formData.append("drawing_ids", drawingIds.join(","));

        const response = await fetch("/api/analyze/materials", {
            method: "POST",
            body: formData,
        });

        const data = await response.json();

        if (data.success) {
            showToast("Анализ материалов завершен", "success");
            if (data.tables) {
                updateMaterialsTable(data.tables);
            }
            switchTab("materials");

            addMessage(
                "ai",
                `Анализ материалов завершен!\n\n` +
                    `Обработано чертежей: ${drawingIds.length}\n` +
                    `Найдено материалов: ${data.tables && data.tables[0] ? data.tables[0].data.length : 0}\n` +
                    `Результаты доступны во вкладке "Материалы".`,
            );
        } else {
            throw new Error(data.error || "Ошибка анализа материалов");
        }
    } catch (error) {
        console.error("Ошибка анализа материалов:", error);
        showToast("Ошибка анализа материалов", "error");
    }
}

async function analyzeOperations() {
    if (allDrawings.length === 0) {
        showToast("Сначала загрузите чертежи", "warning");
        return;
    }

    const drawingIds =
        selectedDrawings.size > 0
            ? Array.from(selectedDrawings)
            : allDrawings.map((d) => d.id);

    if (drawingIds.length === 0) {
        showToast("Выберите чертежи для анализа", "warning");
        return;
    }

    try {
        const formData = new FormData();
        formData.append("session_id", sessionId);
        formData.append("drawing_ids", drawingIds.join(","));

        const response = await fetch("/api/analyze/operations", {
            method: "POST",
            body: formData,
        });

        const data = await response.json();

        if (data.success) {
            showToast("Анализ операций завершен", "success");
            if (data.tables) {
                updateOperationsTable(data.tables);
            }
            switchTab("operations");

            addMessage(
                "ai",
                `Анализ операций завершен!\n\n` +
                    `Обработано чертежей: ${drawingIds.length}\n` +
                    `Найдено операций: ${data.tables && data.tables[0] ? data.tables[0].data.length : 0}\n` +
                    `Результаты доступны во вкладке "Операции".`,
            );
        } else {
            throw new Error(data.error || "Ошибка анализа операций");
        }
    } catch (error) {
        console.error("Ошибка анализа операций:", error);
        showToast("Ошибка анализа операций", "error");
    }
}

function updateMaterialsTable(tables) {
    const tbody = document.getElementById("materialsTableBody");

    if (!tables || tables.length === 0) {
        tbody.innerHTML = `
            <tr>
                <td colspan="5" class="empty-table">
                    Нет данных о материалах
                </td>
            </tr>
        `;
        return;
    }

    const table = tables.find((t) => t.type === "materials") || tables[0];

    if (!table || !table.data || table.data.length === 0) {
        tbody.innerHTML = `
            <tr>
                <td colspan="5" class="empty-table">
                    Нет данных о материалах
                </td>
            </tr>
        `;
        return;
    }

    let html = "";
    table.data.forEach((row, index) => {
        html += `
            <tr>
                <td><input type="text" value="${row[0] || ""}"></td>
                <td><input type="number" value="${row[1] || 0}" step="0.01"></td>
                <td><input type="text" value="${row[2] || "шт"}"></td>
                <td><input type="number" value="${row[3] || 0}" step="0.01"></td>
                <td>
                    <div class="table-actions">
                        <button class="action-btn" onclick="removeTableRow('materials', ${index})">
                            <span class="icon icon-close" style="color: var(--del)"></span>
                        </button>
                    </div>
                </td>
            </tr>
        `;
    });

    tbody.innerHTML = html;
}

function updateOperationsTable(tables) {
    const tbody = document.getElementById("operationsTableBody");

    if (!tables || tables.length === 0) {
        tbody.innerHTML = `
            <tr>
                <td colspan="4" class="empty-table">
                    Нет данных об операциях
                </td>
            </tr>
        `;
        return;
    }

    const table = tables.find((t) => t.type === "operations") || tables[0];

    if (!table || !table.data || table.data.length === 0) {
        tbody.innerHTML = `
            <tr>
                <td colspan="4" class="empty-table">
                    Нет данных об операциях
                </td>
            </tr>
        `;
        return;
    }

    let html = "";
    table.data.forEach((row, index) => {
        html += `
            <tr>
                <td><input type="text" value="${row[0] || ""}"></td>
                <td><input type="number" value="${row[1] || 0}" step="0.1"></td>
                <td><input type="number" value="${row[2] || 0}" step="0.01"></td>
                <td>
                    <div class="table-actions">
                        <button class="action-btn" onclick="removeTableRow('operations', ${index})">
                            <span class="icon icon-close" style="color: var(--del)"></span>
                        </button>
                    </div>
                </td>
            </tr>
        `;
    });

    tbody.innerHTML = html;
}

function addRow(tableType) {
    if (tableType === "materials") {
        const tbody = document.getElementById("materialsTableBody");
        const newRow = `
            <tr>
                <td><input type="text" value="Новый материал"></td>
                <td><input type="number" value="1" step="0.01"></td>
                <td><input type="text" value="шт"></td>
                <td><input type="number" value="0" step="0.01"></td>
                <td>
                    <div class="table-actions">
                        <button class="action-btn" onclick="removeTableRow('materials', ${tbody.children.length})">
                            <span class="icon icon-close" style="color: var(--del)"></span>
                        </button>
                    </div>
                </td>
            </tr>
        `;
        tbody.innerHTML += newRow;
    } else if (tableType === "operations") {
        const tbody = document.getElementById("operationsTableBody");
        const newRow = `
            <tr>
                <td><input type="text" value="Новая операция"></td>
                <td><input type="number" value="1" step="0.1"></td>
                <td><input type="number" value="0" step="0.01"></td>
                <td>
                    <div class="table-actions">
                        <button class="action-btn" onclick="removeTableRow('operations', ${tbody.children.length})">
                            <span class="icon icon-close" style="color: var(--del)"></span>
                        </button>
                    </div>
                </td>
            </tr>
        `;
        tbody.innerHTML += newRow;
    }
}

function removeTableRow(tableType, index) {
    if (confirm("Удалить эту строку?")) {
        if (tableType === "materials") {
            const tbody = document.getElementById("materialsTableBody");
            if (tbody.children.length > 1) {
                tbody.deleteRow(index);
            } else {
                tbody.innerHTML = `
                    <tr>
                        <td colspan="5" class="empty-table">
                            Нет данных о материалах
                        </td>
                    </tr>
                `;
            }
        } else if (tableType === "operations") {
            const tbody = document.getElementById("operationsTableBody");
            if (tbody.children.length > 1) {
                tbody.deleteRow(index);
            } else {
                tbody.innerHTML = `
                    <tr>
                        <td colspan="4" class="empty-table">
                            Нет данных об операциях
                        </td>
                    </tr>
                `;
            }
        }
    }
}

function exportTable(tableType) {
    let data = [];
    let filename = "";
    let headers = [];

    if (tableType === "materials") {
        headers = ["Материал", "Количество", "Ед. изм.", "Стоимость"];
        const rows = document.querySelectorAll("#materialsTableBody tr");
        rows.forEach((row) => {
            const cells = row.querySelectorAll("input");
            if (cells.length >= 4) {
                data.push([
                    cells[0].value,
                    cells[1].value,
                    cells[2].value,
                    cells[3].value,
                ]);
            }
        });
        filename = "materials.csv";
    } else if (tableType === "operations") {
        headers = ["Операция", "Время (ч)", "Стоимость"];
        const rows = document.querySelectorAll("#operationsTableBody tr");
        rows.forEach((row) => {
            const cells = row.querySelectorAll("input");
            if (cells.length >= 3) {
                data.push([cells[0].value, cells[1].value, cells[2].value]);
            }
        });
        filename = "operations.csv";
    }

    if (data.length === 0) return;

    const csv = [headers.join(","), ...data.map((row) => row.join(","))].join(
        "\n",
    );
    const blob = new Blob(["\ufeff" + csv], {
        type: "text/csv;charset=utf-8;",
    });
    const url = URL.createObjectURL(blob);
    const a = document.createElement("a");
    a.href = url;
    a.download = filename;
    document.body.appendChild(a);
    a.click();
    document.body.removeChild(a);
    URL.revokeObjectURL(url);
}

function connectWebSocket() {
    if (!sessionId) return;

    const protocol = window.location.protocol === "https:" ? "wss:" : "ws:";
    const wsUrl = `${protocol}//${window.location.host}/ws/${sessionId}`;

    ws = new WebSocket(wsUrl);

    ws.onopen = () => {
        console.log("WebSocket подключен");
    };

    ws.onmessage = handleWebSocketMessage;

    ws.onerror = (error) => {
        console.error("WebSocket ошибка:", error);
        showToast("Ошибка соединения", "error");
    };

    ws.onclose = () => {
        console.log("WebSocket закрыт");
        setTimeout(connectWebSocket, 3000);
    };
}

function handleWebSocketMessage(event) {
    try {
        const data = JSON.parse(event.data);

        switch (data.type) {
            case "start_generation":
                isGenerating = true;
                document.getElementById("sendBtn").disabled = true;
                break;

            case "token":
                if (currentAiMessage) {
                    currentAiMessage
                        .querySelector(".typing-indicator")
                        ?.remove();

                    const token = data.token;
                    const isThinking = data.in_thinking;

                    // Only add non-thinking tokens to main message
                    if (!isThinking) {
                        const span = document.createElement("span");
                        span.textContent = token;
                        currentAiMessage.appendChild(span);
                        scrollChatToBottom();
                    }
                }
                break;

            case "token":
                // This case should not be reached, but handle it just in case
                break;

            case "parsed_data":
                // Create reasoning container if reasoning was extracted
                if (currentAiMessage && data.reasoning) {
                    const reasoningContainer = document.createElement("div");
                    reasoningContainer.className = "reasoning-container";

                    const reasoningHeader = document.createElement("div");
                    reasoningHeader.className = "reasoning-header";
                    reasoningHeader.innerHTML = `
                        <span class="reasoning-label">Рассуждения</span>
                        <button class="reasoning-toggle" onclick="toggleReasoning(this)" aria-expanded="true" aria-label="Показать/скрыть рассуждения">
                            <span class="icon icon-arrow-down"></span>
                        </button>
                    `;

                    const reasoningContent = document.createElement("div");
                    reasoningContent.className = "reasoning-content";
                    reasoningContent.innerHTML = `<pre>${data.reasoning}</pre>`;

                    reasoningContainer.appendChild(reasoningHeader);
                    reasoningContainer.appendChild(reasoningContent);

                    // Insert at the beginning of the message
                    if (currentAiMessage.firstChild) {
                        currentAiMessage.insertBefore(
                            reasoningContainer,
                            currentAiMessage.firstChild,
                        );
                    } else {
                        currentAiMessage.appendChild(reasoningContainer);
                    }
                }
                break;

            case "end_generation":
                isGenerating = false;
                document.getElementById("sendBtn").disabled = false;

                // Finalize thinking container if it exists
                const thinkingContainer = currentAiMessage?.querySelector(
                    ".thinking-container",
                );
                if (
                    thinkingContainer &&
                    !thinkingContainer.classList.contains("thinking-complete")
                ) {
                    thinkingContainer.classList.add("thinking-complete");
                    if (
                        thinkingContainer.innerHTML.trim() ===
                        '<div class="thinking-label">Рассуждения:</div>'
                    ) {
                        // Empty thinking container - remove it
                        thinkingContainer.remove();
                    }
                }

                currentAiMessage = null;
                break;

            case "error":
                isGenerating = false;
                document.getElementById("sendBtn").disabled = false;

                if (currentAiMessage) {
                    currentAiMessage.innerHTML = "";
                    const errorDiv = document.createElement("div");
                    errorDiv.style.color = "var(--del)";
                    errorDiv.textContent = `Ошибка: ${data.content || data.text}`;
                    currentAiMessage.appendChild(errorDiv);
                }

                currentAiMessage = null;
                showToast("Ошибка AI", "error");
                break;
        }
    } catch (error) {
        console.error("Ошибка обработки сообщения:", error);
    }
}

function sendMessage() {
    const input = document.getElementById("chatInput");
    const message = input.value.trim();

    if (!message || !ws || ws.readyState !== WebSocket.OPEN || isGenerating) {
        return;
    }

    addMessage("user", message);
    const drawingIds =
        selectedDrawings.size > 0 ? Array.from(selectedDrawings) : [];

    currentAiMessage = addMessage("ai", "");
    currentAiMessage.innerHTML =
        '<div class="typing-indicator"><span></span><span></span><span></span></div>';

    ws.send(
        JSON.stringify({
            type: "chat",
            text: message,
            drawing_ids: drawingIds,
            enable_thinking: true,
        }),
    );

    input.value = "";
}

function addMessage(type, text) {
    const container = document.getElementById("chatMessages");
    const messageDiv = document.createElement("div");

    messageDiv.className = `message message-${type}`;
    messageDiv.textContent = text;

    container.appendChild(messageDiv);
    scrollChatToBottom();

    return messageDiv;
}

function scrollChatToBottom() {
    const container = document.getElementById("chatMessages");
    container.scrollTop = container.scrollHeight;
}

function toggleReasoning(button) {
    const container = button.closest(".reasoning-container");
    const content = container.querySelector(".reasoning-content");
    const icon = button.querySelector(".icon");

    if (content.classList.contains("collapsed")) {
        content.classList.remove("collapsed");
        icon.classList.remove("icon-arrow-right");
        icon.classList.add("icon-arrow-down");
        button.setAttribute("aria-expanded", "true");
    } else {
        content.classList.add("collapsed");
        icon.classList.remove("icon-arrow-down");
        icon.classList.add("icon-arrow-right");
        button.setAttribute("aria-expanded", "false");
    }
}

function switchTab(tabName) {
    document
        .querySelectorAll(".tab-pane")
        .forEach((pane) => pane.classList.add("hidden"));
    document
        .querySelectorAll(".tab")
        .forEach((tab) => tab.classList.remove("active"));

    const tabPane = document.getElementById(`${tabName}Tab`);
    if (tabPane) tabPane.classList.remove("hidden");

    const tabButton = document.querySelector(`.tab[data-tab-id="${tabName}"]`);
    if (tabButton) tabButton.classList.add("active");
}

document.addEventListener("DOMContentLoaded", async () => {
    window.AppState = window.AppState || {};
    await init();

    document
        .getElementById("chatInput")
        .addEventListener("keypress", function (e) {
            if (e.key === "Enter" && !e.shiftKey) {
                e.preventDefault();
                sendMessage();
            }
        });

    document.getElementById("chatInput").addEventListener("input", function () {
        this.style.height = "auto";
        this.style.height = Math.min(this.scrollHeight, 100) + "px";
    });

    // Initialize editor when DOM is loaded
    initEditor();
});

// Editor Functions
function initEditor() {
    // Check if editor container exists
    const editorContainer = document.getElementById("editorContainer");
    if (!editorContainer) return;

    // Set up event listeners for editor buttons
    const toggleBtn = document.getElementById("toggleModeBtn");
    const generateBtn = document.getElementById("generateBtn");
    const exportBtn = document.getElementById("exportBtn");

    if (toggleBtn) toggleBtn.addEventListener("click", toggleEditorMode);
    if (generateBtn) generateBtn.addEventListener("click", generateContent);
    if (exportBtn) exportBtn.addEventListener("click", exportEditorContent);

    // Initialize cards mode
    initCardsMode();

    // Initialize sheets mode (will be hidden initially)
    initSheetsMode();
}

function toggleEditorMode() {
    const cardsMode = document.getElementById("cardsMode");
    const sheetsMode = document.getElementById("sheetsMode");
    const modeIcon = document.getElementById("modeIcon");
    const modeText = document.getElementById("modeText");

    if (!cardsMode || !sheetsMode || !modeIcon || !modeText) return;

    if (editorState.mode === "cards") {
        // Switch to sheets mode
        cardsMode.classList.add("hidden");
        sheetsMode.classList.remove("hidden");
        modeIcon.textContent = "📋";
        modeText.textContent = "Карточки";
        editorState.mode = "sheets";

        // Update spreadsheet with current node data
        updateSpreadsheetFromNodes();
    } else {
        // Switch to cards mode
        sheetsMode.classList.add("hidden");
        cardsMode.classList.remove("hidden");
        modeIcon.textContent = "📊";
        modeText.textContent = "Таблицы";
        editorState.mode = "cards";
    }
}

function generateContent() {
    if (editorState.mode === "cards") {
        // Generate nodes from AI or other logic
        generateNodes();
    } else {
        // Generate spreadsheet from nodes
        updateSpreadsheetFromNodes();
    }
}

function initCardsMode() {
    const workspace = document.getElementById("cardsWorkspace");
    const nodesContainer = document.getElementById("nodesContainer");

    if (!workspace || !nodesContainer) return;

    // Set up workspace events
    workspace.addEventListener("mousedown", startWorkspacePan);
    workspace.addEventListener("contextmenu", showContextMenu);

    // Example: Create some initial nodes
    createSampleNodes();
}

function initSheetsMode() {
    const spreadsheet = document.getElementById("spreadsheet");
    if (!spreadsheet) return;

    // Initialize spreadsheet
    jspreadsheet(spreadsheet, {
        data: [[]],
        columns: [
            { title: "ID", width: "80px" },
            { title: "Тип", width: "120px" },
            { title: "Название", width: "200px" },
            { title: "Описание", width: "300px" },
        ],
        style: {
            fontSize: "14px",
            fontFamily: "system-ui, sans-serif",
            color: "var(--text-p)",
            backgroundColor: "var(--bg-p)",
            borderColor: "var(--bd)",
        },
        // Add more configuration as needed
    });
}

function createSampleNodes() {
    const nodes = [
        {
            id: "node-1",
            type: "material",
            title: "Стальной лист",
            x: 100,
            y: 100,
            fields: [
                {
                    id: "description",
                    label: "Описание",
                    value: "Стальной лист 2мм",
                },
                { id: "quantity", label: "Количество", value: "5" },
            ],
        },
        {
            id: "node-2",
            type: "operation",
            title: "Резка",
            x: 400,
            y: 100,
            fields: [
                {
                    id: "description",
                    label: "Описание",
                    value: "Лазерная резка",
                },
                { id: "time", label: "Время", value: "30 мин" },
            ],
        },
    ];

    editorState.nodes = nodes;
    renderAllNodes();
}

function renderAllNodes() {
    const nodesContainer = document.getElementById("nodesContainer");
    if (!nodesContainer) return;

    nodesContainer.innerHTML = "";

    editorState.nodes.forEach((node) => {
        renderNode(node);
    });
}

function renderNode(node) {
    const nodeElement = document.createElement("div");
    nodeElement.className = "node";
    nodeElement.id = `node-${node.id}`;
    nodeElement.style.left = `${node.x}px`;
    nodeElement.style.top = `${node.y}px`;
    nodeElement.style.position = "absolute";
    nodeElement.style.cursor = "move";
    nodeElement.style.transform = "translateZ(0)";
    // Ensure nodes container has proper positioning
    const nodesContainer = document.getElementById("nodesContainer");
    if (nodesContainer) {
        nodesContainer.style.position = "relative";
        nodesContainer.style.width = "100%";
        nodesContainer.style.height = "100%";
    }

    // Node header
    const header = document.createElement("div");
    header.className = "node-header";
    header.innerHTML = `
        <div style="display: flex; align-items: center; gap: 8px;">
            <div class="node-type-dot" style="background: var(--node-type-${node.type});"></div>
            <span>${node.title}</span>
        </div>
        <div class="node-actions">
            <button class="node-action-btn" onclick="editNode('${node.id}')">✏️</button>
            <button class="node-action-btn" onclick="deleteNode('${node.id}')">🗑️</button>
        </div>
    `;

    // Node content
    const content = document.createElement("div");
    content.className = "node-content";

    node.fields.forEach((field) => {
        const fieldElement = document.createElement("div");
        fieldElement.className = "node-field";
        fieldElement.innerHTML = `
            <div class="field-label">${field.label}</div>
            <div class="field-value">${field.value}</div>
        `;
        content.appendChild(fieldElement);
    });

    nodeElement.appendChild(header);
    nodeElement.appendChild(content);
    nodesContainer.appendChild(nodeElement);

    // Set up drag events
    setupNodeDrag(nodeElement, node.id);
}

function setupNodeDrag(nodeElement, nodeId) {
    let isDragging = false;
    let offsetX, offsetY;
    let startX, startY;

    // Store node reference
    const node = editorState.nodes.find((n) => n.id === nodeId);
    if (!node) return;

    // Get the workspace element for proper coordinate calculation
    const workspace = document.getElementById("cardsWorkspace");
    if (!workspace) return;

    // Mouse down handler
    const onMouseDown = (e) => {
        // Don't drag if clicking on action buttons
        if (e.target.closest(".node-action-btn")) return;

        console.log("Node drag started:", nodeId);
        isDragging = true;

        // Calculate offset from mouse to node corner
        const rect = nodeElement.getBoundingClientRect();
        // Calculate offset from mouse to node corner (relative to workspace)
        const workspaceRect = workspace.getBoundingClientRect();
        offsetX = e.clientX - rect.left;
        offsetY = e.clientY - rect.top;

        // Set initial position if not set
        if (nodeElement.style.left === "" || nodeElement.style.top === "") {
            nodeElement.style.left = `${rect.left - workspaceRect.left}px`;
            nodeElement.style.top = `${rect.top - workspaceRect.top}px`;
        }

        // Store initial mouse position
        startX = e.clientX;
        startY = e.clientY;

        // Visual feedback
        nodeElement.style.zIndex = "20";
        nodeElement.style.cursor = "grabbing";
        document.body.style.cursor = "grabbing";
        nodeElement.classList.add("dragging");

        e.preventDefault();
        e.stopPropagation();

        // Add temporary move and up handlers
        document.addEventListener("mousemove", onMouseMove);
        document.addEventListener("mouseup", onMouseUp);
        console.log("Drag handlers added");
    };

    // Mouse move handler
    const onMouseMove = (e) => {
        if (!isDragging) return;

        console.log("Mouse move during drag:", e.clientX, e.clientY);
        // Calculate new position based on mouse movement
        const workspaceRect = workspace.getBoundingClientRect();
        const newX = e.clientX - workspaceRect.left - offsetX;
        const newY = e.clientY - workspaceRect.top - offsetY;

        console.log(`New position: X=${newX}, Y=${newY}`);
        console.log(
            `Workspace rect: ${workspaceRect.left}, ${workspaceRect.top}, ${workspaceRect.width}, ${workspaceRect.height}`,
        );

        // Update element position
        nodeElement.style.left = `${newX}px`;
        nodeElement.style.top = `${newY}px`;

        // Optional: Add boundary constraints later if needed
        // const workspaceRect = workspace.getBoundingClientRect();
        // const nodeWidth = nodeElement.offsetWidth;
        // const nodeHeight = nodeElement.offsetHeight;
        // const constrainedX = Math.max(0, Math.min(newX, workspaceRect.width - nodeWidth));
        // const constrainedY = Math.max(0, Math.min(newY, workspaceRect.height - nodeHeight));
        // nodeElement.style.left = `${constrainedX}px`;
        // nodeElement.style.top = `${constrainedY}px`;

        e.preventDefault();
    };

    // Mouse up handler
    const onMouseUp = (e) => {
        if (!isDragging) return;

        console.log("Drag ended");
        isDragging = false;

        // Reset visual feedback
        nodeElement.style.zIndex = "10";
        nodeElement.style.cursor = "move";
        document.body.style.cursor = "";
        nodeElement.classList.remove("dragging");

        // Update node position in state
        const rect = nodeElement.getBoundingClientRect();
        node.x = rect.left;
        node.y = rect.top;
        console.log("Node position updated:", node.x, node.y);

        // Clean up temporary event listeners
        document.removeEventListener("mousemove", onMouseMove);
        document.removeEventListener("mouseup", onMouseUp);

        e.preventDefault();
    };

    // Add mousedown listener to node header for better UX
    const header = nodeElement.querySelector(".node-header");
    if (header) {
        header.addEventListener("mousedown", onMouseDown);
    } else {
        nodeElement.addEventListener("mousedown", onMouseDown);
    }
}

function updateSpreadsheetFromNodes() {
    // This would update the spreadsheet with data from the current nodes
    // You'll need to implement this based on your spreadsheet library
    console.log("Updating spreadsheet from nodes:", editorState.nodes);
}

function generateNodes() {
    showToast("Generating nodes...", "info");
    // This would call your AI API to generate nodes based on current context
}

function exportEditorContent() {
    if (editorState.mode === "cards") {
        // Export nodes as JSON
        const data = JSON.stringify(editorState.nodes, null, 2);
        const blob = new Blob([data], { type: "application/json" });
        const url = URL.createObjectURL(blob);

        const a = document.createElement("a");
        a.href = url;
        a.download = "nodes.json";
        a.click();
    } else {
        // Export spreadsheet data
        // You'll need to implement this based on your spreadsheet library
        showToast("Exporting spreadsheet...", "info");
    }
}

// Helper functions for node management
function editNode(nodeId) {
    const node = editorState.nodes.find((n) => n.id === nodeId);
    if (!node) return;

    // Simple edit - just change title for demo
    const newTitle = prompt("Edit node title:", node.title);
    if (newTitle) {
        node.title = newTitle;
        renderAllNodes();
    }
}

function deleteNode(nodeId) {
    editorState.nodes = editorState.nodes.filter((n) => n.id !== nodeId);
    renderAllNodes();
}

function createNode(type) {
    const newNode = {
        id: `node-${editorState.nextNodeId++}`,
        type: type,
        title: `${type.charAt(0).toUpperCase() + type.slice(1)} ${editorState.nextNodeId}`,
        x: 100,
        y: 100,
        fields: [
            { id: "description", label: "Описание", value: "" },
            { id: "details", label: "Детали", value: "" },
        ],
    };

    editorState.nodes.push(newNode);
    renderAllNodes();
}

// Workspace functions
function startWorkspacePan(e) {
    if (e.button !== 0) return; // Only left mouse button

    const workspace = document.getElementById("cardsWorkspace");
    if (!workspace) return;

    workspace.classList.add("panning");
    // Add panning logic here
}

function showContextMenu(e) {
    e.preventDefault();
    // Add context menu logic here
}
