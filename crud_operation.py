
"""
CRUD operations for FRRouting (FRR) devices via Netmiko SSH directly into the FRR CLI.

Supported operations:
CREATE - Loopback, Static Route, OSPF Network
READ   - Interfaces, Routes, Configuration Backup
UPDATE - Description, Administrative State, Peer Link State, Interface IP
DELETE - Loopback, Static Route, OSPF Network

Interface Monitoring:
- Administrative State
- Operational State
- Peer Link Control

Monitoring sources:
- Physical/Linux interfaces: Docker + ip -j link show
- Virtual FRR interfaces: FRR running configuration and interface brief
"""

import datetime
import ipaddress
import json
import os
import re
import subprocess
import time

import yaml

from netmiko import ConnectHandler
from netmiko.exceptions import (
    NetmikoAuthenticationException,
    NetmikoTimeoutException
)


# =========================================================
# CONFIGURATION
# =========================================================

CONTAINERLAB_NAME = "netauto-lab"


# Actual connections defined in lab.clab.yaml.
# Each connection is listed in both directions.

PEER_LINKS = {
    ("R1", "eth1"): ("SW1", "eth1"),
    ("SW1", "eth1"): ("R1", "eth1"),

    ("R2", "eth1"): ("SW1", "eth2"),
    ("SW1", "eth2"): ("R2", "eth1"),

    ("R1", "eth2"): ("R2", "eth2"),
    ("R2", "eth2"): ("R1", "eth2"),
}


# =========================================================
# INVENTORY
# =========================================================

def load_devices(path="devices.yaml"):
    """Load devices from either a direct YAML list or {devices: [...]} mapping."""

    if not os.path.isfile(path):
        raise FileNotFoundError(
            f"Device inventory not found: {path}"
        )

    with open(path, "r", encoding="utf-8") as file:
        inventory = yaml.safe_load(file)

    if isinstance(inventory, dict):
        devices = inventory.get("devices")
    elif isinstance(inventory, list):
        devices = inventory
    else:
        devices = None

    if not isinstance(devices, list) or not devices:
        raise ValueError(
            "Invalid inventory. Expected a non-empty device list."
        )

    required = (
        "name",
        "host",
        "device_type",
        "username",
        "password"
    )

    for device in devices:
        if not isinstance(device, dict):
            raise ValueError(
                "Each device must be a YAML mapping."
            )

        missing = [
            field for field in required
            if not device.get(field)
        ]

        if missing:
            raise ValueError(
                f"Device inventory entry is missing: "
                f"{', '.join(missing)}"
            )

    return devices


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

    if not value or not re.fullmatch(
        r"[A-Za-z0-9/_.:-]+", value
    ):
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
        raise ValueError(
            f"Invalid IPv4 address: {value}"
        ) from error


def _validate_network(value):
    value = str(value).strip()

    try:
        network = ipaddress.ip_network(
            value,
            strict=False
        )

        if network.version != 4:
            raise ValueError("IPv4 networks only.")

        return str(network)

    except ValueError as error:
        raise ValueError(
            f"Invalid IPv4 network: {value}"
        ) from error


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
        raise ValueError(
            f"Invalid next-hop: {value}"
        ) from error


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
        raise ValueError(
            f"Invalid OSPF area: {value}"
        ) from error

    return value


# =========================================================
# NETMIKO + FRR HELPERS
# =========================================================

def _connect(device):
    """Connect directly to the FRR CLI through SSH."""

    params = {
        key: value
        for key, value in device.items()
        if key not in ("name", "description", "container_name")
    }

    params.setdefault("conn_timeout", 20)
    params.setdefault("auth_timeout", 20)
    params.setdefault("banner_timeout", 30)
    params.setdefault("read_timeout_override", 60)

    return ConnectHandler(**params)




