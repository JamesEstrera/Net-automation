"""
CRUD operations for FRRouting (FRR) devices via Netmiko SSH directly into the FRR CLI.

CREATE - Loopback, Static Route, OSPF Network
READ   - Interfaces, Routes, OSPF status, Configuration Backup
UPDATE - Description, Administrative State, Peer Link State, Interface IP
DELETE - Loopback, Static Route, OSPF Network

Speed-ups compared with the previous version
--------------------------------------------
* One persistent SSH session per device (pooled, auto-reconnect) instead of a
  new login + logout for every button click.
* Configuration is sent with Netmiko send_config_set() (assignment requirement)
  and read operations use send_command(); no fixed 1-2 second idle waits.
* Loopback create / delete use ONE docker exec instead of five.
* Device monitoring asks Docker about all containers in one call, collects IP
  addresses in parallel and caches the answer for a few seconds.
* read_interfaces overlaps the Docker call with the SSH call and only downloads
  the running-config when it is really needed.
* devices.yaml is cached and only re-read when the file changes.

Everything that used to be hardcoded (lab name, peer links, SSH timeouts,
backup folder) is now read from devices.yaml.
"""

import atexit
import datetime
import ipaddress
import json
import logging
import os
import re
import subprocess
import threading
import time
from concurrent.futures import ThreadPoolExecutor

import paramiko
import yaml

from netmiko import ConnectHandler
from netmiko.exceptions import (
    NetmikoAuthenticationException,
    NetmikoTimeoutException
)


# =========================================================
# CONFIGURATION DEFAULTS (overridden by devices.yaml)
# =========================================================

INVENTORY_PATH = "devices.yaml"

DEFAULT_SETTINGS = {
    "containerlab_name": "netauto-lab",
    "backup_dir": "backups",
    "monitoring_cache_seconds": 3,
    "debug_timing": False,
    "ssh": {
        "conn_timeout": 20,
        "auth_timeout": 20,
        "banner_timeout": 30,
        "read_timeout": 60,
        "keepalive": 20,
        "use_send_config_set": True,
    },
}

# Keys in devices.yaml that describe a device but are NOT Netmiko parameters.
METADATA_KEYS = {
    "name", "description", "container_name",
    "role", "type", "device_kind"
}

REQUIRED_DEVICE_FIELDS = (
    "name", "host", "device_type", "username", "password"
)


# =========================================================
# INVENTORY (cached, re-read only when devices.yaml changes)
# =========================================================

_inventory_lock = threading.Lock()
_inventory = {
    "path": None,
    "mtime": None,
    "devices": [],
    "settings": {},
    "peer_links": {},
}


def _merge_settings(raw):
    settings = {
        key: (dict(value) if isinstance(value, dict) else value)
        for key, value in DEFAULT_SETTINGS.items()
    }

    if isinstance(raw, dict):
        for key, value in raw.items():
            if key == "ssh" and isinstance(value, dict):
                settings["ssh"].update(value)
            else:
                settings[key] = value

    return settings


def _parse_endpoint(text):
    device, separator, interface = str(text).partition(":")
    device = device.strip().upper()
    interface = interface.strip()

    if not separator or not device or not interface:
        raise ValueError(
            f"Invalid peer link endpoint {text!r}. Use DEVICE:interface."
        )

    return device, interface


def _parse_peer_links(raw):
    links = {}

    for entry in raw or []:
        if not isinstance(entry, (list, tuple)) or len(entry) != 2:
            raise ValueError(
                "Each peer link must be a list of two endpoints, "
                'for example ["R1:eth1", "SW1:eth1"].'
            )

        first = _parse_endpoint(entry[0])
        second = _parse_endpoint(entry[1])

        links[first] = second
        links[second] = first

    return links


def _load_inventory(path=INVENTORY_PATH):
    """Load devices.yaml (list format or {settings, peer_links, devices})."""

    if not os.path.isfile(path):
        raise FileNotFoundError(f"Device inventory not found: {path}")

    mtime = os.path.getmtime(path)

    with _inventory_lock:
        if _inventory["path"] == path and _inventory["mtime"] == mtime:
            return _inventory

        with open(path, "r", encoding="utf-8") as file:
            data = yaml.safe_load(file)

        raw_settings = None
        raw_links = None

        if isinstance(data, dict):
            devices = data.get("devices")
            raw_settings = data.get("settings")
            raw_links = data.get("peer_links")
        elif isinstance(data, list):
            devices = data
        else:
            devices = None

        if not isinstance(devices, list) or not devices:
            raise ValueError(
                "Invalid inventory. Expected a non-empty device list."
            )

        for device in devices:
            if not isinstance(device, dict):
                raise ValueError("Each device must be a YAML mapping.")

            missing = [
                field for field in REQUIRED_DEVICE_FIELDS
                if not device.get(field)
            ]

            if missing:
                raise ValueError(
                    "Device inventory entry is missing: "
                    f"{', '.join(missing)}"
                )

        _inventory.update({
            "path": path,
            "mtime": mtime,
            "devices": devices,
            "settings": _merge_settings(raw_settings),
            "peer_links": _parse_peer_links(raw_links),
        })

        return _inventory


def load_devices(path=INVENTORY_PATH):
    """Return the device list (copies, so callers cannot change the cache)."""

    return [dict(device) for device in _load_inventory(path)["devices"]]


def get_settings():
    return _load_inventory()["settings"]


def _peer_links():
    return _load_inventory()["peer_links"]


# =========================================================
# INPUT VALIDATION
# =========================================================

def _validate_loopback_id(loopback_id):
    value = str(loopback_id).strip()

    if not value.isdigit():
        raise ValueError("Loopback ID must be numeric.")

    return value


def _validate_interface(interface):
    value = str(interface).strip()

    if not value or not re.fullmatch(r"[A-Za-z0-9/_.:-]+", value):
        raise ValueError("Invalid interface name.")

    return value


def _validate_description(description):
    value = str(description).strip()

    if not value or "\n" in value or "\r" in value:
        raise ValueError(
            "Description cannot be empty or contain line breaks."
        )

    return value


