let db;
let spreadsheet;
let sheetState = {
    data: [],
    columns: [],
    currentMode: "cards", // 'cards' or 'sheets'
};

// Initialize the spreadsheet
function initSheetEditor() {
    const spreadsheetElement = document.getElementById("spreadsheet");
    if (!spreadsheetElement) return;

    // Initialize SQL.js database
    initSqlJs({
        locateFile: (file) =>
            `https://cdnjs.cloudflare.com/ajax/libs/sql.js/1.11.0/${file}`,
    })
        .then((SQL) => {
            db = new SQL.Database();
            initSpreadsheet();
        })
        .catch(console.error);
}

function initSpreadsheet() {
    const initialData = [
        ["Сталь 45", 2.5, "кг", 1500],
        ["Алюминий АД31", 1, "лист", 3200],
        ["Латунь ЛС59", 0.8, "кг", 2800],
        ["Пластик ABS", 3.2, "м", 450],
        ["Болт М8", 24, "шт", 12],
    ];

    spreadsheet = jspreadsheet(document.getElementById("spreadsheet"), {
        worksheets: [
            {
                data: initialData,
                minDimensions: [10, 4],
                columns: [
                    { type: "text", title: "Материал", width: 200 },
                    {
                        type: "numeric",
                        title: "Количество",
                        width: 120,
                        decimal: ".",
                        mask: "#.##",
                    },
                    { type: "text", title: "Ед. изм.", width: 100 },
                    {
                        type: "numeric",
                        title: "Стоимость",
                        width: 150,
                        mask: "#.## руб",
                    },
                ],
            },
        ],
        style: {
            fontSize: "14px",
            fontFamily: "monospace",
            color: "#b3ffff",
            backgroundColor: "#004040",
            borderColor: "#006666",
        },
        onchange: function (instance, cell, x, y, value) {
            syncDataToSQL();
        },
    });

    syncDataToSQL();
}

function syncDataToSQL() {
    const data = spreadsheet.getData();

    try {
        db.run("DROP TABLE IF EXISTS data");
    } catch (e) {}
    db.run(
        "CREATE TABLE data (material TEXT, quantity REAL, unit TEXT, cost REAL)",
    );

    const stmt = db.prepare("INSERT INTO data VALUES (?, ?, ?, ?)");
    data.forEach((row) => {
        if (row[0] || row[1] || row[2] || row[3]) {
            stmt.run([
                row[0] || "",
                parseFloat(row[1]) || 0,
                row[2] || "",
                parseFloat(row[3]) || 0,
            ]);
        }
    });
    stmt.free();
}

function executeSQL(sql) {
    if (!sql) return;

    try {
        syncDataToSQL();

        const result = db.exec(sql);

        if (result.length === 0) {
            syncDataFromSQL();
            return;
        }

        const columns = result[0].columns;
        const rows = result[0].values;

        const newColumns = columns.map((col, idx) => ({
            type: idx === 1 || idx === 3 ? "numeric" : "text",
            title: col,
            width: idx === 0 ? 200 : 120,
        }));

        const newData = rows.map((row) =>
            row.map((cell, idx) =>
                idx === 1 || idx === 3 ? parseFloat(cell) || 0 : cell,
            ),
        );

        spreadsheet.setColumns(newColumns);
        spreadsheet.setData(newData);
    } catch (error) {
        alert("Ошибка SQL: " + error.message);
        console.error("SQL Error:", error);
    }
}

function syncDataFromSQL() {
    try {
        const result = db.exec("SELECT * FROM data");
        if (result.length > 0) {
            const rows = result[0].values;
            const newData = rows.map((row) =>
                row.map((cell, idx) =>
                    idx === 1 || idx === 3 ? parseFloat(cell) || 0 : cell,
                ),
            );
            spreadsheet.setData(newData);
        }
    } catch (error) {
        console.error("Sync error:", error);
    }
}

// Export spreadsheet data
function exportSheetData() {
    const data = spreadsheet.getData();
    const csv = data.map((row) => row.join(",")).join("\n");
    const blob = new Blob([csv], { type: "text/csv" });
    const url = URL.createObjectURL(blob);

    const a = document.createElement("a");
    a.href = url;
    a.download = "spreadsheet_data.csv";
    a.click();
}

// Update spreadsheet from nodes data
function updateSpreadsheetFromNodes(nodes) {
    if (!nodes || nodes.length === 0) return;

    const data = nodes.map((node) => {
        return [
            node.title || "",
            node.fields?.find((f) => f.id === "quantity")?.value || "",
            node.fields?.find((f) => f.id === "unit")?.value || "",
            node.fields?.find((f) => f.id === "cost")?.value || "",
        ];
    });

    spreadsheet.setData(data);
}

// Generate nodes from spreadsheet data
function generateNodesFromSpreadsheet() {
    const data = spreadsheet.getData();
    const nodes = data.map((row, index) => {
        return {
            id: `node_${index}`,
            type: "material",
            title: row[0] || `Материал ${index + 1}`,
            x: 100 + index * 200,
            y: 100,
            fields: [
                { id: "quantity", label: "Количество", value: row[1] || "" },
                { id: "unit", label: "Ед. изм.", value: row[2] || "" },
                { id: "cost", label: "Стоимость", value: row[3] || "" },
            ],
        };
    });

    return nodes;
}

// Toggle between cards and sheets mode
function toggleSheetMode() {
    sheetState.currentMode =
        sheetState.currentMode === "cards" ? "sheets" : "cards";
    return sheetState.currentMode;
}

// Get current spreadsheet data
function getSheetData() {
    return spreadsheet ? spreadsheet.getData() : [];
}

// Set spreadsheet data
function setSheetData(data) {
    if (spreadsheet) {
        spreadsheet.setData(data);
    }
}

// Initialize the sheet editor when DOM is loaded
document.addEventListener("DOMContentLoaded", function () {
    initSheetEditor();
});