def _execute_frr(conn, commands, read_timeout=60):
    """
    Execute FRR commands.

    Single show commands use send_command().
    Configuration sequences are sent together in one SSH execution
    to avoid waiting separately after every configuration command.
    """

    if isinstance(commands, str):
        command = commands.strip()

        if not command:
            raise ValueError("FRR command cannot be empty.")

        start = time.perf_counter()

        output = conn.send_command(
            command,
            read_timeout=read_timeout,
            strip_prompt=True,
            strip_command=True
        )

        elapsed = time.perf_counter() - start

        return output.strip()

    if not commands:
        raise ValueError("At least one FRR command is required.")

    # Remove empty commands and combine the sequence.
    command_sequence = "\n".join(
        str(command).strip()
        for command in commands
        if str(command).strip()
    )

    if not command_sequence:
        raise ValueError("No valid FRR commands provided.")

    start = time.perf_counter()

    output = conn.send_command_timing(
        command_sequence,
        read_timeout=read_timeout,
        last_read=1.0,
        strip_prompt=True,
        strip_command=True
    )

    elapsed = time.perf_counter() - start

    return output.strip()


    if not commands:
        raise ValueError("At least one FRR command is required.")

    outputs = []

    for command in commands:
        command = str(command).strip()

        if not command:
            continue

        start = time.perf_counter()

        output = conn.send_command_timing(
            command,
            read_timeout=read_timeout,
            last_read=1.0,
            strip_prompt=True,
            strip_command=True
        )

        elapsed = time.perf_counter() - start
        if output and output.strip():
            outputs.append(output.strip())

    return "\n".join(outputs)


def _has_cli_error(output):
    """Detect common FRR command errors."""

    error_markers = (
        "% Unknown command",
        "% Invalid command",
        "% Command incomplete",
        "% Ambiguous command",
        "Cannot find",
        "Permission denied",
        "command not found"
    )

    return any(
        marker.lower() in output.lower()
        for marker in error_markers
    )



def _save_config(conn):
    """Save FRR configuration and measure execution time."""

    start = time.perf_counter()

    try:
        output = conn.send_command_timing(
            "write memory",
            read_timeout=30,
            last_read=2.0,
            strip_prompt=True,
            strip_command=True
        ).strip()

        if _has_cli_error(output):
            raise RuntimeError(
                f"FRR configuration save failed: {output}"
            )

        return output

    finally:
        elapsed = time.perf_counter() - start



# =========================================================
# DOCKER INTERFACE HELPERS
# =========================================================

def _get_container_name(device):
    """Determine the Containerlab container name."""

    custom_name = device.get("container_name")

    if custom_name:
        return str(custom_name).strip()

    device_name = str(
        device.get("name", "")
    ).strip().lower()

    if not device_name or not re.fullmatch(
        r"[a-z0-9_.-]+", device_name
    ):
        raise ValueError(
            "Invalid device name for Docker monitoring."
        )

    return f"clab-{CONTAINERLAB_NAME}-{device_name}"


def _docker_exec(device, command, timeout=10):
    """Execute a Linux command inside a Containerlab device."""

    container_name = _get_container_name(device)

    try:
        result = subprocess.run(
            [
                "docker",
                "exec",
                container_name,
                *command
            ],
            capture_output=True,
            text=True,
            timeout=timeout
        )

    except FileNotFoundError as error:
        raise RuntimeError(
            "Docker command was not found. Check Docker installation."
        ) from error

    except subprocess.TimeoutExpired as error:
        raise RuntimeError(
            f"Docker command timed out for {container_name}."
        ) from error

    if result.returncode != 0:
        raise RuntimeError(
            f"Docker command failed on {container_name}: "
            f"{result.stderr.strip()}"
        )

    return result.stdout.strip()


def _get_linux_interface_states(device):
    """
    Retrieve Linux interface states through Docker.

    Administrative state:
        UP flag present = UP
        UP flag absent  = DOWN

    Operational state:
        Retrieved from Linux operstate.
    """

    output = _docker_exec(
        device,
        ["ip", "-j", "link", "show"]
    )

    try:
        interfaces = json.loads(output)

    except json.JSONDecodeError as error:
        raise RuntimeError(
            "Invalid JSON returned by Docker interface monitoring."
        ) from error

    interface_states = {}

    for interface in interfaces:
        name = interface.get("ifname")

        if not name:
            continue

        flags = interface.get("flags", [])

        interface_states[name] = {
            "administrative_state": (
                "UP" if "UP" in flags else "DOWN"
            ),
            "operational_state": (
                interface.get("operstate", "UNKNOWN").upper()
            )
        }

    return interface_states


# =========================================================
# VERIFICATION HELPERS
# =========================================================

def _has_line(output, expected):
    expected = expected.strip()

    return any(
        line.strip() == expected
        for line in output.splitlines()
    )


def _interface_config_command(interface):
    """Retrieve the full running configuration."""

    return "show running-config"


def _extract_interface_config(output, interface):
    """Extract the configuration belonging to one interface."""

    interface = _validate_interface(interface)

    expected_header = f"interface {interface}"
    lines = output.splitlines()

    interface_lines = []
    found_interface = False

    for line in lines:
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


def _verify_interface_config(output, interface, expected_lines):
    """Verify expected configuration inside a specific interface."""

    interface_config = _extract_interface_config(
        output,
        interface
    )

    if not interface_config:
        return False

    return all(
        _has_line(interface_config, line)
        for line in expected_lines
    )