def _validate_ipv4(value):
    value = str(value).strip()

    try:
        address = ipaddress.ip_interface(value)

        if address.version != 4:
            raise ValueError("IPv4 addresses only.")

        return str(address)

    except ValueError as error:
        raise ValueError(f"Invalid IPv4 address: {value}") from error


def _validate_network(value):
    value = str(value).strip()

    try:
        network = ipaddress.ip_network(value, strict=False)

        if network.version != 4:
            raise ValueError("IPv4 networks only.")

        return str(network)

    except ValueError as error:
        raise ValueError(f"Invalid IPv4 network: {value}") from error


def _validate_next_hop(value):
    value = str(value).strip()

    if value.lower() == "blackhole":
        return "blackhole"

    try:
        address = ipaddress.ip_address(value)

        if address.version != 4:
            raise ValueError("IPv4 next-hop only.")

        return str(address)

    except ValueError as error:
        raise ValueError(f"Invalid next-hop: {value}") from error


def _validate_area(area):
    value = str(area).strip()

    if not value:
        raise ValueError("OSPF area cannot be empty.")

    try:
        if "." in value:
            ipaddress.IPv4Address(value)
        elif not value.isdigit() or int(value) > 4294967295:
            raise ValueError()

    except ValueError as error:
        raise ValueError(f"Invalid OSPF area: {value}") from error

    return value


# =========================================================
# SSH SESSION POOL
# One long-lived Netmiko session per device. A per-device lock keeps
# two requests from typing into the same terminal at the same time.
# =========================================================

class FrrCommandError(RuntimeError):
    """FRR rejected a command. The SSH session itself is still healthy."""


_STALE_ERRORS = (OSError, EOFError, paramiko.SSHException)

_sessions = {}
_sessions_lock = threading.Lock()


def _session_entry(name):
    with _sessions_lock:
        return _sessions.setdefault(
            name, {"lock": threading.Lock(), "conn": None, "sig": None}
        )


def _connection_signature(device):
    return tuple(
        device.get(key)
        for key in ("host", "port", "username", "password", "device_type")
    )


def _connect(device):
    """Open a new SSH session straight into the FRR CLI."""

    ssh = get_settings()["ssh"]

    params = {
        key: value
        for key, value in device.items()
        if key not in METADATA_KEYS
    }

    params.setdefault("conn_timeout", ssh["conn_timeout"])
    params.setdefault("auth_timeout", ssh["auth_timeout"])
    params.setdefault("banner_timeout", ssh["banner_timeout"])
    params.setdefault("read_timeout_override", ssh["read_timeout"])
    params.setdefault("keepalive", ssh["keepalive"])

    return ConnectHandler(**params)


def _close_conn(conn):
    """Close a session without Netmiko's disconnect() (FRR never answers 'exit')."""

    if conn is None:
        return

    for attribute in ("remote_conn", "remote_conn_pre"):
        try:
            target = getattr(conn, attribute, None)
            if target is not None:
                target.close()
        except Exception:
            pass

    try:
        if getattr(conn, "session_log", None):
            conn.session_log.close()
    except Exception:
        pass

    try:
        logging.getLogger("netmiko").removeFilter(conn._secrets_filter)
    except Exception:
        pass


def _conn_alive(conn):
    try:
        return bool(conn.is_alive())
    except Exception:
        return False


def _with_session(device, work):
    """
    Run work(conn) on the pooled session of a device.

    - Reuses the open session when it is still alive.
    - Reconnects once if a reused session turns out to be stale.
    - Drops the session after unexpected errors so the next call starts clean.
    """

    entry = _session_entry(device["name"])

    with entry["lock"]:
        signature = _connection_signature(device)

        if entry["conn"] is not None and entry["sig"] != signature:
            _close_conn(entry["conn"])
            entry["conn"] = None

        for attempt in (1, 2):
            conn = entry["conn"]
            fresh = conn is None or not _conn_alive(conn)

            if fresh:
                _close_conn(conn)
                entry["conn"] = None
                conn = _connect(device)
                entry["conn"] = conn
                entry["sig"] = signature

            try:
                conn.read_channel()  # throw away any leftover output
                return work(conn)

            except (FrrCommandError, ValueError):
                raise

            except _STALE_ERRORS:
                _close_conn(conn)
                entry["conn"] = None

                if fresh or attempt == 2:
                    raise

            except Exception:
                _close_conn(conn)
                entry["conn"] = None
                raise


def close_all_sessions():
    with _sessions_lock:
        entries = list(_sessions.values())

    for entry in entries:
        _close_conn(entry["conn"])
        entry["conn"] = None


atexit.register(close_all_sessions)


# =========================================================
# FRR COMMAND HELPERS
# =========================================================

def _has_cli_error(output):
    """Detect common FRR command errors."""

    error_markers = (
        "% Unknown command",
        "% Invalid command",
        "% Command incomplete",
        "% Ambiguous command",
        "Only inactive interfaces can be deleted",
        "Cannot find",
        "Permission denied",
        "command not found"
    )

    # Harmless notes FRR prints: container "write memory" warnings and the
    # "nothing changed" note when a command re-applies existing config.
    benign = (
        "vtysh.conf",
        "never writes",
        "processing failure",
        "applied with notes",
        "No changes found",
    )

    output = "\n".join(
        line for line in output.splitlines()
        if not any(text in line for text in benign)
    )

    lowered = output.lower()

    if any(marker.lower() in lowered for marker in error_markers):
        return True

    # FRR prints every rejected command as a line starting with "% ".
    return bool(re.search(r"^\s*%\s*\S", output, re.MULTILINE))


def _show(conn, command, read_timeout=None):
    """Run one show command with send_command()."""

    command = str(command).strip()

    if not command:
        raise ValueError("FRR command cannot be empty.")

    if read_timeout is None:
        read_timeout = get_settings()["ssh"]["read_timeout"]

    return conn.send_command(
        command,
        read_timeout=read_timeout,
        strip_prompt=True,
        strip_command=True
    ).strip()


