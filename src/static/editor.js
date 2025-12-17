// Main Editor Logic
// This file handles the core editor functionality and integration between modes

// Editor state
let editorState = {
    mode: "cards", // 'cards' or 'sheets'
    nodes: [],
    connections: [],
    selectedNodes: [],
    selectedConnection: null,
    scale: 1,
    offset: { x: 0, y: 0 },
    isDragging: false,
    isPanning: false,
    isConnecting: false,
    connectionStart: null,
    clipboard: null,
    nextNodeId: 1,
    nextConnectionId: 1,
    nextGroupId: 1,
    workspaceStartPan: { x: 0, y: 0 },
    initialPanOffset: { x: 0, y: 0 },
    contextMenuType: null,
    contextMenuTargetId: null,
};

// Initialize the editor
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

    // Initialize editor state
    editorState.mode = "cards";
    editorState.nodes = [];
    editorState.connections = [];

    // Initialize cards mode
    initCardsMode();

    // Initialize sheets mode (will be hidden initially)
    initSheetsMode();
}

// Initialize cards mode
function initCardsMode() {
    const workspace = document.getElementById("cardsWorkspace");
    const nodesContainer = document.getElementById("nodesContainer");

    if (!workspace || !nodesContainer) return;

    // Set up workspace events
    workspace.addEventListener("mousedown", startWorkspacePan);
    workspace.addEventListener("contextmenu", showContextMenu);

    // Initialize card editor
    if (typeof initCardEditor === "function") {
        initCardEditor();
    }

    // Set up node palette events
    if (typeof setupNodePalette === "function") {
        setupNodePalette();
    }
}

// Initialize sheets mode
function initSheetsMode() {
    const spreadsheet = document.getElementById("spreadsheet");
    if (!spreadsheet) return;

    // Initialize spreadsheet editor
    if (typeof initSheetEditor === "function") {
        initSheetEditor();
    }
}

// Toggle between editor modes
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
        if (typeof updateSpreadsheetFromNodes === "function") {
            updateSpreadsheetFromNodes();
        }
    } else {
        // Switch to cards mode
        sheetsMode.classList.add("hidden");
        cardsMode.classList.remove("hidden");
        modeIcon.textContent = "📊";
        modeText.textContent = "Таблицы";
        editorState.mode = "cards";
    }
}

// Generate content based on current mode
function generateContent() {
    showToast("Generating content...", "info");

    if (editorState.mode === "cards") {
        // Generate nodes from AI or other logic
        if (typeof generateNodes === "function") {
            generateNodes();
        }
    } else {
        // Generate spreadsheet from nodes
        if (typeof updateSpreadsheetFromNodes === "function") {
            updateSpreadsheetFromNodes();
        }
    }
}

// Export editor content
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
        if (typeof exportSheetData === "function") {
            exportSheetData();
        }
    }
}

// Helper functions for node management
function selectNode(nodeId, addToSelection = false) {
    const node = editorState.nodes.find((n) => n.id === nodeId);
    if (!node) return;

    if (!addToSelection) clearSelection();

    if (!node.selected) {
        node.selected = true;
        editorState.selectedNodes.push(node);
        if (typeof renderNode === "function") {
            renderNode(node);
        }
    }
}

function clearSelection() {
    editorState.selectedNodes.forEach((node) => {
        node.selected = false;
        if (typeof renderNode === "function") {
            renderNode(node);
        }
    });
    editorState.selectedNodes = [];
}

// Workspace pan functionality
function startWorkspacePan(e) {
    const workspace = document.getElementById("cardsWorkspace");
    if (!workspace || e.button !== 1) return; // Middle mouse button

    editorState.isPanning = true;
    editorState.workspaceStartPan.x = e.clientX;
    editorState.workspaceStartPan.y = e.clientY;
    editorState.initialPanOffset.x = editorState.offset.x;
    editorState.initialPanOffset.y = editorState.offset.y;
    workspace.style.cursor = "grabbing";

    e.preventDefault();
}

// Workspace zoom functionality
function zoomWorkspace(delta, clientX, clientY) {
    const previousScale = editorState.scale;
    editorState.scale *= delta;
    editorState.scale = Math.max(0.1, Math.min(5, editorState.scale));

    const workspace = document.getElementById("cardsWorkspace");
    if (!workspace) return;

    const rect = workspace.getBoundingClientRect();
    const workspaceX = clientX - rect.left;
    const workspaceY = clientY - rect.top;

    // Adjust offset to zoom toward mouse position
    const worldX = (workspaceX - editorState.offset.x) / previousScale;
    const worldY = (workspaceY - editorState.offset.y) / previousScale;

    editorState.offset.x = workspaceX - worldX * editorState.scale;
    editorState.offset.y = workspaceY - worldY * editorState.scale;

    updateWorkspaceTransform();
}

// Update workspace transform
function updateWorkspaceTransform() {
    const nodesContainer = document.getElementById("nodesContainer");
    const connectionsLayer = document.getElementById("connectionsLayer");

    if (nodesContainer) {
        nodesContainer.style.transform = `
            translate(${editorState.offset.x}px, ${editorState.offset.y}px)
            scale(${editorState.scale})
        `;
    }

    if (connectionsLayer) {
        connectionsLayer.style.transform = `
            translate(${editorState.offset.x}px, ${editorState.offset.y}px)
            scale(${editorState.scale})
        `;
    }
}

// Reset view
function resetView() {
    editorState.scale = 1;
    editorState.offset = { x: 0, y: 0 };
    updateWorkspaceTransform();
}

// Show context menu
function showContextMenu(e) {
    e.preventDefault();
    // Context menu implementation would go here
}

// Set up keyboard shortcuts
function setupKeyboardShortcuts() {
    document.addEventListener("keydown", (e) => {
        // Delete selected nodes
        if (e.key === "Delete" || e.key === "Backspace") {
            const selectedNodes = document.querySelectorAll(".node.selected");
            selectedNodes.forEach((nodeElement) => {
                const nodeId = parseInt(nodeElement.id.replace("node-", ""));
                if (typeof deleteNode === "function") {
                    deleteNode(nodeId);
                }
            });
        }
    });
}

// Initialize the editor when DOM is loaded
document.addEventListener("DOMContentLoaded", function () {
    if (typeof init === "function") {
        init()
            .then(() => {
                loadDrawings();
                setupResizers();
                connectWebSocket();
                initEditor();
            })
            .catch((error) => {
                console.error("Initialization failed:", error);
                showToast("Ошибка инициализации приложения", "error");
            });
    }
});