def _verify_absent(output, expected):
    return not _has_line(output, expected)


def _verify_interface_state(output, interface, expected_state):
    """Verify administrative interface state using running configuration."""

    interface_config = _extract_interface_config(
        output,
        interface
    )

    if not interface_config:
        return False

    is_shutdown = _has_line(
        interface_config,
        "shutdown"
    )

    if expected_state == "down":
        return is_shutdown

    if expected_state == "up":
        return not is_shutdown

    return False


# =========================================================
# INTERFACE MONITORING HELPERS
# =========================================================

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


def _get_administrative_state(config_output, interface):
    """Determine administrative state from FRR configuration."""

    interface_config = _extract_interface_config(
        config_output,
        interface
    )

    if not interface_config:
        return "UNKNOWN"

    is_shutdown = _has_line(
        interface_config,
        "shutdown"
    )

    return "DOWN" if is_shutdown else "UP"


def _format_interface_status(interfaces):
    """Format interface monitoring results into a readable table."""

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
# ==

def _run(
    device,
    config_cmds=None,
    verify_cmd=None,
    verifier=None
):
    """Run an FRR operation with safe SSH cleanup and timing diagnostics."""

    device_name = device.get("name", "Unknown")

    result = {
        "success": False,
        "device": device_name,
        "message": "",
        "config_output": "",
        "verification": ""
    }

    conn = None
    timings = {}
    total_start = time.perf_counter()

    def mark(label, start):
        elapsed = time.perf_counter() - start
        timings[label] = elapsed
    try:
        start = time.perf_counter()
        conn = _connect(device)
        mark("connection", start)

        if config_cmds:
            config_sequence = [
                "configure terminal",
                *config_cmds,
                "end"
            ]

            start = time.perf_counter()
            result["config_output"] = _execute_frr(
                conn,
                config_sequence
            )
            mark("configuration", start)

            start = time.perf_counter()
            has_error = _has_cli_error(
                result["config_output"]
            )
            mark("configuration error check", start)

            if has_error:
                raise RuntimeError(
                    f"FRR rejected configuration: "
                    f"{result['config_output']}"
                )

            start = time.perf_counter()
            save_output = _save_config(conn)
            mark("save", start)

            if save_output:
                result["config_output"] += (
                    "\n\n--- SAVE CONFIGURATION ---\n"
                    + save_output
                )

        if verify_cmd:
            start = time.perf_counter()
            result["verification"] = _execute_frr(
                conn,
                verify_cmd
            )
            mark("verification command", start)

            start = time.perf_counter()
            has_error = _has_cli_error(
                result["verification"]
            )
            mark("verification error check", start)

            if has_error:
                raise RuntimeError(
                    f"FRR verification command failed: "
                    f"{result['verification']}"
                )

        if verifier is not None:
            start = time.perf_counter()
            verified = verifier(result["verification"])
            mark("result verifier", start)

            if not verified:
                result["message"] = (
                    "Command executed, but verification did not "
                    "confirm the expected state."
                )
                return result

        start = time.perf_counter()
        result["success"] = True
        result["message"] = (
            "Operation completed successfully."
        )
        mark("result assignment", start)

    except NetmikoAuthenticationException:
        result["message"] = (
            "Authentication failed. Check device credentials."
        )

    except NetmikoTimeoutException:
        result["message"] = (
            "Connection timed out. Check device IP and SSH connectivity."
        )

    except (ValueError, FileNotFoundError):
        raise

    except Exception as error:
        result["message"] = (
            f"{type(error).__name__}: {error}"
        )

    finally:
        if conn is not None:
            start = time.perf_counter()

            try:
                # Avoid LinuxSSH.cleanup(), which sends "exit"
                # and waits for a prompt that FRR does not return.
                if conn.remote_conn is not None:
                    conn.remote_conn.close()

                if conn.remote_conn_pre is not None:
                    conn.remote_conn_pre.close()

                # Preserve Netmiko session logging cleanup.
                if conn.session_log:
                    conn.session_log.close()

                # Remove Netmiko's logging filter.
                import logging
                logging.getLogger("netmiko").removeFilter(
                    conn._secrets_filter
                )

            except Exception as error:
                print(
                    f"[SSH CLEANUP ERROR] {error}",
                    flush=True
                )

            mark("direct SSH cleanup", start)

        for stage, duration in timings.items():
            print(
                f"{stage.upper():<28}: {duration:.4f}s",
                flush=True
            )

        print(
            f"{'TOTAL':<28}: "
            f"{time.perf_counter() - total_start:.4f}s",
            flush=True
        )

        print("=" * 45, flush=True)

    return result