def _send_config(conn, commands):
    """
    Apply configuration with send_config_set().

    The FRR session already is in the vtysh CLI, so Netmiko must not try to
    enter/exit config mode itself (the Linux driver would run 'sudo -s').
    """

    commands = [str(c).strip() for c in commands if str(c).strip()]

    if not commands:
        raise ValueError("At least one FRR command is required.")

    ssh = get_settings()["ssh"]
    sequence = ["configure terminal", *commands, "end"]

    if ssh["use_send_config_set"]:
        output = conn.send_config_set(
            sequence,
            enter_config_mode=False,
            exit_config_mode=False,
            read_timeout=ssh["read_timeout"]
        )
    else:
        # Fallback: the previous behaviour, with a shorter idle wait.
        output = conn.send_command_timing(
            "\n".join(sequence),
            read_timeout=ssh["read_timeout"],
            last_read=0.5,
            strip_prompt=True,
            strip_command=True
        )

    return output.strip()


#SAVE


def _save_config(conn):
    """Persist the configuration (write memory)."""

    ssh = get_settings()["ssh"]

    if ssh["use_send_config_set"]:
        output = conn.send_command(
            "write memory",
            read_timeout=30,
            strip_prompt=True,
            strip_command=True
        )
    else:
        output = conn.send_command_timing(
            "write memory",
            read_timeout=30,
            last_read=1.0,
            strip_prompt=True,
            strip_command=True
        )

    output = output.strip()

    if "[OK]" in output:
        return output

    if _has_cli_error(output):
        raise FrrCommandError(f"FRR configuration save failed: {output}")

    return output


def _log_timings(device_name, timings, total):
    if not get_settings().get("debug_timing"):
        return

    print(f"--- {device_name} ---", flush=True)

    for stage, duration in timings.items():
        print(f"{stage.upper():<28}: {duration:.4f}s", flush=True)

    print(f"{'TOTAL':<28}: {total:.4f}s", flush=True)
    print("=" * 45, flush=True)


# =========================================================
# DOCKER HELPERS
# =========================================================

def _get_container_name(device):
    """Determine the Containerlab container name."""

    custom_name = device.get("container_name")

    if custom_name:
        return str(custom_name).strip()

    device_name = str(device.get("name", "")).strip().lower()

    if not device_name or not re.fullmatch(r"[a-z0-9_.-]+", device_name):
        raise ValueError("Invalid device name for Docker monitoring.")

    lab = get_settings()["containerlab_name"]

    return f"clab-{lab}-{device_name}"


def _run_host_command(command, timeout):
    """Run a command on the WSL host and return the finished process."""

    try:
        return subprocess.run(
            command,
            capture_output=True,
            text=True,
            timeout=timeout
        )

    except FileNotFoundError as error:
        raise RuntimeError(
            "Docker command was not found. Check Docker installation."
        ) from error

    except subprocess.TimeoutExpired as error:
        raise RuntimeError("Docker command timed out.") from error


def _docker_exec(device, command, timeout=10):
    """Execute a Linux command inside a Containerlab device."""

    container_name = _get_container_name(device)

    process = _run_host_command(
        ["docker", "exec", container_name, *command],
        timeout
    )

    if process.returncode != 0:
        raise RuntimeError(
            f"Docker command failed on {container_name}: "
            f"{process.stderr.strip()}"
        )

    return process.stdout.strip()


def _linux_state_from_entry(interface):
    flags = interface.get("flags", [])

    return {
        "administrative_state": "UP" if "UP" in flags else "DOWN",
        "operational_state": interface.get("operstate", "UNKNOWN").upper()
    }


def _get_linux_interface_states(device):
    """Administrative (UP flag) and operational (operstate) state of every Linux interface."""

    output = _docker_exec(device, ["ip", "-j", "link", "show"])

    try:
        interfaces = json.loads(output)
    except json.JSONDecodeError as error:
        raise RuntimeError(
            "Invalid JSON returned by Docker interface monitoring."
        ) from error

    return {
        interface["ifname"]: _linux_state_from_entry(interface)
        for interface in interfaces
        if interface.get("ifname")
    }


def _get_linux_interface_state(device, interface):
    """State of ONE Linux interface, or None when it does not exist."""

    try:
        output = _docker_exec(
            device, ["ip", "-j", "link", "show", "dev", interface]
        )
    except RuntimeError as error:
        message = str(error)

        if "does not exist" in message or "Cannot find device" in message:
            return None

        raise

    try:
        entries = json.loads(output)
    except json.JSONDecodeError as error:
        raise RuntimeError(
            "Invalid JSON returned by Docker interface monitoring."
        ) from error

    return _linux_state_from_entry(entries[0]) if entries else None


# =========================================================
# RUNNING-CONFIG PARSING
# =========================================================

def _has_line(output, expected):
    expected = expected.strip()

    return any(line.strip() == expected for line in output.splitlines())


def _interface_config_command(interface):
    return "show running-config"


def _extract_interface_config(output, interface):
    """Extract the configuration belonging to one interface."""

    interface = _validate_interface(interface)

    expected_header = f"interface {interface}"
    interface_lines = []
    found_interface = False

    for line in output.splitlines():
        stripped = line.strip()

        if not found_interface:
            if stripped == expected_header:
                found_interface = True
                interface_lines.append(line)
        else:
            if stripped in ("!", "end"):
                break

            interface_lines.append(line)

            if stripped == "exit":
                break

    return "\n".join(interface_lines)


def _parse_interface_blocks(config):
    """Split a running-config into {interface name: block} in one pass."""

    blocks = {}
    current = None

    for line in config.splitlines():
        stripped = line.strip()

        if stripped.startswith("interface "):
            name = stripped.split(None, 1)[1].strip()
            current = [line]
            blocks[name] = current
            continue

        if current is not None:
            if stripped in ("!", "end"):
                current = None
                continue

            current.append(line)

            if stripped == "exit":
                current = None

    return {name: "\n".join(lines) for name, lines in blocks.items()}


