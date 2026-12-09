
/* =========================================================
   01. DEVICE DATA
========================================================= */

const DEVICES = JSON.parse(
    document.body.dataset.devices || "[]"
);

/* =========================================================
   02. HELPER FUNCTIONS
========================================================= */

function val(id) {
    const element = document.getElementById(id);
    return element ? element.value.trim() : "";
}

function escapeHTML(value) {
    return String(value ?? "").replace(/[&<>"']/g, character => ({
        "&": "&amp;",
        "<": "&lt;",
        ">": "&gt;",
        '"': "&quot;",
        "'": "&#39;"
    })[character]);
}

/* =========================================================
   03. ROUTER DEVICE MONITORING
========================================================= */

let monitoringInProgress = false;
const routerHistory = {};
const MAX_HISTORY = 24;

function recordRouterHistory(device) {
    const name = String(device.device || "Unknown");

    if (!routerHistory[name]) {
        routerHistory[name] = {
            cpu: [],
            memory: []
        };
    }

    const cpu = Number(device.cpu_percent);
    const memory = Number(device.memory_percent);

    routerHistory[name].cpu.push(
        Number.isFinite(cpu) ? Math.max(0, Math.min(100, cpu)) : null
    );

    routerHistory[name].memory.push(
        Number.isFinite(memory) ? Math.max(0, Math.min(100, memory)) : null
    );

    routerHistory[name].cpu =
        routerHistory[name].cpu.slice(-MAX_HISTORY);

    routerHistory[name].memory =
        routerHistory[name].memory.slice(-MAX_HISTORY);
}

function createSparkline(values, type) {
    const width = 220;
    const height = 48;
    const padding = 6;

    const validValues = values.filter(
        value => value !== null &&
                 value !== undefined &&
                 Number.isFinite(value)
    );

    if (!validValues.length) {
        return `<svg class="router-sparkline" viewBox="0 0 220 48"></svg>`;
    }

    const min = Math.min(...validValues);
    const max = Math.max(...validValues);

    const center = (min + max) / 2;
    const range = Math.max(max - min, 0.05);
    const visualMin = center - range * 0.7;
    const visualMax = center + range * 0.7;

    const points = values.map((value, index) => {
        if (value === null || !Number.isFinite(value)) {
            return null;
        }

        const x = padding +
            index * ((width - padding * 2) /
            Math.max(values.length - 1, 1));

        const normalized = (value - visualMin) /
            (visualMax - visualMin);

        const y = height - padding -
            normalized * (height - padding * 2);

        return {
            x,
            y: Math.max(padding, Math.min(height - padding, y)),
            value
        };
    }).filter(Boolean);

    if (!points.length) return "";

    const linePoints = points.map(
        point => `${point.x},${point.y}`
    ).join(" ");

    const first = points[0];
    const last = points[points.length - 1];

    const areaPoints = [
        `${first.x},${height}`,
        ...points.map(point => `${point.x},${point.y}`),
        `${last.x},${height}`
    ].join(" ");

    const color = type === "cpu" ? "#7295ff" : "#35ce98";

    const markers = points.map((point, index) => `
        <circle
            cx="${point.x}"
            cy="${point.y}"
            r="${index === points.length - 1 ? 3 : 1.8}"
            fill="${color}"
            opacity="${index === points.length - 1 ? 1 : 0.65}"
        />
    `).join("");

    return `
        <svg class="router-sparkline"
             viewBox="0 0 ${width} ${height}"
             preserveAspectRatio="none">

            <defs>
                <linearGradient id="gradient-${type}"
                    x1="0" y1="0" x2="0" y2="1">
                    <stop offset="0%"
                        stop-color="${color}"
                        stop-opacity="0.25"/>
                    <stop offset="100%"
                        stop-color="${color}"
                        stop-opacity="0.01"/>
                </linearGradient>
            </defs>

            <line class="chart-gridline"
                x1="0" y1="12"
                x2="${width}" y2="12"/>

            <line class="chart-gridline"
                x1="0" y1="36"
                x2="${width}" y2="36"/>

            <polygon
                points="${areaPoints}"
                fill="url(#gradient-${type})"/>

            <polyline
                class="chart-line ${type}-line"
                points="${linePoints}"/>

            ${markers}

        </svg>
    `;
}