# =========================================================
# CREATE OPERATIONS
# =========================================================

def create_loopback(device, loopback_id, ip_address):
    """Create a Loopback interface with an IPv4 address."""

    loopback_id = _validate_loopback_id(loopback_id)
    ip_address = _validate_ipv4(ip_address)

    interface = f"Loopback{loopback_id}"

    config = [
        f"interface {interface}",
        f"ip address {ip_address}",
        "no shutdown",
        "exit"
    ]

    return _run(
        device,
        config,
        _interface_config_command(interface),
        lambda output: _verify_interface_config(
            output,
            interface,
            [f"ip address {ip_address}"]
        )
    )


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

    config = [
        "router ospf",
        statement,
        "exit"
    ]

    return _run(
        device,
        config,
        "show running-config",
        lambda output: _has_line(output, statement)
    )


# =========================================================
# READ OPERATIONS
# =========================================================

def read_routes(device):
    """Retrieve the routing table from an FRR device."""

    return _run(
        device,
        verify_cmd="show ip route"
    )


def backup_config(device):
    """Retrieve and save the running configuration."""

    result = {
        "success": False,
        "device": device.get("name", "Unknown"),
        "message": "",
        "config_output": "",
        "verification": ""
    }

    conn = None

    try:
        conn = _connect(device)

        config_output = _execute_frr(
            conn,
            "show running-config"
        )

        if _has_cli_error(config_output):
            raise RuntimeError(
                f"Unable to retrieve running configuration: {config_output}"
            )

        result["config_output"] = config_output

        backup_dir = "backups"
        os.makedirs(backup_dir, exist_ok=True)

        timestamp = time.strftime("%Y%m%d-%H%M%S")
        device_name = device.get("name", "Unknown")

        filename = f"{device_name}_{timestamp}.txt"
        filepath = os.path.join(backup_dir, filename)

        with open(filepath, "w", encoding="utf-8") as backup_file:
            backup_file.write(config_output)

        result["success"] = True
        result["message"] = (
            f"Configuration backup created successfully: {filepath}"
        )
        result["verification"] = filepath

    except NetmikoAuthenticationException:
        result["message"] = (
            "Authentication failed. Check device credentials."
        )

    except NetmikoTimeoutException:
        result["message"] = (
            "Connection timed out. Check device IP and SSH connectivity."
        )

    except Exception as error:
        result["message"] = (
            f"{type(error).__name__}: {error}"
        )

    finally:
        if conn is not None:
            try:
                conn.disconnect()
            except Exception:
                pass

    return result



def read_interfaces(device):
    """Retrieve interface states with optimized SSH cleanup."""

    result = {
        "success": False,
        "device": device.get("name", "Unknown"),
        "message": "",
        "config_output": "",
        "verification": "",
        "interfaces": []
    }

    conn = None

    try:
        # 1. Establish Netmiko connection
        conn = _connect(device)

        # 2. Retrieve FRR interface status
        brief_output = _execute_frr(
            conn,
            "show interface brief"
        )

        if _has_cli_error(brief_output):
            raise RuntimeError(
                f"Unable to retrieve interface status: {brief_output}"
            )

        # 3. Retrieve FRR running configuration
        config_output = _execute_frr(
            conn,
            "show running-config"
        )

        if _has_cli_error(config_output):
            raise RuntimeError(
                f"Unable to retrieve running configuration: {config_output}"
            )

        result["config_output"] = config_output

        frr_interfaces = _parse_interface_brief(brief_output)

        if not frr_interfaces:
            result["verification"] = brief_output
            result["message"] = (
                "Could not parse interface brief output. "
                "Check the FRR command output format."
            )
            return result

        # 4. Retrieve Docker/Linux interface states
        linux_states = _get_linux_interface_states(device)

        # 5. Merge interface information
        interfaces = []

        for interface in frr_interfaces:
            name = interface["name"]

            # Physical interfaces: use Docker/Linux state
            if name in linux_states:
                interface["administrative_state"] = (
                    linux_states[name]["administrative_state"]
                )

                interface["operational_state"] = (
                    linux_states[name]["operational_state"]
                )

                interface["monitoring_source"] = "Docker/Linux"

                interfaces.append(interface)

            # Virtual interfaces: use FRR configuration
            else:
                interface_config = _extract_interface_config(
                    config_output,
                    name
                )

                if not interface_config:
                    continue

                interface["administrative_state"] = (
                    _get_administrative_state(
                        config_output,
                        name
                    )
                )

                interface["monitoring_source"] = "FRR"

                interfaces.append(interface)

        result["interfaces"] = interfaces

        result["verification"] = _format_interface_status(
            interfaces
        )

        result["success"] = True
        result["message"] = (
            "Interface states retrieved successfully."
        )

    except NetmikoAuthenticationException:
        result["message"] = (
            "Authentication failed. Check device credentials."
        )

    except NetmikoTimeoutException:
        result["message"] = (
            "Connection timed out. Check device IP and SSH connectivity."
        )

    except Exception as error:
        result["message"] = (
            f"{type(error).__name__}: {error}"
        )

    finally:
        # 6. Optimized SSH cleanup
        if conn is not None:

            # Close interactive SSH channel
            try:
                if conn.remote_conn is not None:
                    conn.remote_conn.close()
                    conn.remote_conn = None

            except Exception as error:
                print(
                    f"[SSH CLEANUP] Channel close error: {error}",
                    flush=True
                )

            # Close SSH client and Paramiko transport
            try:
                if conn.remote_conn_pre is not None:
                    conn.remote_conn_pre.close()
                    conn.remote_conn_pre = None

            except Exception as error:
                print(
                    f"[SSH CLEANUP] Client close error: {error}",
                    flush=True
                )

    return result