def _verify_interface_config(output, interface, expected_lines):
    interface_config = _extract_interface_config(output, interface)

    if not interface_config:
        return False

    return all(_has_line(interface_config, line) for line in expected_lines)


def _verify_absent(output, expected):
    return not _has_line(output, expected)


def _verify_interface_state(output, interface, expected_state):
    interface_config = _extract_interface_config(output, interface)

    if not interface_config:
        return False

    is_shutdown = _has_line(interface_config, "shutdown")

    if expected_state == "down":
        return is_shutdown

    if expected_state == "up":
        return not is_shutdown

    return False


def _parse_interface_brief(output):
    """Parse interface names and operational states from FRR."""

    interfaces = []

    for line in output.splitlines():
        parts = line.split()

        if len(parts) < 2:
            continue

        name = parts[0]
        status = parts[1].lower()

        if name.lower() == "interface":
            continue

        if status not in ("up", "down", "unknown"):
            continue

        interfaces.append({
            "name": name,
            "operational_state": status.upper()
        })

    return interfaces


def _format_interface_status(interfaces):
    lines = [
        f"{'INTERFACE':<18}"
        f"{'ADMINISTRATIVE':<20}"
        f"{'OPERATIONAL':<15}",
        "-" * 53
    ]

    for interface in interfaces:
        lines.append(
            f"{interface['name']:<18}"
            f"{interface['administrative_state']:<20}"
            f"{interface['operational_state']:<15}"
        )

    return "\n".join(lines)


# =========================================================
# SHARED OPERATION EXECUTOR
# =========================================================

def _error_message(error):
    if isinstance(error, NetmikoAuthenticationException):
        return "Authentication failed. Check device credentials."

    if isinstance(error, NetmikoTimeoutException):
        return "Connection timed out. Check device IP and SSH connectivity."

    return f"{type(error).__name__}: {error}"


def _run(device, config_cmds=None, verify_cmd=None, verifier=None):
    """
    Configure -> save -> verify on the pooled SSH session of a device.

    config_cmds : list of FRR config lines (sent with send_config_set)
    verify_cmd  : show command used to confirm the change (send_command)
    verifier    : function(show_output) -> bool
    """

    device_name = device.get("name", "Unknown")

    result = {
        "success": False,
        "device": device_name,
        "message": "",
        "config_output": "",
        "verification": ""
    }

    timings = {}
    total_start = time.perf_counter()

    def work(conn):
        if config_cmds:
            start = time.perf_counter()
            result["config_output"] = _send_config(conn, config_cmds)
            timings["configuration"] = time.perf_counter() - start

            if _has_cli_error(result["config_output"]):
                raise FrrCommandError(
                    f"FRR rejected configuration: {result['config_output']}"
                )

            start = time.perf_counter()
            save_output = _save_config(conn)
            timings["save"] = time.perf_counter() - start

            if save_output:
                result["config_output"] += (
                    "\n\n--- SAVE CONFIGURATION ---\n" + save_output
                )

        if verify_cmd:
            start = time.perf_counter()
            result["verification"] = _show(conn, verify_cmd)
            timings["verification"] = time.perf_counter() - start

            if _has_cli_error(result["verification"]):
                raise FrrCommandError(
                    "FRR verification command failed: "
                    f"{result['verification']}"
                )

        if verifier is not None:
            return bool(verifier(result["verification"]))

        return True

    try:
        verified = _with_session(device, work)

        if verified:
            result["success"] = True
            result["message"] = "Operation completed successfully."
        else:
            result["message"] = (
                "Command executed, but verification did not "
                "confirm the expected state."
            )

    except (ValueError, FileNotFoundError):
        raise

    except Exception as error:
        result["message"] = _error_message(error)

    finally:
        _log_timings(device_name, timings, time.perf_counter() - total_start)

    return result


# =========================================================
# CREATE OPERATIONS
# =========================================================

# One shell script = one docker exec. Arguments are passed as $1/$2, never
# pasted into the script text, so they cannot inject commands.
_LOOPBACK_CREATE_SCRIPT = (
    'ip link show dev "$1" >/dev/null 2>&1 || ip link add "$1" type dummy; '
    'ip address replace "$2" dev "$1" && '
    'ip link set dev "$1" up && '
    'ip -br addr show dev "$1"'
)


def create_loopback(device, loopback_id, ip_address):
    """Create a Loopback interface in FRR and Linux, and bring it UP."""

    loopback_id = _validate_loopback_id(loopback_id)
    ip_address = _validate_ipv4(ip_address)

    interface = f"Loopback{loopback_id}"

    config = [
        f"interface {interface}",
        f"ip address {ip_address}",
        "no shutdown",
        "exit"
    ]

    result = _run(
        device,
        config,
        _interface_config_command(interface),
        lambda output: _verify_interface_config(
            output, interface, [f"ip address {ip_address}"]
        )
    )

    if not result.get("success"):
        return result

    try:
        result["linux_interface"] = _docker_exec(
            device,
            ["sh", "-c", _LOOPBACK_CREATE_SCRIPT, "sh", interface, ip_address]
        )
        result["message"] = f"{interface} created successfully and brought UP."
        result["operational_state"] = "UP"

    except Exception as error:
        result["success"] = False
        result["message"] = (
            "FRR configuration was applied, but Linux "
            f"interface activation failed: {error}"
        )

    return result


def create_static_route(device, network, next_hop="blackhole"):
    """Create a static route."""

    network = _validate_network(network)
    next_hop = _validate_next_hop(next_hop)

    route = f"ip route {network} {next_hop}"

    return _run(
        device,
        [route],
        "show running-config",
        lambda output: _has_line(output, route)
    )


def create_ospf_network(device, network, area="0"):
    """Create an OSPF network statement."""

    network = _validate_network(network)
    area = _validate_area(area)

    statement = f"network {network} area {area}"

    return _run(
        device,
        ["router ospf", statement, "exit"],
        "show running-config",
        lambda output: _has_line(output, statement)
    )