function formatMonitoringPercent(value) {
    if (
        value === null ||
        value === undefined ||
        value === "" ||
        !Number.isFinite(Number(value))
    ) {
        return "N/A";
    }

    return `${Number(value).toFixed(2)}%`;
}

function renderRouterAddresses(addresses) {
    if (!Array.isArray(addresses) || !addresses.length) {
        return `
            <div class="router-address-empty">
                No address available
            </div>
        `;
    }

    return addresses.map(address => `
        <div class="router-address-row">
            <span class="router-address-interface">
                ${escapeHTML(address.interface || "—")}
            </span>

            <span class="router-address-value">
                ${escapeHTML(address.address || "—")}
            </span>
        </div>
    `).join("");
}

function renderRouterMonitoring(devices) {
    const container = document.getElementById(
        "router-monitoring-results"
    );

    if (!Array.isArray(devices) || devices.length === 0) {
        container.innerHTML = `
            <div class="router-empty">
                No router monitoring information available.
            </div>
        `;
        return;
    }

    devices.forEach(device => recordRouterHistory(device));

    container.innerHTML = devices.map(device => {
        const status = String(
            device.status || "UNKNOWN"
        ).toUpperCase();

        const online = status === "RUNNING";

        const statusClass = online
            ? "router-online"
            : status === "UNKNOWN"
                ? "router-error"
                : "router-offline";

        const statusText = online ? "RUNNING" : status;

        const cpuValue = Number(device.cpu_percent);
        const memoryValue = Number(device.memory_percent);

        const validCpu = Number.isFinite(cpuValue);
        const validMemory = Number.isFinite(memoryValue);

        const cpu = validCpu
            ? Math.max(0, Math.min(100, cpuValue))
            : 0;

        const memory = validMemory
            ? Math.max(0, Math.min(100, memoryValue))
            : 0;

        const history = routerHistory[
            String(device.device || "Unknown")
        ] || { cpu: [], memory: [] };

        const ipv4 = Array.isArray(device.ipv4)
            ? device.ipv4
            : [];

        const ipv6 = Array.isArray(device.ipv6)
            ? device.ipv6
            : [];

        const message = device.message
            ? escapeHTML(device.message)
            : "";

        return `
            <article class="router-card">

                <div class="router-top">
                    <div class="router-identity">
                        <div class="router-avatar">◈</div>

                        <div>
                            <div class="router-name">
                                ${escapeHTML(device.device || "Unknown Device")}
                            </div>

                            <div class="router-type">
                                ${escapeHTML(device.device_type || "FRR Network Device")}
                            </div>
                        </div>
                    </div>

                    <span class="router-status ${statusClass}">
                        ${escapeHTML(statusText)}
                    </span>
                </div>

                <div class="router-resource-grid">

                    <div class="router-resource">
                        <div class="router-resource-top">
                            <span class="router-resource-label">
                                CPU USAGE
                            </span>
                            <span class="router-resource-icon">◫</span>
                        </div>

                        <div class="router-resource-number cpu">
                            ${formatMonitoringPercent(device.cpu_percent)}
                        </div>

                        <div class="resource-track">
                            <div class="resource-fill cpu-fill"
                                style="width:${cpu}%">
                            </div>
                        </div>
                    </div>

                    <div class="router-resource">
                        <div class="router-resource-top">
                            <span class="router-resource-label">
                                MEMORY USAGE
                            </span>
                            <span class="router-resource-icon">▤</span>
                        </div>

                        <div class="router-resource-number memory">
                            ${formatMonitoringPercent(device.memory_percent)}
                        </div>

                        <div class="resource-track">
                            <div class="resource-fill memory"
                                style="width:${memory}%">
                            </div>
                        </div>
                    </div>

                </div>

                <div class="router-chart-wrap">
                    <div class="router-chart-heading">
                        <span>CPU PERFORMANCE HISTORY</span>
                        <span>LAST ${history.cpu.length} READINGS</span>
                    </div>

                    ${createSparkline(history.cpu, "cpu")}
                </div>

                <div class="router-chart-wrap">
                    <div class="router-chart-heading">
                        <span>MEMORY PERFORMANCE HISTORY</span>
                        <span>LAST ${history.memory.length} READINGS</span>
                    </div>

                    ${createSparkline(history.memory, "memory")}
                </div>

                <hr class="router-divider">

                <div class="router-section-title">
                    MEMORY ALLOCATION
                </div>

                <div class="router-meta-grid">
                    <div class="router-meta-item">
                        <div class="router-meta-label">
                            MEMORY USED / TOTAL
                        </div>

                        <div class="router-meta-value">
                            ${escapeHTML(device.memory_usage || "Unavailable")}
                        </div>
                    </div>

                    <div class="router-meta-item">
                        <div class="router-meta-label">
                            MEMORY LIMIT
                        </div>

                        <div class="router-meta-value">
                            ${escapeHTML(device.memory_limit || "Unavailable")}
                        </div>
                    </div>
                </div>

                <details class="network-address-dropdown">
                    <summary>
                        Network Addressing

                        <span class="network-address-count">
                            ${ipv4.length + ipv6.length} ADDRESSES
                        </span>
                    </summary>

                    <div class="network-address-content">
                        <div class="router-address-group">
                            <div class="router-detail-label">
                                IPv4 ADDRESSES
                            </div>

                            ${renderRouterAddresses(ipv4)}
                        </div>

                        <div class="router-address-group">
                            <div class="router-detail-label">
                                IPv6 ADDRESSES
                            </div>

                            ${renderRouterAddresses(ipv6)}
                        </div>
                    </div>
                </details>

                <hr class="router-divider">

                <div class="router-meta-grid">
                    <div class="router-meta-item">
                        <div class="router-meta-label">
                            CONTAINER
                        </div>

                        <div class="router-meta-value">
                            ${escapeHTML(device.container || "Unavailable")}
                        </div>
                    </div>

                    <div class="router-meta-item">
                        <div class="router-meta-label">
                            UPTIME
                        </div>

                        <div class="router-meta-value">
                            ${escapeHTML(device.uptime || "Unavailable")}
                        </div>
                    </div>
                </div>

                ${message && (!device.success || !online) ? `
                    <div class="router-card-message ${online ? "" : "error"}">
                        ${message}
                    </div>
                ` : ""}

            </article>
        `;
    }).join("");
}

