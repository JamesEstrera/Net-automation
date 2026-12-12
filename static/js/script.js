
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

    return DEVICES.map((name, index) => `
        <label class="device-option">
            <input type="checkbox" class="dev" value="${escapeHTML(name)}" ${index === 0 ? "checked" : ""}>
            <span class="device-option-name">${escapeHTML(name)}</span>
            <span class="device-option-mark">TARGET</span>
        </label>
    `).join("");
}

document.getElementById("devs").innerHTML = devHtml();

function selectedDevices() {
    const selected = [
        ...document.querySelectorAll(".dev:checked")
    ].map(input => input.value);

    const count = document.getElementById("device-count");
    if (count) count.textContent = `${selected.length} selected`;

    const statSelected = document.getElementById("stat-selected");
    if (statSelected) statSelected.textContent = selected.length;

    return selected;
}

document.getElementById("devs").addEventListener(
    "change",
    selectedDevices
);

const deviceStat = document.getElementById("stat-devices");
if (deviceStat) deviceStat.textContent = DEVICES.length;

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
    const upElement = document.getElementById("stat-up");
    const downElement = document.getElementById("stat-down");

    if (!Array.isArray(interfaces)) {
        if (upElement) upElement.textContent = "--";
        if (downElement) downElement.textContent = "--";
        return;
    }

    const up = interfaces.filter(
        item => String(item.operational_state).toUpperCase() === "UP"
    ).length;

    const down = interfaces.filter(
        item => String(item.operational_state).toUpperCase() === "DOWN"
    ).length;

    if (upElement) upElement.textContent = up;
    if (downElement) downElement.textContent = down;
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
   INPUT VALIDATION — FRONTEND GUARD
   Backend validation remains authoritative.
========================================================= */

function isIPv4(value) {
    const parts = String(value || "").trim().split(".");
    return parts.length === 4 && parts.every(part =>
        /^\d{1,3}$/.test(part) && Number(part) >= 0 && Number(part) <= 255
    );
}

function isIPv4Interface(value) {
    const parts = String(value || "").trim().split("/");
    if (parts.length > 2 || !isIPv4(parts[0])) return false;
    if (parts.length === 1) return true;
    return /^\d{1,2}$/.test(parts[1]) &&
        Number(parts[1]) >= 0 && Number(parts[1]) <= 32;
}

function isIPv4Network(value) {
    const parts = String(value || "").trim().split("/");
    return parts.length === 2 &&
        isIPv4(parts[0]) &&
        /^\d{1,2}$/.test(parts[1]) &&
        Number(parts[1]) >= 0 && Number(parts[1]) <= 32;
}

function isOspfArea(value) {
    const area = String(value || "").trim();
    if (/^\d+$/.test(area)) {
        return Number(area) >= 0 && Number(area) <= 4294967295;
    }
    return isIPv4(area);
}