# =========================================================
# READ OPERATIONS
# =========================================================

def read_routes(device):
    """Retrieve the routing table from an FRR device."""

    return _run(device, verify_cmd="show ip route")


def backup_config(device):
    """Retrieve the running configuration and save it to a timestamped .txt file."""

    result = {
        "success": False,
        "device": device.get("name", "Unknown"),
        "message": "",
        "config_output": "",
        "verification": ""
    }

    try:
        config_output = _with_session(
            device, lambda conn: _show(conn, "show running-config")
        )

        if _has_cli_error(config_output):
            raise RuntimeError(
                f"Unable to retrieve running configuration: {config_output}"
            )

        result["config_output"] = config_output

        backup_dir = get_settings()["backup_dir"]
        os.makedirs(backup_dir, exist_ok=True)

        timestamp = time.strftime("%Y%m%d-%H%M%S")
        filename = f"{result['device']}_{timestamp}.txt"
        filepath = os.path.join(backup_dir, filename)

        with open(filepath, "w", encoding="utf-8") as backup_file:
            backup_file.write(config_output + "\n")

        result["success"] = True
        result["message"] = (
            f"Configuration backup created successfully: {filepath}"
        )
        result["verification"] = filepath

    except Exception as error:
        result["message"] = _error_message(error)

    return result


def read_interfaces(device):
    """
    Retrieve interface states.

    The Docker call (Linux state) runs at the same time as the SSH call
    (FRR state). The running-config is only downloaded when an FRR-only
    (virtual) interface needs it.
    """

    result = {
        "success": False,
        "device": device.get("name", "Unknown"),
        "message": "",
        "config_output": "",
        "verification": "",
        "interfaces": []
    }

    try:
        with ThreadPoolExecutor(max_workers=1) as pool:
            linux_future = pool.submit(_get_linux_interface_states, device)

            def work(conn):
                brief_output = _show(conn, "show interface brief")

                if _has_cli_error(brief_output):
                    raise FrrCommandError(
                        "Unable to retrieve interface status: "
                        f"{brief_output}"
                    )

                frr_interfaces = _parse_interface_brief(brief_output)
                linux_states = linux_future.result()

                config_output = ""

                if any(i["name"] not in linux_states for i in frr_interfaces):
                    config_output = _show(conn, "show running-config")

                    if _has_cli_error(config_output):
                        raise FrrCommandError(
                            "Unable to retrieve running configuration: "
                            f"{config_output}"
                        )

                return brief_output, frr_interfaces, linux_states, config_output

            brief_output, frr_interfaces, linux_states, config_output = (
                _with_session(device, work)
            )

        if not frr_interfaces:
            result["verification"] = brief_output
            result["message"] = (
                "Could not parse interface brief output. "
                "Check the FRR command output format."
            )
            return result

        blocks = _parse_interface_blocks(config_output) if config_output else {}
        interfaces = []

        for interface in frr_interfaces:
            name = interface["name"]

            if name in linux_states:
                interface.update(linux_states[name])
                interface["monitoring_source"] = "Docker/Linux"
                interfaces.append(interface)

            elif name in blocks:
                shutdown = _has_line(blocks[name], "shutdown")
                interface["administrative_state"] = "DOWN" if shutdown else "UP"
                interface["monitoring_source"] = "FRR"
                interfaces.append(interface)

        result["interfaces"] = interfaces
        result["verification"] = _format_interface_status(interfaces)
        result["success"] = True
        result["message"] = "Interface states retrieved successfully."

    except Exception as error:
        result["message"] = _error_message(error)

    return result


def read_ospf_status(device):
    """
    Retrieve OSPF information from an FRR device:
    network statements, neighbor adjacencies and OSPF-learned routes.
    """

    result = {
        "success": False,
        "device": device.get("name", "Unknown"),
        "message": "",
        "ospf_configured": False,
        "ospf_networks": [],
        "neighbors": [],
        "learned_routes": [],
        "config_output": "",
        "verification": ""
    }

    def work(conn):
        outputs = {}

        for key, command in (
            ("config", "show running-config"),
            ("neighbors", "show ip ospf neighbor"),
            ("routes", "show ip route"),
        ):
            outputs[key] = _show(conn, command)

            if _has_cli_error(outputs[key]):
                raise FrrCommandError(
                    f"Unable to run '{command}': {outputs[key]}"
                )

        return outputs

    try:
        outputs = _with_session(device, work)

        # --- OSPF section of the running configuration ---
        ospf_lines = []
        inside_ospf = False

        for line in outputs["config"].splitlines():
            stripped = line.strip()

            if stripped.startswith("router ospf"):
                inside_ospf = True
                ospf_lines.append(line)
                continue

            if inside_ospf:
                if stripped in ("!", "end") or stripped.startswith("router "):
                    break

                ospf_lines.append(line)

        ospf_section = "\n".join(ospf_lines).strip()

        result["ospf_configured"] = bool(ospf_section)
        result["ospf_networks"] = [
            line.strip() for line in ospf_lines
            if line.strip().startswith("network ")
        ]
        result["config_output"] = (
            ospf_section or "OSPF is not configured on this device."
        )

        # --- Neighbors ---
        neighbors = []

        for line in outputs["neighbors"].splitlines():
            parts = line.split()

            if len(parts) < 7:
                continue

            try:
                ipaddress.IPv4Address(parts[0])
            except ValueError:
                continue

            neighbors.append({
                "neighbor_id": parts[0],
                "priority": parts[1],
                "state": parts[2],
                "uptime": parts[3],
                "dead_time": parts[4],
                "address": parts[5],
                "interface": parts[6]
            })

        result["neighbors"] = neighbors

        # --- OSPF-learned routes ---
        result["learned_routes"] = [
            line.strip()
            for line in outputs["routes"].splitlines()
            if re.match(r"^\s*O(?:[>* ]|$)", line)
            and "directly connected" not in line
        ]

        full_neighbors = [
            n for n in neighbors if n["state"].lower().startswith("full")
        ]

        result["verification"] = (
            f"OSPF CONFIGURATION\n"
            f"Configured: {result['ospf_configured']}\n"
            f"Network Statements: {len(result['ospf_networks'])}\n\n"
            f"OSPF NEIGHBORS\n"
            f"Total Neighbors: {len(neighbors)}\n"
            f"FULL Neighbors: {len(full_neighbors)}\n\n"
            f"LEARNED OSPF ROUTES\n"
            f"Total Learned Routes: {len(result['learned_routes'])}"
        )

        result["success"] = True
        result["message"] = "OSPF status retrieved successfully."

    except Exception as error:
        result["message"] = _error_message(error)

    return result