async function refreshRouterMonitoring() {
    if (monitoringInProgress) {
        return;
    }

    monitoringInProgress = true;

    const refreshButton = document.getElementById(
        "router-refresh-button"
    );

    if (refreshButton) {
        refreshButton.disabled = true;
        refreshButton.textContent = "Refreshing...";
    }

    try {
        const response = await fetch("/monitoring", {
            method: "GET",
            cache: "no-store"
        });

        const data = await response.json();

        if (!response.ok) {
            throw new Error(
                data.message || `Server error: ${response.status}`
            );
        }

        let devices;

        if (Array.isArray(data)) {
            devices = data;
        } else if (
            data &&
            data.success !== false &&
            Array.isArray(data.devices)
        ) {
            devices = data.devices;
        } else {
            throw new Error(
                data.message || "Invalid monitoring response."
            );
        }

        renderRouterMonitoring(devices);

        document.getElementById("router-last-update").textContent =
            "Updated " + new Date().toLocaleTimeString();

    } catch (error) {
        console.error("Router monitoring error:", error);

        document.getElementById(
            "router-monitoring-results"
        ).innerHTML = `
            <div class="router-empty" style="color:var(--red)">
                Monitoring unavailable:
                ${escapeHTML(error.message)}
            </div>
        `;

        document.getElementById("router-last-update").textContent =
            "Connection error";

    } finally {
        monitoringInProgress = false;

        if (refreshButton) {
            refreshButton.disabled = false;
            refreshButton.textContent = "↻ Refresh";
        }
    }
}

/* =========================================================
   04. DEVICE SELECTION
========================================================= */

function devHtml() {
    if (!DEVICES.length) {
        return "<span class='err'>No devices found in devices.yaml.</span>";
    }

    return DEVICES.map(name => `
        <label>
            <input type="checkbox" class="dev" value="${escapeHTML(name)}">
            ${escapeHTML(name)}
        </label>
    `).join("");
}

document.getElementById("devs").innerHTML = devHtml();

