// Complete Node Editor Implementation
// Based on the reference cards.html functionality

// Node types configuration
const nodeTypes = {
    material: {
        name: "Материал",
        color: "var(--node-type-material)",
        ports: [{ id: "output", type: "output", y: 0.5 }],
        fields: [
            {
                id: "name",
                label: "Название",
                value: "Сталь 45",
                editable: true,
            },
            {
                id: "density",
                label: "Плотность",
                value: "7.85 г/см³",
                editable: true,
            },
            { id: "grade", label: "Марка", value: "Ст3", editable: true },
        ],
    },
    dimension: {
        name: "Габариты",
        color: "var(--node-type-dimension)",
        ports: [
            { id: "input", type: "input", y: 0.5 },
            { id: "output", type: "output", y: 0.5 },
        ],
        fields: [
            { id: "length", label: "Длина", value: "100 мм", editable: true },
            { id: "width", label: "Ширина", value: "50 мм", editable: true },
            { id: "height", label: "Высота", value: "20 мм", editable: true },
            { id: "volume", label: "Объем", value: "100 см³", editable: true },
        ],
    },
    operation: {
        name: "Операция",
        color: "var(--node-type-operation)",
        ports: [
            { id: "input", type: "input", y: 0.5 },
            { id: "output", type: "output", y: 0.5 },
        ],
        fields: [
            {
                id: "name",
                label: "Название",
                value: "Токарная обработка",
                editable: true,
            },
            { id: "time", label: "Время", value: "2.5 ч", editable: true },
            {
                id: "tool",
                label: "Инструмент",
                value: "Резец Т15К6",
                editable: true,
            },
            {
                id: "machine",
                label: "Станок",
                value: "Токарный 1К62",
                editable: true,
            },
        ],
    },
    estimate: {
        name: "Смета",
        color: "var(--node-type-estimate)",
        ports: [
            { id: "input", type: "input", y: 0.5 },
            { id: "output", type: "output", y: 0.5 },
        ],
        fields: [
            { id: "name", label: "Название сметы", value: "", editable: true },
            { id: "description", label: "Описание", value: "", editable: true },
        ],
    },
};

// Editor state

// Initialize the card editor
function initCardEditor() {
    const workspace = document.getElementById("cardsWorkspace");
    const nodesContainer = document.getElementById("nodesContainer");
    const connectionsLayer = document.getElementById("connectionsLayer");

    if (!workspace || !nodesContainer || !connectionsLayer) return;

    // Set up workspace events
    setupWorkspaceEvents();

    // Set up node palette
    setupNodePalette();

    // Set up keyboard shortcuts
    setupKeyboardShortcuts();

    // Create sample nodes
    createSampleNodes();

    // Render all nodes
    renderAllNodes();
}

// Create sample nodes for demonstration
function createSampleNodes() {
    const materialNode = {
        id: editorState.nextNodeId++,
        type: "material",
        x: 100,
        y: 100,
        title: "Сталь 45",
        fields: [
            { id: "name", label: "Название", value: "Сталь 45" },
            { id: "density", label: "Плотность", value: "7.85 г/см³" },
            { id: "grade", label: "Марка", value: "Ст3" },
        ],
    };

    const dimensionNode = {
        id: editorState.nextNodeId++,
        type: "dimension",
        x: 300,
        y: 100,
        title: "Габариты детали",
        fields: [
            { id: "length", label: "Длина", value: "100 мм" },
            { id: "width", label: "Ширина", value: "50 мм" },
            { id: "height", label: "Высота", value: "20 мм" },
            { id: "volume", label: "Объем", value: "100 см³" },
        ],
    };

    const operationNode = {
        id: editorState.nextNodeId++,
        type: "operation",
        x: 500,
        y: 100,
        title: "Токарная обработка",
        fields: [
            { id: "name", label: "Название", value: "Токарная обработка" },
            { id: "time", label: "Время", value: "2.5 ч" },
            { id: "tool", label: "Инструмент", value: "Резец Т15К6" },
            { id: "machine", label: "Станок", value: "Токарный 1К62" },
        ],
    };

    editorState.nodes.push(materialNode, dimensionNode, operationNode);
}