function validateOperationInput(op, args) {
    const iface = args.iface;
    const loopbackId = args.id;
    const network = args.net;
    const area = args.area;
    const ip = args.ip;
    const hop = args.hop;

    if (["create_loopback", "delete_loopback"].includes(op)) {
        if (!/^\d{1,5}$/.test(String(loopbackId || "")) ||
            Number(loopbackId) > 99999) {
            return "Loopback ID must contain numbers only.";
        }
    }

    if (["create_loopback", "update_ip"].includes(op)) {
        if (!isIPv4Interface(ip)) {
            return "Enter a valid IPv4 address with an optional prefix (example: 10.10.88.2/32).";
        }
    }

    if (["create_route", "delete_route", "create_ospf_network", "delete_ospf_network"].includes(op)) {
        if (!isIPv4Network(network)) {
            return "Enter a valid IPv4 network in CIDR format (example: 10.0.0.0/24).";
        }
    }

    if (["create_ospf_network", "delete_ospf_network"].includes(op)) {
        if (!isOspfArea(area)) {
            return "Enter a valid OSPF area (numeric ID or IPv4 dotted format).";
        }
    }

    if (["create_route", "delete_route"].includes(op)) {
        if (String(hop || "").toLowerCase() !== "blackhole" && !isIPv4(hop)) {
            return "Next hop must be a valid IPv4 address or blackhole.";
        }
    }

    if (["update_desc", "update_state", "update_ip", "update_peer_link_state"].includes(op)) {
        if (!/^[A-Za-z0-9/_.:-]{1,64}$/.test(String(iface || ""))) {
            return "Enter a valid interface name.";
        }
    }

    if (["update_state", "update_peer_link_state"].includes(op)) {
        if (!["up", "down"].includes(String(args.state || "").toLowerCase())) {
            return "Interface state must be UP or DOWN.";
        }
    }

    if (op === "update_desc") {
        const description = String(args.desc || "").trim();
        if (!description || description.length > 80 || /[\r\n<>]/.test(description)) {
            return "Description is required, must be 1–80 characters, and cannot contain line breaks or angle brackets.";
        }
    }

    return null;
}

/* =========================================================
   11. RUN NETWORK OPERATION
========================================================= */