function selectedDevices() {
    const selected = [
        ...document.querySelectorAll(".dev:checked")
    ].map(input => input.value);

    document.getElementById("device-count").textContent =
        `${selected.length} selected`;

    document.getElementById("stat-selected").textContent =
        selected.length;

    return selected;
}

document.getElementById("devs").addEventListener(
    "change",
    selectedDevices
);

document.getElementById("stat-devices").textContent = DEVICES.length;

/* =========================================================
   05. CONFIRMATION
========================================================= */

function confirmAndRun(op, args, message) {
    if (confirm(message)) {
        run(op, args);
    }
}

/* =========================================================
   06. INTERFACE STATE HELPERS
========================================================= */

function stateBadge(state) {
    const normalized = String(state || "UNKNOWN").toUpperCase();

    let className = "state-unknown";

    if (normalized === "UP") {
        className = "state-up";
    } else if (normalized === "DOWN") {
        className = "state-down";
    }

    return `
        <span class="state-badge ${className}">
            ${escapeHTML(normalized)}
        </span>
    `;
}

/* =========================================================
   07. INTERFACE MONITORING
========================================================= */

function renderInterfaces(results) {
    const container = document.getElementById("interface-results");

    if (!Array.isArray(results) || !results.length) {
        container.innerHTML = `
            <div class="monitoring-empty">
                No interface information was returned.
            </div>
        `;

        updateStatistics(null);
        return;
    }

    const successfulResults = results.filter(
        result => result.success && Array.isArray(result.interfaces)
    );

    if (!successfulResults.length) {
        container.innerHTML = `
            <div class="monitoring-empty">
                Unable to retrieve interface information.
                Check the execution results below.
            </div>
        `;

        updateStatistics(null);
        return;
    }

    const allInterfaces = successfulResults.flatMap(result =>
        result.interfaces.map(item => ({
            ...item,
            device: result.device
        }))
    );

    updateStatistics(allInterfaces);

    container.innerHTML = `
        <div class="table-wrap">
            <table class="interface-table">
                <thead>
                    <tr>
                        <th>Device</th>
                        <th>Interface</th>
                        <th>Administrative State</th>
                        <th>Operational State</th>
                        <th>Monitoring Source</th>
                    </tr>
                </thead>

                <tbody>
                    ${allInterfaces.map(item => `
                        <tr>
                            <td>
                                <strong>${escapeHTML(item.device || "Unknown")}</strong>
                            </td>

                            <td class="interface-name">
                                ${escapeHTML(item.name)}
                            </td>

                            <td>
                                ${stateBadge(item.administrative_state)}
                            </td>

                            <td>
                                ${stateBadge(item.operational_state)}
                            </td>

                            <td>
                                <span class="source-badge">
                                    ${escapeHTML(item.monitoring_source || "Unknown")}
                                </span>
                            </td>
                        </tr>
                    `).join("")}
                </tbody>
            </table>
        </div>

        <p class="monitoring-note">
            Administrative state indicates whether an interface is enabled.
            Operational state indicates its current working condition.
        </p>
    `;
}

/* =========================================================
   08. STATISTICS
========================================================= */

function updateStatistics(interfaces) {
    if (!Array.isArray(interfaces)) {
        document.getElementById("stat-up").textContent = "--";
        document.getElementById("stat-down").textContent = "--";
        return;
    }

    const up = interfaces.filter(
        item => String(item.operational_state).toUpperCase() === "UP"
    ).length;

    const down = interfaces.filter(
        item => String(item.operational_state).toUpperCase() === "DOWN"
    ).length;

    document.getElementById("stat-up").textContent = up;
    document.getElementById("stat-down").textContent = down;
}

/* =========================================================
   09. EXECUTION RESULTS
========================================================= */