# =========================================================
# UPDATE: ADMINISTRATIVE STATE
# =========================================================

def update_interface_state(device, interface, state):
    """
    Update and verify interface administrative state.

    Linux interfaces  : docker exec 'ip link set' + verify Linux flags.
    FRR-only interface: shutdown / no shutdown + verify running-config.
    """

    interface = _validate_interface(interface)
    state = str(state).strip().lower()

    if state not in ("up", "down"):
        raise ValueError("Interface state must be 'up' or 'down'.")

    expected_state = state.upper()
    device_name = device.get("name", "Unknown")

    result = {
        "success": False,
        "device": device_name,
        "message": "",
        "config_output": "",
        "verification": "",
        "interface": interface,
        "requested_state": expected_state,
        "administrative_state": "UNKNOWN",
        "operational_state": "UNKNOWN"
    }

    # One cheap call tells us whether this is a Linux interface.
    try:
        current = _get_linux_interface_state(device, interface)
    except Exception as error:
        result["message"] = (
            f"Unable to check Linux interface state: "
            f"{type(error).__name__}: {error}"
        )
        return result

    # ---------------- Linux / physical interface ----------------
    if current is not None:
        try:
            command = ["ip", "link", "set", "dev", interface, state]
            output = _docker_exec(device, command)

            result["config_output"] = (
                f"Device: {device_name}\n"
                f"Interface: {interface}\n"
                f"Command: {' '.join(command)}\n"
                f"Output: {output or 'Command completed.'}"
            )

            actual = current

            for _ in range(10):
                actual = _get_linux_interface_state(device, interface)

                if actual is None:
                    raise RuntimeError(
                        f"Interface {interface} disappeared during verification."
                    )

                if actual["administrative_state"] == expected_state:
                    break

                time.sleep(0.2)

            result["administrative_state"] = actual["administrative_state"]
            result["operational_state"] = actual["operational_state"]

            result["verification"] = (
                f"Device: {device_name}\n"
                f"Interface: {interface}\n"
                f"Expected Administrative State: {expected_state}\n"
                f"Administrative State: {result['administrative_state']}\n"
                f"Operational State: {result['operational_state']}\n"
                f"Monitoring Source: Docker/Linux"
            )

            if result["administrative_state"] != expected_state:
                result["message"] = (
                    "Command executed, but Linux interface verification "
                    "did not confirm the expected administrative state."
                )
                return result

            result["success"] = True
            result["message"] = (
                f"{device_name} {interface} administrative state "
                f"successfully changed to {result['administrative_state']}. "
                f"Operational state: {result['operational_state']}."
            )

        except Exception as error:
            result["message"] = f"{type(error).__name__}: {error}"

        return result

    # ---------------- FRR-only interface ----------------
    config = [
        f"interface {interface}",
        "no shutdown" if state == "up" else "shutdown",
        "exit"
    ]

    return _run(
        device,
        config,
        "show running-config",
        lambda output: _verify_interface_state(output, interface, state)
    )


# =========================================================
# UPDATE: PEER LINK CONTROL
# =========================================================

def update_peer_link_state(device, interface, state, devices_path=INVENTORY_PATH):
    """
    Change the state of the connected peer's Linux interface.

    Example: R1 eth1 DOWN -> disables SW1 eth1, so R1 eth1 loses carrier.
    The links come from 'peer_links' in devices.yaml.
    """

    interface = _validate_interface(interface)
    state = str(state).strip().lower()

    if state not in ("up", "down"):
        raise ValueError("Peer link state must be 'up' or 'down'.")

    local_name = str(device.get("name", "")).strip().upper()
    link_key = (local_name, interface)
    links = _peer_links()

    if link_key not in links:
        raise ValueError(
            f"No peer connection is configured for {local_name} {interface}. "
            "Add it under 'peer_links' in devices.yaml. Loopback interfaces "
            "cannot be used."
        )

    peer_name, peer_interface = links[link_key]

    peer_device = next(
        (
            item for item in load_devices(devices_path)
            if str(item.get("name", "")).strip().upper() == peer_name
        ),
        None
    )

    if peer_device is None:
        raise ValueError(
            f"Peer device {peer_name} was not found in devices.yaml."
        )

    result = {
        "success": False,
        "device": local_name,
        "message": "",
        "config_output": "",
        "verification": "",
        "interface": interface,
        "peer_device": peer_name,
        "peer_interface": peer_interface,
        "requested_peer_state": state.upper(),
        "peer_administrative_state": "UNKNOWN",
        "local_operational_state": "UNKNOWN"
    }

    try:
        command = ["ip", "link", "set", "dev", peer_interface, state]
        output = _docker_exec(peer_device, command)

        result["config_output"] = (
            f"Peer device: {peer_name}\n"
            f"Peer interface: {peer_interface}\n"
            f"Command: {' '.join(command)}\n"
            f"Output: {output or 'Command completed.'}"
        )

        peer_state = _get_linux_interface_state(peer_device, peer_interface)

        if peer_state is None:
            raise RuntimeError(
                f"Peer interface {peer_interface} was not found on {peer_name}."
            )

        actual_peer_state = peer_state["administrative_state"]
        result["peer_administrative_state"] = actual_peer_state

        if actual_peer_state != state.upper():
            raise RuntimeError(
                "Peer interface verification failed. "
                f"Expected {state.upper()}, got {actual_peer_state}."
            )

        local_state = _get_linux_interface_state(device, interface)

        if local_state is not None:
            result["local_operational_state"] = local_state["operational_state"]

        result["success"] = True
        result["message"] = (
            f"Peer link operation completed successfully. "
            f"{peer_name} {peer_interface} is administratively "
            f"{actual_peer_state}. {local_name} {interface} operational "
            f"state: {result['local_operational_state']}."
        )
        result["verification"] = (
            f"LOCAL ENDPOINT\n"
            f"{local_name} {interface}\n"
            f"Operational State: {result['local_operational_state']}\n\n"
            f"PEER ENDPOINT\n"
            f"{peer_name} {peer_interface}\n"
            f"Administrative State: {actual_peer_state}"
        )

    except Exception as error:
        result["message"] = f"{type(error).__name__}: {error}"

    return result