# =========================================================
# UPDATE: ADMINISTRATIVE STATE
# =========================================================

def update_interface_state(device, interface, state):
    """
    Update and verify interface administrative state.

    Physical/Linux interfaces:
        Uses Docker ip link set and verifies Linux interface flags.

    Virtual FRR interfaces:
        Uses FRR shutdown/no shutdown and verifies running config.

    Administrative state and operational state are checked separately.
    """

    interface = _validate_interface(interface)
    state = str(state).strip().lower()

    if state not in ("up", "down"):
        raise ValueError(
            "Interface state must be 'up' or 'down'."
        )

    expected_state = state.upper()
    device_name = device.get("name", "Unknown")

    # -----------------------------------------------------
    # CHECK WHETHER THIS IS A LINUX INTERFACE
    # -----------------------------------------------------

    try:
        linux_states = _get_linux_interface_states(device)

    except Exception as error:
        return {
            "success": False,
            "device": device_name,
            "message": (
                "Unable to check Linux interface state: "
                f"{type(error).__name__}: {error}"
            ),
            "config_output": "",
            "verification": ""
        }

    # -----------------------------------------------------
    # PHYSICAL / LINUX INTERFACE
    # -----------------------------------------------------

    if interface in linux_states:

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

        try:
            command = [
                "ip",
                "link",
                "set",
                "dev",
                interface,
                state
            ]

            output = _docker_exec(
                device,
                command
            )

            result["config_output"] = (
                f"Device: {device_name}\n"
                f"Interface: {interface}\n"
                f"Command: {' '.join(command)}\n"
                f"Output: {output or 'Command completed.'}"
            )

            # -------------------------------------------------
            # VERIFY THE ACTUAL LINUX ADMINISTRATIVE STATE
            # -------------------------------------------------

            actual_states = {}

            # Give Linux a short time to apply the interface change.
            for attempt in range(10):

                actual_states = _get_linux_interface_states(
                    device
                )

                if interface not in actual_states:
                    raise RuntimeError(
                        f"Interface {interface} disappeared "
                        "during verification."
                    )

                actual_admin = actual_states[
                    interface
                ]["administrative_state"]

                if actual_admin == expected_state:
                    break

                time.sleep(0.2)

            else:
                result["administrative_state"] = actual_admin
                result["operational_state"] = actual_states[
                    interface
                ]["operational_state"]

                result["verification"] = (
                    f"Interface: {interface}\n"
                    f"Expected Administrative State: {expected_state}\n"
                    f"Actual Administrative State: {actual_admin}\n"
                    f"Operational State: "
                    f"{result['operational_state']}"
                )

                result["message"] = (
                    "Command executed, but Linux interface "
                    "verification did not confirm the expected "
                    "administrative state."
                )

                return result

            # -------------------------------------------------
            # GET FINAL INTERFACE STATES
            # -------------------------------------------------

            final_state = actual_states[interface]

            result["administrative_state"] = (
                final_state["administrative_state"]
            )

            result["operational_state"] = (
                final_state["operational_state"]
            )

            result["verification"] = (
                f"Device: {device_name}\n"
                f"Interface: {interface}\n"
                f"Administrative State: "
                f"{result['administrative_state']}\n"
                f"Operational State: "
                f"{result['operational_state']}\n"
                f"Monitoring Source: Docker/Linux"
            )

            result["success"] = True

            result["message"] = (
                f"{device_name} {interface} administrative "
                f"state successfully changed to "
                f"{result['administrative_state']}. "
                f"Operational state: "
                f"{result['operational_state']}."
            )

        except Exception as error:
            result["message"] = (
                f"{type(error).__name__}: {error}"
            )

        return result

    # -----------------------------------------------------
    # VIRTUAL FRR INTERFACE
    # -----------------------------------------------------

    config_command = (
        "no shutdown"
        if state == "up"
        else "shutdown"
    )

    config = [
        f"interface {interface}",
        config_command,
        "exit"
    ]

    return _run(
        device,
        config,
        "show running-config",
        lambda output: _verify_interface_state(
            output,
            interface,
            state
        )
    )