function renderResults(data) {
    const output = document.getElementById("out");

    if (!Array.isArray(data)) {
        output.innerHTML = `
            <span class="err">
                ${escapeHTML(data?.message || "Unexpected server response.")}
            </span>
        `;
        return;
    }

    if (!data.length) {
        output.innerHTML = "<em>No results were returned.</em>";
        return;
    }

    output.innerHTML = data.map(result => {
        const success = Boolean(result.success);

        return `
            <div>
                <span class="${success ? "ok" : "err"}">
                    ${success ? "&#10003;" : "&#10007;"}
                    ${escapeHTML(result.device || "Unknown device")}
                </span>

                — ${escapeHTML(result.message || "No message returned.")}

                ${result.config_output
                    ? `<pre>${escapeHTML(result.config_output)}</pre>`
                    : ""}

                ${result.verification
                    ? `<pre>${escapeHTML(result.verification)}</pre>`
                    : ""}

                ${result.backup_file
                    ? `<pre>Backup saved: ${escapeHTML(result.backup_file)}</pre>`
                    : ""}
            </div>
        `;
    }).join("<hr>");
}

/* =========================================================
   INTERFACE MONITORING
   Prevent duplicate requests and queue pending refreshes
========================================================= */

let interfaceMonitoringPromise = null;
let interfaceMonitoringPending = null;

async function refreshInterfaceMonitoring(devices) {
    const container = document.getElementById("interface-results");

    if (!container || !Array.isArray(devices) || devices.length === 0) {
        return;
    }

    // If a refresh is already running, save the latest request.
    // It will execute after the current request finishes.
    if (interfaceMonitoringPromise) {
        interfaceMonitoringPending = [...devices];
        return interfaceMonitoringPromise;
    }

    interfaceMonitoringPromise = (async () => {
        let devicesToRefresh = [...devices];

        try {
            while (devicesToRefresh) {
                const response = await fetch("/run", {
                    method: "POST",
                    headers: {
                        "Content-Type": "application/json"
                    },
                    body: JSON.stringify({
                        op: "read_interfaces",
                        args: {},
                        devices: devicesToRefresh
                    })
                });

                const data = await response.json();

                if (!response.ok || data.success === false) {
                    throw new Error(
                        data.message || `Server error: ${response.status}`
                    );
                }

                renderInterfaces(data);

                // Check if another refresh was requested while waiting.
                // If so, run again using the latest requested devices.
                devicesToRefresh = interfaceMonitoringPending;
                interfaceMonitoringPending = null;
            }

        } catch (error) {
            container.innerHTML = `
                <div class="monitoring-empty" style="color:var(--red)">
                    Interface refresh failed:
                    ${escapeHTML(error.message)}
                </div>
            `;

            console.error("Interface monitoring error:", error);

        } finally {
            interfaceMonitoringPromise = null;
            interfaceMonitoringPending = null;
        }
    })();

    return interfaceMonitoringPromise;
}

/* =========================================================
   11. RUN NETWORK OPERATION
========================================================= */

async function run(op, args = {}) {
    const selected = selectedDevices();
    const output = document.getElementById("out");

    if (!selected.length) {
        output.innerHTML = `
            <span class="err">
                Please select at least one target device.
            </span>
        `;
        return;
    }

    output.innerHTML = "<em>Executing network operation...</em>";

    if (op === "read_interfaces") {
        document.getElementById("interface-results").innerHTML = `
            <div class="monitoring-empty">
                Retrieving interface information...
            </div>
        `;
    }

    try {
        const response = await fetch("/run", {
            method: "POST",
            headers: {
                "Content-Type": "application/json"
            },
            body: JSON.stringify({
                op,
                args,
                devices: selected
            })
        });

        const data = await response.json();

        if (!response.ok) {
            throw new Error(
                data.message || `Server error: ${response.status}`
            );
        }

        renderResults(data);

        if (op === "read_interfaces") {
            renderInterfaces(data);
        }

        const operationsThatRequireRefresh = [
            "update_state",
            "update_peer_link_state"
        ];

        if (operationsThatRequireRefresh.includes(op)) {
            const changedDevices = data
                .map(result => result.device)
                .filter(Boolean);

            if (changedDevices.length > 0) {
                await refreshInterfaceMonitoring(changedDevices);
            }
        }

    } catch (error) {
        output.innerHTML = `
            <span class="err">
                Request error:
                ${escapeHTML(error.message || error)}
            </span>
        `;

        if (op === "read_interfaces") {
            document.getElementById("interface-results").innerHTML = `
                <div class="monitoring-empty">
                    Unable to retrieve interface information.
                </div>
            `;
        }
    }
}