// Render all nodes
function renderAllNodes() {
    const nodesContainer = document.getElementById("nodesContainer");
    if (!nodesContainer) return;

    nodesContainer.innerHTML = "";
    editorState.nodes.forEach((node) => {
        renderNode(node);
    });

    updateAllConnections();
}

// Render a single node
function renderNode(node) {
    const nodesContainer = document.getElementById("nodesContainer");
    if (!nodesContainer) return;

    const nodeType = nodeTypes[node.type];
    if (!nodeType) return;

    let nodeElement = document.getElementById(`node-${node.id}`);
    if (!nodeElement) {
        nodeElement = document.createElement("div");
        nodeElement.className = "node";
        nodeElement.id = `node-${node.id}`;
        nodeElement.style.left = `${node.x}px`;
        nodeElement.style.top = `${node.y}px`;

        const header = document.createElement("div");
        header.className = "node-header";

        const title = document.createElement("div");
        title.className = "node-title";
        title.textContent = node.title;

        const content = document.createElement("div");
        content.className = "node-content";

        nodeType.fields.forEach((field) => {
            const fieldElement = document.createElement("div");
            fieldElement.className = "node-field";

            const label = document.createElement("div");
            label.className = "field-label";
            label.textContent = field.label;

            const value = document.createElement("div");
            value.className = "field-value";
            value.textContent = field.value;

            fieldElement.appendChild(label);
            fieldElement.appendChild(value);
            content.appendChild(fieldElement);
        });

        header.appendChild(title);
        nodeElement.appendChild(header);
        nodeElement.appendChild(content);
        nodesContainer.appendChild(nodeElement);

        setupNodeEvents(nodeElement, node.id);
    }

    // Update position if node exists
    nodeElement.style.left = `${node.x}px`;
    nodeElement.style.top = `${node.y}px`;
}

// Set up node events (drag, select, etc.)
function setupNodeEvents(nodeElement, nodeId) {
    let startX, startY, initialX, initialY;
    let isDragging = false;

    nodeElement.addEventListener("mousedown", (e) => {
        if (e.button !== 0) return; // Only left mouse button

        const node = editorState.nodes.find((n) => n.id === nodeId);
        if (!node) return;

        startX = e.clientX;
        startY = e.clientY;
        initialX = node.x;
        initialY = node.y;
        isDragging = true;

        // Select the node
        selectNode(nodeId);

        e.preventDefault();
    });

    document.addEventListener("mousemove", (e) => {
        if (!isDragging) return;

        const dx = e.clientX - startX;
        const dy = e.clientY - startY;

        const node = editorState.nodes.find((n) => n.id === nodeId);
        if (node) {
            node.x = initialX + dx;
            node.y = initialY + dy;
            nodeElement.style.left = `${node.x}px`;
            nodeElement.style.top = `${node.y}px`;

            // Update connections
            updateConnectionsForNode(nodeId);
        }
    });

    document.addEventListener("mouseup", () => {
        isDragging = false;
    });
}

// Create a new node
function createNode(type) {
    const nodeType = nodeTypes[type];
    if (!nodeType) return;

    const newNode = {
        id: editorState.nextNodeId++,
        type: type,
        x: 100,
        y: 100,
        title: nodeType.name,
        fields: nodeType.fields.map((field) => ({
            id: field.id,
            label: field.label,
            value: field.value,
        })),
    };

    editorState.nodes.push(newNode);
    renderNode(newNode);
    return newNode;
}

// Delete a node
function deleteNode(nodeId) {
    const nodeIndex = editorState.nodes.findIndex((n) => n.id === nodeId);
    if (nodeIndex === -1) return;

    // Remove node from DOM
    const nodeElement = document.getElementById(`node-${nodeId}`);
    if (nodeElement) {
        nodeElement.remove();
    }

    // Remove node from state
    editorState.nodes.splice(nodeIndex, 1);

    // Remove any connections involving this node
    editorState.connections = editorState.connections.filter(
        (conn) => conn.from.nodeId !== nodeId && conn.to.nodeId !== nodeId,
    );

    // Update connections layer
    updateAllConnections();
}

// Select a node
function selectNode(nodeId) {
    // Clear previous selection
    document.querySelectorAll(".node.selected").forEach((el) => {
        el.classList.remove("selected");
    });

    // Select new node
    const nodeElement = document.getElementById(`node-${nodeId}`);
    if (nodeElement) {
        nodeElement.classList.add("selected");
    }
}