# =========================================================
# UPDATE: PEER LINK CONTROL
# =========================================================

def update_peer_link_state(
    device,
    interface,
    state,
    devices_path="devices.yaml"
):
    """
    Change the state of the connected peer's Linux interface.

    Example:
        R1 eth1 DOWN -> disables SW1 eth1.
        R1 eth1 UP   -> enables SW1 eth1.

    This does not change the local device's administrative state.
    It changes the peer endpoint so the local link can lose or
    regain carrier.

    Only interfaces explicitly listed in PEER_LINKS are allowed.
    """

    interface = _validate_interface(interface)
    state = str(state).strip().lower()

    if state not in ("up", "down"):
        raise ValueError(
            "Peer link state must be 'up' or 'down'."
        )

    local_name = str(
        device.get("name", "")
    ).strip().upper()

    link_key = (local_name, interface)

    if link_key not in PEER_LINKS:
        raise ValueError(
            f"No peer connection is configured for "
            f"{local_name} {interface}. "
            "Peer Link Control is only available for mapped "
            "Ethernet links. Loopback interfaces cannot be used."
        )

    peer_name, peer_interface = PEER_LINKS[link_key]

    # Load inventory to find the peer device.
    devices = load_devices(devices_path)

    peer_device = next(
        (
            item for item in devices
            if str(item.get("name", "")).strip().upper()
            == peer_name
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
        # -------------------------------------------------
        # CHANGE PEER INTERFACE STATE
        # -------------------------------------------------

        command = [
            "ip",
            "link",
            "set",
            "dev",
            peer_interface,
            state
        ]

        output = _docker_exec(
            peer_device,
            command
        )

        result["config_output"] = (
            f"Peer device: {peer_name}\n"
            f"Peer interface: {peer_interface}\n"
            f"Command: {' '.join(command)}\n"
            f"Output: {output or 'Command completed.'}"
        )

        # -------------------------------------------------
        # VERIFY PEER ADMINISTRATIVE STATE
        # -------------------------------------------------

        peer_states = _get_linux_interface_states(
            peer_device
        )

        if peer_interface not in peer_states:
            raise RuntimeError(
                f"Peer interface {peer_interface} was not found "
                f"on {peer_name}."
            )

        actual_peer_state = peer_states[
            peer_interface
        ]["administrative_state"]

        result["peer_administrative_state"] = actual_peer_state

        if actual_peer_state != state.upper():
            raise RuntimeError(
                f"Peer interface verification failed. "
                f"Expected {state.upper()}, got {actual_peer_state}."
            )

        # -------------------------------------------------
        # CHECK LOCAL INTERFACE OPERATIONAL STATE
        # -------------------------------------------------

        local_states = _get_linux_interface_states(
            device
        )

        if interface in local_states:
            result["local_operational_state"] = (
                local_states[interface]["operational_state"]
            )

        result["success"] = True

        result["message"] = (
            f"Peer link operation completed successfully. "
            f"{peer_name} {peer_interface} is "
            f"administratively {actual_peer_state}. "
            f"{local_name} {interface} operational state: "
            f"{result['local_operational_state']}."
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
        result["message"] = (
            f"{type(error).__name__}: {error}"
        )

    return result


# =========================================================
# UPDATE: DESCRIPTION
# =========================================================

def update_description(device, interface, description):
    """Update an interface description."""

    interface = _validate_interface(interface)
    description = _validate_description(description)

    config = [
        f"interface {interface}",
        f"description {description}",
        "exit"
    ]

    return _run(
        device,
        config,
        _interface_config_command(interface),
        lambda output: _verify_interface_config(
            output,
            interface,
            [f"description {description}"]
        )
    )


# =========================================================
# UPDATE: INTERFACE IP
# =========================================================

def update_interface_ip(device, interface, ip_address):
    """Replace an existing interface IPv4 address."""

    interface = _validate_interface(interface)
    ip_address = _validate_ipv4(ip_address)

    result = {
        "success": False,
        "device": device.get("name", "Unknown"),
        "message": "",
        "config_output": "",
        "verification": ""
    }

    conn = None

    try:
        conn = _connect(device)

        existing = _execute_frr(
            conn,
            _interface_config_command(interface)
        )

        interface_config = _extract_interface_config(
            existing,
            interface
        )

        if not interface_config:
            raise ValueError(
                f"Interface {interface} was not found "
                "in the running configuration."
            )

        old_addresses = []

        for line in interface_config.splitlines():
            match = re.fullmatch(
                r"\s*ip address\s+(\S+)\s*",
                line
            )

            if match:
                old_addresses.append(match.group(1))

        config = [
            f"interface {interface}"
        ]

        for old_ip in old_addresses:
            config.append(
                f"no ip address {old_ip}"
            )

        config.extend([
            f"ip address {ip_address}",
            "exit"
        ])

        result["config_output"] = _execute_frr(
            conn,
            [
                "configure terminal",
                *config,
                "end"
            ]
        )

        if _has_cli_error(result["config_output"]):
            raise RuntimeError(
                f"FRR rejected configuration: "
                f"{result['config_output']}"
            )

        save_output = _save_config(conn)

        if save_output:
            result["config_output"] += (
                "\n\n--- SAVE CONFIGURATION ---\n"
                + save_output
            )

        result["verification"] = _execute_frr(
            conn,
            _interface_config_command(interface)
        )

        verified = _verify_interface_config(
            result["verification"],
            interface,
            [f"ip address {ip_address}"]
        )

        if verified:
            result["success"] = True
            result["message"] = (
                "Interface IP updated and verified successfully."
            )
        else:
            result["message"] = (
                "IP update executed, but verification failed."
            )

    except NetmikoAuthenticationException:
        result["message"] = (
            "Authentication failed. Check device credentials."
        )

    except NetmikoTimeoutException:
        result["message"] = (
            "Connection timed out. Check device IP and SSH connectivity."
        )

    except Exception as error:
        result["message"] = (
            f"{type(error).__name__}: {error}"
        )

    finally:
        if conn is not None:
            try:
                conn.disconnect()
            except Exception:
                pass

    return result


# =========================================================
# DELETE OPERATIONS
# =========================================================

def delete_loopback(device, loopback_id):
    """Delete a Loopback interface."""

    loopback_id = _validate_loopback_id(loopback_id)
    interface = f"Loopback{loopback_id}"

    return _run(
        device,
        [f"no interface {interface}"],
        "show running-config",
        lambda output: not _has_line(
            output,
            f"interface {interface}"
        )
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
        lambda output: _verify_absent(
            output,
            route
        )
    )


def delete_ospf_network(device, network, area="0"):
    """Delete an OSPF network statement."""

    network = _validate_network(network)
    area = _validate_area(area)

    statement = f"network {network} area {area}"

    config = [
        "router ospf",
        f"no {statement}",
        "exit"
    ]

    return _run(
        device,
        config,
        "show running-config",
        lambda output: _verify_absent(
            output,
            statement
        )
    )


# =========================================================
# END OF CRUD OPERATIONS
# =========================================================


# =========================================================
# ROUTER / DEVICE MONITORING
# =========================================================

def _docker_host_command(command, timeout=15):
    """Execute a Docker command from the WSL host."""

    try:
        result = subprocess.run(
            command,
            capture_output=True,
            text=True,
            timeout=timeout
        )

    except FileNotFoundError as error:
        raise RuntimeError(
            "Docker command was not found."
        ) from error

    except subprocess.TimeoutExpired as error:
        raise RuntimeError(
            "Docker monitoring command timed out."
        ) from error

    if result.returncode != 0:
        raise RuntimeError(
            result.stderr.strip() or "Docker command failed."
        )

    return result.stdout.strip()


def _get_container_status(device):
    """Retrieve container status and start time."""

    container = _get_container_name(device)

    output = _docker_host_command([
        "docker",
        "inspect",
        "--format",
        "{{json .State}}",
        container
    ])

    try:
        state = json.loads(output)
    except json.JSONDecodeError as error:
        raise RuntimeError(
            "Unable to parse Docker container status."
        ) from error

    return {
        "status": state.get("Status", "unknown").upper(),
        "running": bool(state.get("Running", False)),
        "started_at": state.get("StartedAt")
    }


def _get_container_resources(device):
    """Retrieve CPU and memory usage from Docker statistics."""

    container = _get_container_name(device)

    output = _docker_host_command([
        "docker",
        "stats",
        "--no-stream",
        "--format",
        "{{json .}}",
        container
    ])

    try:
        stats = json.loads(output)
    except json.JSONDecodeError as error:
        raise RuntimeError(
            "Unable to parse Docker resource statistics."
        ) from error

    cpu_text = stats.get("CPUPerc", "0%").replace("%", "").strip()
    memory_text = stats.get("MemPerc", "0%").replace("%", "").strip()

    try:
        cpu_percent = float(cpu_text)
    except (ValueError, TypeError):
        cpu_percent = None

    try:
        memory_percent = float(memory_text)
    except (ValueError, TypeError):
        memory_percent = None

    return {
        "cpu_percent": cpu_percent,
        "memory_percent": memory_percent,
        "memory_usage": stats.get("MemUsage", "Unknown"),
        "memory_limit": (
            stats.get("MemUsage", "").split("/")[-1].strip()
            if "/" in stats.get("MemUsage", "")
            else "Unknown"
        )
    }


def _get_container_ip_addresses(device):
    """Retrieve IPv4 and IPv6 addresses from Linux interfaces."""

    output = _docker_exec(
        device,
        ["ip", "-j", "addr", "show"]
    )

    try:
        interfaces = json.loads(output)
    except json.JSONDecodeError as error:
        raise RuntimeError(
            "Unable to parse container IP addresses."
        ) from error

    ipv4_addresses = []
    ipv6_addresses = []

    for interface in interfaces:
        interface_name = interface.get("ifname", "Unknown")

        for address in interface.get("addr_info", []):
            family = address.get("family")
            local = address.get("local")
            prefix = address.get("prefixlen")

            if not local:
                continue

            # Exclude loopback addresses from the device summary.
            if local in ("127.0.0.1", "::1"):
                continue

            address_entry = {
                "interface": interface_name,
                "address": f"{local}/{prefix}"
            }

            if family == "inet":
                ipv4_addresses.append(address_entry)

            elif family == "inet6":
                ipv6_addresses.append(address_entry)

    return {
        "ipv4": ipv4_addresses,
        "ipv6": ipv6_addresses
    }


def _calculate_uptime(started_at):
    """Calculate container uptime from Docker start time."""

    if not started_at:
        return "Unknown"

    try:
        start_time = datetime.datetime.fromisoformat(
            started_at.replace("Z", "+00:00")
        )

        now = datetime.datetime.now(
            datetime.timezone.utc
        )

        seconds = max(
            0,
            int((now - start_time).total_seconds())
        )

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


def get_device_monitoring(device):
    """
    Collect router monitoring information.

    Includes:
    - Container online/offline status
    - CPU usage
    - Memory usage
    - IPv4 addresses
    - IPv6 addresses
    - Device type
    - Uptime

    Resource usage and IP addresses are retrieved only when
    the container is running.
    """

    device_name = device.get("name", "Unknown")

    result = {
        "success": False,
        "device": device_name,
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

    try:
        # ---------------------------------------------
        # CONTAINER STATUS
        # ---------------------------------------------

        container_state = _get_container_status(device)

        result["status"] = container_state["status"]

        if not container_state["running"]:
            result["message"] = (
                f"Device container is {result['status']}."
            )

            return result

        # ---------------------------------------------
        # CPU AND MEMORY
        # ---------------------------------------------

        resources = _get_container_resources(device)

        result["cpu_percent"] = resources["cpu_percent"]
        result["memory_percent"] = resources["memory_percent"]
        result["memory_usage"] = resources["memory_usage"]
        result["memory_limit"] = resources["memory_limit"]

        # ---------------------------------------------
        # IPV4 AND IPV6
        # ---------------------------------------------

        addresses = _get_container_ip_addresses(device)

        result["ipv4"] = addresses["ipv4"]
        result["ipv6"] = addresses["ipv6"]

        # ---------------------------------------------
        # UPTIME
        # ---------------------------------------------

        result["uptime"] = _calculate_uptime(
            container_state["started_at"]
        )

        result["success"] = True

        result["message"] = (
            "Device monitoring information retrieved successfully."
        )

    except Exception as error:
        result["message"] = (
            f"{type(error).__name__}: {error}"
        )

    return result


def get_all_device_monitoring(devices=None):
    """Retrieve monitoring information for all inventory devices."""

    if devices is None:
        devices = load_devices()

    results = []

    for device in devices:
        results.append(
            get_device_monitoring(device)
        )

    return results