/* =========================================================
   12. BULK INTERFACE CONFIGURATION
========================================================= */

let bulkDeviceCounter = 0;

function getBulkDeviceNames() {
    return [
        ...document.querySelectorAll(".bulk-device-card")
    ].map(card => card.dataset.device);
}

function updateBulkSummary() {
    const cards = [
        ...document.querySelectorAll(".bulk-device-card")
    ];

    const totalInterfaces = cards.reduce((total, card) => {
        return total + card.querySelectorAll(
            ".bulk-interface-row"
        ).length;
    }, 0);

    document.getElementById("bulk-device-count").textContent =
        `${cards.length} devices`;

    document.getElementById("bulk-total-devices").textContent =
        `${cards.length} DEVICES`;

    document.getElementById("bulk-total-interfaces").textContent =
        `${totalInterfaces} INTERFACES`;

    const empty = document.getElementById("bulk-empty");

    if (empty) {
        empty.style.display = cards.length ? "none" : "block";
    }
}

function getAvailableBulkDevices() {
    const alreadyAdded = getBulkDeviceNames();

    return DEVICES.filter(device =>
        !alreadyAdded.includes(device)
    );
}

function addBulkDevice() {
    const available = getAvailableBulkDevices();

    if (!available.length) {
        alert("All available devices have already been added.");
        return;
    }

    const device = available[0];
    const cardId = `bulk-device-${bulkDeviceCounter++}`;

    const card = document.createElement("div");

    card.className = "bulk-device-card";
    card.dataset.device = device;
    card.id = cardId;

    card.innerHTML = `
        <div class="bulk-device-header">

            <div class="bulk-device-identity">
                <div class="bulk-device-icon">◈</div>

                <div>
                    <div class="bulk-device-name">
                        ${escapeHTML(device)}
                    </div>

                    <div class="bulk-device-subtitle">
                        DEVICE CONFIGURATION
                    </div>
                </div>
            </div>

            <button type="button"
                class="bulk-remove-device"
                onclick="removeBulkDevice('${cardId}')">
                Remove Device
            </button>
        </div>

        <div class="bulk-interface-list"
             id="${cardId}-interfaces">
        </div>

        <div class="bulk-device-actions">
            <small>
                Add one or more interfaces for this device.
            </small>

            <button type="button"
                class="btn btn-secondary"
                onclick="addBulkInterface('${cardId}')">
                + Add Interface
            </button>
        </div>
    `;

    document.getElementById("bulk-device-list").appendChild(card);

    addBulkInterface(cardId);
    updateBulkSummary();
}

function removeBulkDevice(cardId) {
    const card = document.getElementById(cardId);

    if (!card) return;

    card.remove();
    updateBulkSummary();
}

function addBulkInterface(cardId) {
    const container = document.getElementById(
        `${cardId}-interfaces`
    );

    if (!container) return;

    const row = document.createElement("div");

    row.className = "bulk-interface-row";

    row.innerHTML = `
        <div class="form-group">
            <label class="field-label">
                Interface Name
            </label>

            <input
                type="text"
                class="bulk-interface-name"
                placeholder="e.g. eth1"
                value="eth1"
            >
        </div>

        <div class="form-group">
            <label class="field-label">
                Control Type
            </label>

            <select class="bulk-interface-control">
                <option value="administrative">
                    Administrative State
                </option>

                <option value="peer">
                    Peer Link Control
                </option>
            </select>
        </div>

        <div class="form-group">
            <label class="field-label">
                Desired State
            </label>

            <select class="bulk-interface-state">
                <option value="up">UP</option>
                <option value="down">DOWN</option>
            </select>
        </div>

        <button type="button"
            class="bulk-remove-interface"
            title="Remove interface"
            onclick="this.closest('.bulk-interface-row').remove(); updateBulkSummary();">
            ×
        </button>
    `;

    container.appendChild(row);
    updateBulkSummary();
}