async function run(op, args = {}) {
    const selected = selectedDevices();
    const output = document.getElementById("out");

    const validationError = validateOperationInput(op, args);
    if (validationError) {
        output.innerHTML = `<div class="validation-message"><strong>Validation error</strong><span>${escapeHTML(validationError)}</span><small>No configuration was sent to the router.</small></div>`;
        return;
    }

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

        if (op === "read_ospf_status") {
          renderOspfMonitoring(data);
        }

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
   OSPF MONITORING RENDERING
========================================================= */

function renderOspfMonitoring(results) {

    const container = document.getElementById(
        "ospf-monitoring-results"
    );

    if (!container) return;

    if (!Array.isArray(results) || !results.length) {

        container.innerHTML = `
            <div class="monitoring-empty">
                No OSPF information was returned.
            </div>
        `;

        return;
    }

    container.innerHTML = results.map(result => {

        const networks = Array.isArray(result.ospf_networks)
            ? result.ospf_networks
            : [];

        const neighbors = Array.isArray(result.neighbors)
            ? result.neighbors
            : [];

        const routes = Array.isArray(result.learned_routes)
            ? result.learned_routes
            : [];

        const configured = Boolean(result.ospf_configured);

        const fullNeighbors = neighbors.filter(neighbor =>
            String(neighbor.state || "")
                .toLowerCase()
                .startsWith("full")
        );

        const statusClass = result.success
            ? configured ? "ospf-status-active" : "ospf-status-inactive"
            : "ospf-status-error";

        const statusText = !result.success
            ? "UNAVAILABLE"
            : configured
                ? "CONFIGURED"
                : "NOT CONFIGURED";

        return `

            <article class="ospf-device-card">

                <div class="ospf-device-header">

                    <div>
                        <h3>
                            ${escapeHTML(result.device || "Unknown Device")}
                        </h3>

                        <span class="ospf-status ${statusClass}">
                            ${statusText}
                        </span>
                    </div>

                    <div class="ospf-device-message">
                        ${escapeHTML(result.message || "")}
                    </div>

                </div>

                ${!result.success ? `
                    <div class="monitoring-empty">
                        ${escapeHTML(result.message || "Unable to retrieve OSPF information.")}
                    </div>
                ` : `

                    <!-- OSPF SUMMARY -->

                    <div class="ospf-summary-grid">

                        <div class="ospf-summary-item">

                            <span>NETWORK STATEMENTS</span>

                            <strong>${networks.length}</strong>

                        </div>

                        <div class="ospf-summary-item">

                            <span>OSPF NEIGHBORS</span>

                            <strong>${neighbors.length}</strong>

                        </div>

                        <div class="ospf-summary-item">

                            <span>FULL ADJACENCIES</span>

                            <strong>${fullNeighbors.length}</strong>

                        </div>

                        <div class="ospf-summary-item">

                            <span>LEARNED ROUTES</span>

                            <strong>${routes.length}</strong>

                        </div>

                    </div>

                    <!-- CONFIGURATION -->

                    <div class="ospf-section">

                        <h4>OSPF Configuration</h4>

                        ${networks.length ? `
                            <div class="ospf-network-list">

                                ${networks.map(network => `
                                    <div class="ospf-network-item">
                                        <code>${escapeHTML(network)}</code>
                                    </div>
                                `).join("")}

                            </div>
                        ` : `
                            <div class="monitoring-empty">
                                No OSPF network statements found.
                            </div>
                        `}

                    </div>

                    <!-- NEIGHBORS -->

                    <div class="ospf-section">

                        <h4>OSPF Neighbor Adjacency</h4>

                        ${neighbors.length ? `

                            <div class="table-wrap">

                                <table class="interface-table">

                                    <thead>
                                        <tr>
                                            <th>Neighbor ID</th>
                                            <th>State</th>
                                            <th>Address</th>
                                            <th>Interface</th>
                                            <th>Uptime</th>
                                        </tr>
                                    </thead>

                                    <tbody>

                                        ${neighbors.map(neighbor => {

                                            const full = String(
                                                neighbor.state || ""
                                            ).toLowerCase().startsWith("full");

                                            return `
                                                <tr>

                                                    <td class="interface-name">
                                                        ${escapeHTML(neighbor.neighbor_id)}
                                                    </td>

                                                    <td>
                                                        ${stateBadge(
                                                            full ? "UP" : "DOWN"
                                                        )}

                                                        <span class="ospf-neighbor-state">
                                                            ${escapeHTML(neighbor.state)}
                                                        </span>
                                                    </td>

                                                    <td>
                                                        ${escapeHTML(neighbor.address)}
                                                    </td>

                                                    <td>
                                                        ${escapeHTML(neighbor.interface)}
                                                    </td>

                                                    <td>
                                                        ${escapeHTML(neighbor.uptime)}
                                                    </td>

                                                </tr>
                                            `;

                                        }).join("")}

                                    </tbody>

                                </table>

                            </div>

                        ` : `

                            <div class="monitoring-empty">
                                No OSPF neighbors detected.
                            </div>

                        `}

                    </div>

                    <!-- LEARNED ROUTES -->

                    <div class="ospf-section">

                        <h4>Dynamically Learned OSPF Routes</h4>

                        ${routes.length ? `

                            <div class="ospf-route-list">

                                ${routes.map(route => `
                                    <pre>${escapeHTML(route)}</pre>
                                `).join("")}

                            </div>

                        ` : `

                            <div class="monitoring-empty">
                                No OSPF-learned routes currently present.
                            </div>

                        `}

                    </div>

                    <div class="ospf-explanation">

                        <strong>How to interpret this result:</strong>

                        <p>
                            A configured OSPF network means the router
                            has an OSPF network statement.
                        </p>

                        <p>
                            A FULL neighbor means the router has
                            established an OSPF adjacency.
                        </p>

                        <p>
                            An OSPF route means the routing table
                            contains a route learned through OSPF.
                        </p>

                    </div>

                `}

            </article>

        `;

    }).join("");
}

/* =========================================================
   12. BULK INTERFACE CONFIGURATION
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
            activeTab = target;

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
                const targets = selectedDevices();
                if (targets.length) refreshInterfaceMonitoring(targets);
                refreshRouterMonitoring();
            }
        });
    });
}
/* =========================================================
   13. DASHBOARD INITIALIZATION
========================================================= */

// Initialize navigation tabs.
initializeTabs();

let activeTab = "dashboard";
selectedDevices();
setInterval(() => {
    if (!document.hidden && activeTab === "interfaces") refreshRouterMonitoring();
}, 5000);