// Set up workspace events (pan, zoom, etc.)
function setupWorkspaceEvents() {
    const workspace = document.getElementById("cardsWorkspace");
    if (!workspace) return;

    let isPanning = false;
    let startX, startY;
    let startOffsetX, startOffsetY;

    workspace.addEventListener("mousedown", (e) => {
        if (e.button === 1) {
            // Middle mouse button for panning
            isPanning = true;
            startX = e.clientX;
            startY = e.clientY;
            startOffsetX = editorState.offset.x;
            startOffsetY = editorState.offset.y;
            workspace.style.cursor = "grabbing";
            e.preventDefault();
        }
    });

    document.addEventListener("mousemove", (e) => {
        if (!isPanning) return;

        const dx = e.clientX - startX;
        const dy = e.clientY - startY;

        editorState.offset.x = startOffsetX + dx;
        editorState.offset.y = startOffsetY + dy;

        updateWorkspaceTransform();
    });

    document.addEventListener("mouseup", () => {
        isPanning = false;
        workspace.style.cursor = "";
    });

    // Zoom with mouse wheel
    workspace.addEventListener("wheel", (e) => {
        if (e.ctrlKey) {
            e.preventDefault();
            const delta = e.deltaY > 0 ? 0.9 : 1.1;
            zoomWorkspace(delta, e.clientX, e.clientY);
        }
    });
}