# =========================================================
# UPDATE: DESCRIPTION
# =========================================================

def update_description(device, interface, description):
    """Update an interface description."""

    interface = _validate_interface(interface)
    description = _validate_description(description)

    return _run(
        device,
        [f"interface {interface}", f"description {description}", "exit"],
        _interface_config_command(interface),
        lambda output: _verify_interface_config(
            output, interface, [f"description {description}"]
        )
    )


# =========================================================
# UPDATE: INTERFACE IP
# =========================================================

def update_interface_ip(device, interface, ip_address):
    """Replace the IPv4 address(es) of an interface."""

    interface = _validate_interface(interface)
    ip_address = _validate_ipv4(ip_address)

    result = {
        "success": False,
        "device": device.get("name", "Unknown"),
        "message": "",
        "config_output": "",
        "verification": ""
    }

    def work(conn):
        existing = _show(conn, _interface_config_command(interface))
        interface_config = _extract_interface_config(existing, interface)

        if not interface_config:
            # Link interfaces such as eth1 have no config block until the
            # first change. Accept them if the device really has them.
            brief = _show(conn, "show interface brief")
            known = {i["name"] for i in _parse_interface_brief(brief)}

            if interface not in known:
                raise ValueError(
                    f"Interface {interface} does not exist on this device."
                )

        old_addresses = [
            match.group(1)
            for match in (
                re.fullmatch(r"\s*ip address\s+(\S+)\s*", line)
                for line in interface_config.splitlines()
            )
            if match
        ]

        config = [f"interface {interface}"]
        config += [f"no ip address {old}" for old in old_addresses]
        config += [f"ip address {ip_address}", "exit"]

        result["config_output"] = _send_config(conn, config)

        if _has_cli_error(result["config_output"]):
            raise FrrCommandError(
                f"FRR rejected configuration: {result['config_output']}"
            )

        save_output = _save_config(conn)

        if save_output:
            result["config_output"] += (
                "\n\n--- SAVE CONFIGURATION ---\n" + save_output
            )

        result["verification"] = _show(
            conn, _interface_config_command(interface)
        )

        return _verify_interface_config(
            result["verification"], interface, [f"ip address {ip_address}"]
        )

    try:
        if _with_session(device, work):
            result["success"] = True
            result["message"] = "Interface IP updated and verified successfully."
        else:
            result["message"] = "IP update executed, but verification failed."

    except Exception as error:
        result["message"] = _error_message(error)

    return result


# =========================================================
# DELETE OPERATIONS
# =========================================================

_LOOPBACK_DELETE_SCRIPT = (
    'if ip link show dev "$1" >/dev/null 2>&1; then '
    'ip link del dev "$1"; fi'
)


def delete_loopback(device, loopback_id):
    """
    Delete a Loopback interface.

    The Linux dummy interface is removed first. FRR refuses to delete an
    interface that is still active in the kernel, and a leftover Linux
    interface would keep showing up in interface monitoring.
    """

    loopback_id = _validate_loopback_id(loopback_id)
    interface = f"Loopback{loopback_id}"

    try:
        _docker_exec(
            device,
            ["sh", "-c", _LOOPBACK_DELETE_SCRIPT, "sh", interface]
        )
    except Exception as error:
        return {
            "success": False,
            "device": device.get("name", "Unknown"),
            "message": f"Unable to remove the Linux interface {interface}: {error}",
            "config_output": "",
            "verification": ""
        }

    return _run(
        device,
        [f"no interface {interface}"],
        "show running-config",
        lambda output: not _has_line(output, f"interface {interface}")
    )


def delete_static_route(device, network, next_hop="blackhole"):
    """Delete a static route."""

    network = _validate_network(network)
    next_hop = _validate_next_hop(next_hop)

    route = f"ip route {network} {next_hop}"

    return _run(
        device,
        [f"no {route}"],
        "show running-config",
        lambda output: _verify_absent(output, route)
    )


def delete_ospf_network(device, network, area="0"):
    """Delete an OSPF network statement."""

    network = _validate_network(network)
    area = _validate_area(area)

    statement = f"network {network} area {area}"

    return _run(
        device,
        ["router ospf", f"no {statement}", "exit"],
        "show running-config",
        lambda output: _verify_absent(output, statement)
    )


# =========================================================
# DEVICE MONITORING (batched + cached)
# =========================================================

def _calculate_uptime(started_at):
    """Calculate container uptime from Docker start time."""

    if not started_at:
        return "Unknown"

    try:
        start_time = datetime.datetime.fromisoformat(
            started_at.replace("Z", "+00:00")
        )
        now = datetime.datetime.now(datetime.timezone.utc)
        seconds = max(0, int((now - start_time).total_seconds()))

        days, remainder = divmod(seconds, 86400)
        hours, remainder = divmod(remainder, 3600)
        minutes, seconds = divmod(remainder, 60)

        if days:
            return f"{days}d {hours}h {minutes}m"
        if hours:
            return f"{hours}h {minutes}m"
        if minutes:
            return f"{minutes}m {seconds}s"

        return f"{seconds}s"

    except (ValueError, TypeError):
        return "Unknown"