function collectBulkConfigurations() {
    const cards = [
        ...document.querySelectorAll(".bulk-device-card")
    ];

    const configurations = [];

    for (const card of cards) {
        const device = card.dataset.device;

        const rows = [
            ...card.querySelectorAll(".bulk-interface-row")
        ];

        if (!rows.length) {
            throw new Error(
                `${device} must have at least one interface.`
            );
        }

        const interfaces = [];

        for (const row of rows) {
            const iface = row.querySelector(
                ".bulk-interface-name"
            ).value.trim();

            const control = row.querySelector(
                ".bulk-interface-control"
            ).value;

            const state = row.querySelector(
                ".bulk-interface-state"
            ).value;

            if (!iface) {
                throw new Error(
                    `Please enter an interface name for ${device}.`
                );
            }

            interfaces.push({
                iface,
                control,
                state
            });
        }

        configurations.push({
            device,
            interfaces
        });
    }

    if (!configurations.length) {
        throw new Error(
            "Please add at least one device before executing."
        );
    }

    return configurations;
}

/* =========================================
   BULK RESULT RENDERING
========================================= */

function renderBulkResults(data) {
    const output = document.getElementById("out");

    let deviceResults = [];

    if (Array.isArray(data)) {
        deviceResults = data;
    } else if (Array.isArray(data?.devices)) {
        deviceResults = data.devices;
    } else if (Array.isArray(data?.results)) {
        deviceResults = data.results;
    } else if (Array.isArray(data?.device_results)) {
        deviceResults = data.device_results;
    }

    const overallSuccess = Boolean(
        data?.success ??
        (
            deviceResults.length > 0 &&
            deviceResults.every(device => device.success)
        )
    );

    let html = `
        <div class="bulk-overall-status ${overallSuccess ? "success" : "failure"}">
            ${overallSuccess
                ? "✓ Bulk configuration completed successfully."
                : "⚠ Bulk configuration completed with errors or failures."}
        </div>
    `;

    if (!deviceResults.length) {
        html += `
            <div class="err">
                ${escapeHTML(
                    data?.message ||
                    "The server did not return individual device results."
                )}
            </div>
        `;

        output.innerHTML = html;
        return;
    }

    html += deviceResults.map(device => {
        const deviceName =
            device.device ||
            device.name ||
            "Unknown Device";

        const deviceSuccess = Boolean(device.success);

        const interfaceResults =
            device.interfaces ||
            device.interface_results ||
            device.results ||
            [];

        let interfaceHTML = "";

        if (Array.isArray(interfaceResults)) {
            interfaceHTML = interfaceResults.map(item => {
                const success = Boolean(item.success);

                const interfaceName =
                    item.interface ||
                    item.iface ||
                    item.name ||
                    "Unknown Interface";

                const control = item.control
                    ? ` · ${escapeHTML(item.control)}`
                    : "";

                const message =
                    item.message ||
                    item.error ||
                    (success
                        ? "Configuration applied."
                        : "Configuration failed.");

                return `
                    <div class="bulk-result-interface">
                        <span>
                            ${escapeHTML(interfaceName)}
                            ${control}
                            <br>

                            <span style="color:var(--muted)">
                                ${escapeHTML(message)}
                            </span>
                        </span>

                        <span class="${success ? "bulk-result-success" : "bulk-result-error"}">
                            ${success ? "SUCCESS" : "FAILED"}
                        </span>
                    </div>
                `;
            }).join("");
        }

        return `
            <div class="bulk-result-device">
                <div class="bulk-result-heading ${deviceSuccess ? "ok" : "err"}">
                    ${deviceSuccess ? "✓" : "✕"}
                    ${escapeHTML(deviceName)}
                    — ${deviceSuccess ? "Completed" : "Failed"}
                </div>

                ${device.message ? `
                    <div style="color:var(--muted);font-size:9px;margin-bottom:8px">
                        ${escapeHTML(device.message)}
                    </div>
                ` : ""}

                ${interfaceHTML || `
                    <div style="color:var(--muted);font-size:9px">
                        ${deviceSuccess
                            ? "Device operation completed. No individual interface details were returned."
                            : "No individual interface results were returned."}
                    </div>
                `}
            </div>
        `;
    }).join("");

    output.innerHTML = html;
}

/* =========================================
   EXECUTE BULK CONFIGURATION
========================================= */