// Zoom workspace
function zoomWorkspace(delta, clientX, clientY) {
    const previousScale = editorState.scale;
    editorState.scale *= delta;
    editorState.scale = Math.max(0.1, Math.min(5, editorState.scale));

    const workspace = document.getElementById("cardsWorkspace");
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

// Update workspace transform (scale and offset)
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

// Reset view (scale and offset)
function resetView() {
    editorState.scale = 1;
    editorState.offset = { x: 0, y: 0 };
    updateWorkspaceTransform();
}

// Set up node palette events
function setupNodePalette() {
    const palette = document.getElementById("nodePalette");
    if (!palette) return;

    // Add click handlers for each node type
    Object.keys(nodeTypes).forEach((type) => {
        const paletteItem = document.querySelector(
            `.palette-node-type[data-type="${type}"]`,
        );
        if (paletteItem) {
            paletteItem.addEventListener("click", () => {
                createNode(type);
            });
        }
    });
}

// Update all connections
function updateAllConnections() {
    const connectionsLayer = document.getElementById("connectionsLayer");
    if (!connectionsLayer) return;

    connectionsLayer.innerHTML = "";
    editorState.connections.forEach((connection) => {
        renderConnection(connection);
    });
}

// Update connections for a specific node
function updateConnectionsForNode(nodeId) {
    const connections = editorState.connections.filter(
        (conn) => conn.from.nodeId === nodeId || conn.to.nodeId === nodeId,
    );

    connections.forEach((connection) => {
        renderConnection(connection);
    });
}

// Render a connection between nodes
function renderConnection(connection) {
    const connectionsLayer = document.getElementById("connectionsLayer");
    if (!connectionsLayer) return;

    const fromNode = editorState.nodes.find(
        (n) => n.id === connection.from.nodeId,
    );
    const toNode = editorState.nodes.find((n) => n.id === connection.to.nodeId);

    if (!fromNode || !toNode) return;

    const fromNodeElement = document.getElementById(`node-${fromNode.id}`);
    const toNodeElement = document.getElementById(`node-${toNode.id}`);

    if (!fromNodeElement || !toNodeElement) return;

    const fromRect = fromNodeElement.getBoundingClientRect();
    const toRect = toNodeElement.getBoundingClientRect();
    const workspaceRect = connectionsLayer.getBoundingClientRect();

    // Calculate port positions
    const fromPortX = fromRect.left + fromRect.width / 2 - workspaceRect.left;
    const fromPortY = fromRect.top + fromRect.height / 2 - workspaceRect.top;
    const toPortX = toRect.left + toRect.width / 2 - workspaceRect.left;
    const toPortY = toRect.top + toRect.height / 2 - workspaceRect.top;

    // Create SVG path for connection
    const path = document.createElementNS("http://www.w3.org/2000/svg", "path");
    path.setAttribute(
        "d",
        `M ${fromPortX} ${fromPortY} C ${fromPortX + 100} ${fromPortY}, ${toPortX - 100} ${toPortY}, ${toPortX} ${toPortY}`,
    );
    path.setAttribute("stroke", "#00cccc");
    path.setAttribute("stroke-width", "2");
    path.setAttribute("fill", "none");
    path.className = "connection";

    connectionsLayer.appendChild(path);
}

// Create a connection between nodes
function createConnection(fromNodeId, fromPortId, toNodeId, toPortId) {
    const connection = {
        id: editorState.nextConnectionId++,
        from: {
            nodeId: fromNodeId,
            portId: fromPortId,
        },
        to: {
            nodeId: toNodeId,
            portId: toPortId,
        },
    };

    editorState.connections.push(connection);
    renderConnection(connection);
    return connection;
}

// Set up keyboard shortcuts
function setupKeyboardShortcuts() {
    document.addEventListener("keydown", (e) => {
        // Delete selected nodes
        if (e.key === "Delete" || e.key === "Backspace") {
            const selectedNodes = document.querySelectorAll(".node.selected");
            selectedNodes.forEach((nodeElement) => {
                const nodeId = parseInt(nodeElement.id.replace("node-", ""));
                deleteNode(nodeId);
            });
        }
    });
}

// Export editor content as JSON
function exportEditorContent() {
    const data = {
        nodes: editorState.nodes,
        connections: editorState.connections,
        groups: editorState.groups,
    };

    const json = JSON.stringify(data, null, 2);
    const blob = new Blob([json], { type: "application/json" });
    const url = URL.createObjectURL(blob);

    const a = document.createElement("a");
    a.href = url;
    a.download = "editor_content.json";
    a.click();
}

// Generate nodes from AI or other logic
function generateNodes() {
    // This would be connected to the AI model
    // For now, just create some sample nodes
    createSampleNodes();
    renderAllNodes();
}

// Edit a node
function editNode(nodeId) {
    const node = editorState.nodes.find((n) => n.id === nodeId);
    if (!node) return;

    const newTitle = prompt("Edit node title:", node.title);
    if (newTitle !== null && newTitle.trim() !== "") {
        node.title = newTitle.trim();
        renderNode(node);
    }
}

// Clear selection
function clearSelection() {
    editorState.selectedNodes.forEach((node) => {
        node.selected = false;
    });
    editorState.selectedNodes = [];

    // Remove selected class from all nodes
    document.querySelectorAll(".node.selected").forEach((el) => {
        el.classList.remove("selected");
    });
}

// Update counters (placeholder for future functionality)
function updateCounters() {
    // This function can be expanded to update various counters
    console.log("Updating counters...");
}

// Update all connections
function updateAllConnections() {
    editorState.connections.forEach((connection) => {
        renderConnection(connection);
    });
}

// Set up node drag functionality
function setupNodeDrag(nodeElement, nodeId) {
    let startX, startY, initialX, initialY;
    let isDragging = false;

    const node = editorState.nodes.find((n) => n.id === nodeId);
    if (!node) return;

    nodeElement.addEventListener("mousedown", (e) => {
        if (e.button !== 0) return; // Only left mouse button

        // Don't drag if clicking on action buttons
        if (e.target.closest(".node-action-btn")) return;

        startX = e.clientX;
        startY = e.clientY;
        initialX = node.x;
        initialY = node.y;
        isDragging = true;

        // Bring to front
        const nodesContainer = document.getElementById("nodesContainer");
        if (nodesContainer) {
            nodesContainer.appendChild(nodeElement);
        }

        // Select the node
        selectNode(nodeId);

        e.preventDefault();
    });

    document.addEventListener("mousemove", (e) => {
        if (!isDragging) return;

        const dx = e.clientX - startX;
        const dy = e.clientY - startY;

        node.x = initialX + dx;
        node.y = initialY + dy;

        nodeElement.style.left = `${node.x}px`;
        nodeElement.style.top = `${node.y}px`;

        // Update connections
        updateConnectionsForNode(nodeId);
    });

    document.addEventListener("mouseup", () => {
        isDragging = false;
    });
}

// Initialize the editor when DOM is loaded
document.addEventListener("DOMContentLoaded", function () {
    initCardEditor();
});