def _batch_container_status(containers):
    """ONE docker inspect for all containers."""

    process = _run_host_command(
        [
            "docker", "inspect", "--format",
            "{{.Name}}|{{json .State}}", *containers
        ],
        15
    )

    states = {}

    for line in process.stdout.splitlines():
        name, separator, payload = line.partition("|")

        if not separator:
            continue

        try:
            state = json.loads(payload)
        except json.JSONDecodeError:
            continue

        states[name.lstrip("/")] = {
            "status": str(state.get("Status", "unknown")).upper(),
            "running": bool(state.get("Running", False)),
            "started_at": state.get("StartedAt")
        }

    if not states and process.returncode != 0:
        error_text = process.stderr.strip()

        if "No such object" not in error_text:
            raise RuntimeError(error_text or "Docker inspect failed.")

    return states


def _batch_container_stats(containers):
    """ONE docker stats call for all running containers."""

    process = _run_host_command(
        [
            "docker", "stats", "--no-stream",
            "--format", "{{json .}}", *containers
        ],
        25
    )

    if process.returncode != 0 and not process.stdout.strip():
        raise RuntimeError(process.stderr.strip() or "Docker stats failed.")

    stats = {}

    for line in process.stdout.splitlines():
        try:
            entry = json.loads(line)
        except json.JSONDecodeError:
            continue

        stats[str(entry.get("Name", "")).lstrip("/")] = entry

    return stats


def _percent(text):
    try:
        return float(str(text).replace("%", "").strip())
    except (ValueError, TypeError):
        return None


def _get_container_ip_addresses(device):
    """IPv4 and IPv6 addresses of the Linux interfaces (loopback excluded)."""

    output = _docker_exec(device, ["ip", "-j", "addr", "show"])

    try:
        interfaces = json.loads(output)
    except json.JSONDecodeError as error:
        raise RuntimeError("Unable to parse container IP addresses.") from error

    ipv4_addresses = []
    ipv6_addresses = []

    for interface in interfaces:
        name = interface.get("ifname", "Unknown")

        for address in interface.get("addr_info", []):
            local = address.get("local")

            if not local or local in ("127.0.0.1", "::1"):
                continue

            entry = {
                "interface": name,
                "address": f"{local}/{address.get('prefixlen')}"
            }

            if address.get("family") == "inet":
                ipv4_addresses.append(entry)
            elif address.get("family") == "inet6":
                ipv6_addresses.append(entry)

    return {"ipv4": ipv4_addresses, "ipv6": ipv6_addresses}


def _empty_monitoring_result(device):
    return {
        "success": False,
        "device": device.get("name", "Unknown"),
        "container": _get_container_name(device),
        "status": "UNKNOWN",
        "cpu_percent": None,
        "memory_percent": None,
        "memory_usage": "Unavailable",
        "memory_limit": "Unavailable",
        "ipv4": [],
        "ipv6": [],
        "device_type": (
            device.get("role")
            or device.get("type")
            or device.get("device_kind")
            or "FRR Network Device"
        ),
        "uptime": "Unknown",
        "message": ""
    }


def _collect_monitoring(devices):
    results = [_empty_monitoring_result(device) for device in devices]
    containers = [result["container"] for result in results]

    try:
        states = _batch_container_status(containers)
    except Exception as error:
        for result in results:
            result["message"] = f"{type(error).__name__}: {error}"
        return results

    running = []

    for device, result in zip(devices, results):
        state = states.get(result["container"])

        if state is None:
            result["message"] = f"Container {result['container']} was not found."
            continue

        result["status"] = state["status"]
        result["uptime"] = _calculate_uptime(state["started_at"])

        if state["running"]:
            running.append((device, result))
        else:
            result["uptime"] = "Unknown"
            result["message"] = f"Device container is {result['status']}."

    if not running:
        return results

    try:
        stats = _batch_container_stats([r["container"] for _, r in running])
    except Exception as error:
        stats = {}

        for _, result in running:
            result["message"] = f"{type(error).__name__}: {error}"

    def fetch_addresses(pair):
        device, _ = pair

        try:
            return _get_container_ip_addresses(device)
        except Exception as error:
            return error

    with ThreadPoolExecutor(max_workers=len(running)) as pool:
        address_results = list(pool.map(fetch_addresses, running))

    for (device, result), addresses in zip(running, address_results):
        entry = stats.get(result["container"])

        if entry:
            usage = entry.get("MemUsage", "Unknown")

            result["cpu_percent"] = _percent(entry.get("CPUPerc", ""))
            result["memory_percent"] = _percent(entry.get("MemPerc", ""))
            result["memory_usage"] = usage
            result["memory_limit"] = (
                usage.split("/")[-1].strip() if "/" in usage else "Unknown"
            )

        if isinstance(addresses, Exception):
            result["message"] = f"{type(addresses).__name__}: {addresses}"
            continue

        result["ipv4"] = addresses["ipv4"]
        result["ipv6"] = addresses["ipv6"]

        if entry:
            result["success"] = True
            result["message"] = (
                "Device monitoring information retrieved successfully."
            )

    return results


_monitor_lock = threading.Lock()
_monitor_cache = {"time": 0.0, "key": None, "data": None}


def get_device_monitoring(device):
    """Monitoring information for a single device."""

    return _collect_monitoring([device])[0]


def get_all_device_monitoring(devices=None, use_cache=True):
    """
    Monitoring information for every device.

    Answers are cached for 'monitoring_cache_seconds' so several browser tabs
    (or quick refresh clicks) share one docker stats call.
    """

    if devices is None:
        devices = load_devices()

    ttl = float(get_settings().get("monitoring_cache_seconds", 3))
    key = tuple(device["name"] for device in devices)

    with _monitor_lock:
        fresh = (
            use_cache
            and ttl > 0
            and _monitor_cache["key"] == key
            and time.monotonic() - _monitor_cache["time"] < ttl
        )

        if not fresh:
            _monitor_cache["data"] = _collect_monitoring(devices)
            _monitor_cache["key"] = key
            _monitor_cache["time"] = time.monotonic()

        return list(_monitor_cache["data"])