async function executeBulkConfiguration() {
    const output = document.getElementById("out");

    const executeButton = document.getElementById(
        "bulk-execute-button"
    );

    let configurations;

    try {
        configurations = collectBulkConfigurations();
    } catch (error) {
        alert(error.message);
        return;
    }

    const totalInterfaces = configurations.reduce(
        (total, item) => total + item.interfaces.length,
        0
    );

    // Use the custom confirmation modal from index.html.
    const confirmed = await showBulkConfirm(
        configurations.length,
        totalInterfaces
    );

    if (!confirmed) return;

    executeButton.disabled = true;
    executeButton.textContent = "Executing...";

    output.innerHTML = `
        <em>
            Executing bulk configuration across
            ${configurations.length} devices...
        </em>
    `;

    const affectedDevices = configurations.map(
        item => item.device
    );

    try {
        const response = await fetch("/run", {
            method: "POST",

            headers: {
                "Content-Type": "application/json"
            },

            body: JSON.stringify({
                op: "bulk_interface_config",
                configurations: configurations
            })
        });

        const data = await response.json();

        if (!response.ok) {
            throw new Error(
                data.message ||
                `Server error: ${response.status}`
            );
        }

        renderBulkResults(data);

        // Refresh interface monitoring after bulk execution.
        await refreshInterfaceMonitoring(affectedDevices);

    } catch (error) {
        console.error("Bulk configuration error:", error);

        output.innerHTML = `
            <div class="bulk-overall-status failure">
                ✕ Bulk configuration request failed.
            </div>

            <span class="err">
                ${escapeHTML(error.message)}
            </span>
        `;

    } finally {
        executeButton.disabled = false;

        executeButton.textContent =
            "⇧ Execute All Configurations";
    }
}

/* =========================================
   BULK CONFIRMATION MODAL LOGIC
========================================= */

let bulkConfirmResolver = null;

function showBulkConfirm(deviceCount, interfaceCount) {
    document.getElementById("confirm-device-count").textContent =
        deviceCount;

    document.getElementById("confirm-interface-count").textContent =
        interfaceCount;

    const modal = document.getElementById("bulk-confirm-modal");

    modal.classList.add("active");

    return new Promise(resolve => {
        bulkConfirmResolver = resolve;
    });
}

function closeBulkConfirm(confirmed) {
    const modal = document.getElementById("bulk-confirm-modal");

    modal.classList.remove("active");

    if (bulkConfirmResolver) {
        bulkConfirmResolver(confirmed);
        bulkConfirmResolver = null;
    }
}

// Close when clicking outside the modal.
const bulkConfirmModal = document.getElementById("bulk-confirm-modal");

if (bulkConfirmModal) {
    bulkConfirmModal.addEventListener("click", function(event) {
        if (event.target === this) {
            closeBulkConfirm(false);
        }
    });
}

// Close when pressing Escape.
document.addEventListener("keydown", function(event) {
    if (event.key === "Escape") {
        const modal = document.getElementById("bulk-confirm-modal");

        if (modal && modal.classList.contains("active")) {
            closeBulkConfirm(false);
        }
    }
});

/* =========================================================
   END BULK INTERFACE CONFIGURATION
========================================================= */
/* =========================================================
   13. MAIN TAB NAVIGATION
========================================================= */

function initializeTabs() {
    const tabs = document.querySelectorAll(".main-tab");
    const panels = document.querySelectorAll(".tab-panel");

    tabs.forEach(tab => {
        tab.addEventListener("click", () => {
            const target = tab.dataset.tab;

            // Update active navigation button.
            tabs.forEach(item => {
                item.classList.toggle("active", item === tab);
            });

            // Display the selected panel.
            panels.forEach(panel => {
                panel.classList.toggle(
                    "active",
                    panel.id === `${target}-panel`
                );
            });

            // Refresh interface information when opening its tab.
            if (target === "interfaces") {
                refreshInterfaceMonitoring(DEVICES);
            }
        });
    });
}
/* =========================================================
   13. DASHBOARD INITIALIZATION
========================================================= */

// Initialize navigation tabs.
initializeTabs();

// Load monitoring data as soon as the page is ready.
refreshRouterMonitoring();
refreshInterfaceMonitoring(DEVICES);

// Refresh router resource readings every 1 seconds so the
// CPU and memory history charts continue to collect samples.
setInterval(refreshRouterMonitoring, 1000);
