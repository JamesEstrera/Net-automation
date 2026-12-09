
"""
NetAuto - Interactive CLI for FRR Network Automation

Run:
    python3 main.py

Uses:
    crud_operation.py
    devices.yaml

Features:
    - Create, Read, Update, Delete
    - Multiple-device execution
    - Concurrent device operations
    - Input validation
    - Delete confirmation
    - Per-device error handling
"""

import ipaddress
from concurrent.futures import ThreadPoolExecutor, as_completed

import crud_operation as crud


# =========================================================
# CONFIGURATION
# =========================================================

MAX_WORKERS = 5


# =========================================================
# INPUT VALIDATION
# =========================================================

def get_input(prompt):
    """Get non-empty user input."""

    while True:
        value = input(prompt).strip()

        if value:
            return value

        print("Input cannot be empty. Try again.")


def get_loopback_id(prompt):
    """Validate Loopback ID."""

    while True:
        value = input(prompt).strip()

        if not value.isdigit():
            print("Invalid ID. Enter a numeric Loopback ID.")
            continue

        return value


def get_ip_address(prompt):
    """Validate an IPv4 interface address."""

    while True:
        value = input(prompt).strip()

        try:
            address = ipaddress.ip_interface(value)

            if address.version != 4:
                raise ValueError()

            return value

        except ValueError:
            print("Invalid IPv4 address. Example: 10.10.99.1/32")


def get_network(prompt):
    """Validate an IPv4 network."""

    while True:
        value = input(prompt).strip()

        try:
            network = ipaddress.ip_network(value, strict=False)

            if network.version != 4:
                raise ValueError()

            return value

        except ValueError:
            print("Invalid network. Example: 10.100.0.0/16")


def get_interface(prompt):
    """Get an interface name."""

    return get_input(prompt)


def get_interface_state():
    """Validate interface state."""

    while True:
        state = input("State (up/down): ").strip().lower()

        if state in ("up", "down"):
            return state

        print("Invalid state. Enter 'up' or 'down'.")


def get_next_hop():
    """Validate an IPv4 next-hop or blackhole."""

    while True:
        value = input(
            "Next-hop or 'blackhole' [blackhole]: "
        ).strip() or "blackhole"

        if value.lower() == "blackhole":
            return "blackhole"

        try:
            address = ipaddress.ip_address(value)

            if address.version != 4:
                raise ValueError()

            return value

        except ValueError:
            print("Invalid IPv4 next-hop address.")


def get_confirmation(action):
    """Ask for confirmation before destructive operations."""

    print(f"\nWARNING: You are about to {action}.")
    confirmation = input("Continue? (y/N): ").strip().lower()

    return confirmation == "y"


# =========================================================
# DEVICE SELECTION
# =========================================================

def pick_devices(devices):
    """Allow selection of one or multiple devices."""

    if not devices:
        print("\nNo devices available.")
        return []

    print("\nAVAILABLE DEVICES")
    print("-" * 45)

    for index, device in enumerate(devices, 1):
        print(
            f"{index}. {device['name']} "
            f"({device['host']})"
        )

    print(f"{len(devices) + 1}. ALL DEVICES")

    while True:
        choice = input(
            "\nSelect device number(s), comma-separated: "
        ).strip()

        if not choice:
            print("Please select at least one device.")
            continue

        if choice == str(len(devices) + 1):
            return devices

        try:
            indices = [
                int(item.strip())
                for item in choice.split(",")
            ]

        except ValueError:
            print("Invalid selection. Enter numbers only.")
            continue

        if len(indices) != len(set(indices)):
            print("Duplicate selections are not allowed.")
            continue

        if any(
            index < 1 or index > len(devices)
            for index in indices
        ):
            print("One or more device numbers are invalid.")
            continue

        return [devices[index - 1] for index in indices]


# =========================================================
# MULTI-DEVICE EXECUTION
# =========================================================

def execute_on_devices(devices, operation, *args):
    """
    Execute an existing CRUD function on multiple devices
    concurrently.

    Each device receives its own result. A failure on one
    device does not stop operations on the other devices.
    """

    if not devices:
        print("\nNo devices selected.")
        return []

    results = []

    print("\nStarting network operation...")
    print(f"Selected devices: {len(devices)}")
    print("Execution mode: Concurrent")
    print("-" * 45)

    def run_device(device):
        try:
            return operation(device, *args)

        except Exception as error:
            return {
                "success": False,
                "device": device.get("name", "Unknown"),
                "message": str(error),
                "verification": "Operation failed before verification."
            }

    worker_count = min(MAX_WORKERS, len(devices))

    with ThreadPoolExecutor(max_workers=worker_count) as executor:

        future_map = {
            executor.submit(run_device, device): device
            for device in devices
        }

        for future in as_completed(future_map):
            device = future_map[future]

            try:
                result = future.result()

                if not isinstance(result, dict):
                    result = {
                        "success": False,
                        "device": device.get("name", "Unknown"),
                        "message": "CRUD function returned an unexpected result.",
                        "verification": ""
                    }

                # Ensure the device name is displayed.
                result.setdefault(
                    "device",
                    device.get("name", "Unknown")
                )

                results.append(result)

            except Exception as error:
                results.append({
                    "success": False,
                    "device": device.get("name", "Unknown"),
                    "message": str(error),
                    "verification": ""
                })

    return results


# =========================================================
# RESULT DISPLAY
# =========================================================

def show_results(results):
    """Display results returned by CRUD operations."""

    if not results:
        print("\nNo operations were executed.")
        return

    successful = 0
    failed = 0

    for result in results:

        success = result.get("success", False)

        if success:
            successful += 1
            symbol = "[SUCCESS]"
        else:
            failed += 1
            symbol = "[FAILED]"

        print("\n" + "=" * 55)
        print(f"{symbol} {result.get('device', 'Unknown Device')}")
        print(f"Message: {result.get('message', 'No message')}")

        if result.get("config_output"):
            print("\n--- CONFIGURATION / COMMAND OUTPUT ---")
            print(result["config_output"])

        if result.get("verification"):
            print("\n--- VERIFICATION ---")
            print(result["verification"])

        if result.get("backup_file"):
            print("\n--- BACKUP FILE ---")
            print(result["backup_file"])

        print("=" * 55)

    print("\nOPERATION SUMMARY")
    print("-" * 35)
    print(f"Successful: {successful}")
    print(f"Failed:     {failed}")
    print(f"Total:      {len(results)}")


# =========================================================
# MAIN MENU
# =========================================================

def menu():

    print("""
=======================================================
                 N E T A U T O
             NETWORK AUTOMATION SYSTEM
=======================================================

  CREATE
    1. Create Loopback
    2. Create Static Route
    3. Create OSPF Network

  READ
    4. Show Interfaces
    5. Show Routes
    6. Backup Running Configuration

  UPDATE
    7. Change Interface Description
    8. Change Interface State
    9. Change Interface IP

  DELETE
   10. Delete Loopback
   11. Delete Static Route
   12. Delete OSPF Network

    0. Exit

=======================================================
""")


# =========================================================
# MAIN PROGRAM
# =========================================================

def main():

    print("\nInitializing NetAuto...")

    # Load devices from the existing YAML inventory.
    try:
        devices = crud.load_devices()

        if not devices:
            print("No devices found in devices.yaml.")
            return

        print(f"Inventory loaded: {len(devices)} device(s)")

        for device in devices:
            print(
                f"  - {device['name']}: {device['host']}"
            )

    except Exception as error:
        print(f"\nUnable to load device inventory: {error}")
        return

    # Main menu loop.
    while True:

        menu()

        choice = input("Choose option: ").strip()

        try:

            # =============================================
            # EXIT
            # =============================================

            if choice == "0":
                print("\nExiting NetAuto. Goodbye!")
                break

            # =============================================
            # CREATE LOOPBACK
            # =============================================

            elif choice == "1":

                print("\n--- CREATE LOOPBACK ---")

                loopback_id = get_loopback_id("Loopback ID: ")
                ip = get_ip_address("IP Address: ")

                targets = pick_devices(devices)

                results = execute_on_devices(
                    targets,
                    crud.create_loopback,
                    loopback_id,
                    ip
                )

                show_results(results)

            # =============================================
            # CREATE STATIC ROUTE
            # =============================================

            elif choice == "2":

                print("\n--- CREATE STATIC ROUTE ---")

                network = get_network("Network: ")
                next_hop = get_next_hop()

                targets = pick_devices(devices)

                results = execute_on_devices(
                    targets,
                    crud.create_static_route,
                    network,
                    next_hop
                )

                show_results(results)

            # =============================================
            # CREATE OSPF NETWORK
            # =============================================

            elif choice == "3":

                print("\n--- CREATE OSPF NETWORK ---")

                network = get_network("Network: ")
                area = input("OSPF Area [0]: ").strip() or "0"

                targets = pick_devices(devices)

                results = execute_on_devices(
                    targets,
                    crud.create_ospf_network,
                    network,
                    area
                )

                show_results(results)

            # =============================================
            # READ
            # =============================================

            elif choice in ("4", "5", "6"):

                print("\n--- READ OPERATIONS ---")

                targets = pick_devices(devices)

                if choice == "4":

                    results = execute_on_devices(
                        targets,
                        crud.read_interfaces
                    )

                elif choice == "5":

                    results = execute_on_devices(
                        targets,
                        crud.read_routes
                    )

                else:

                    results = execute_on_devices(
                        targets,
                        crud.backup_config
                    )

                show_results(results)

            # =============================================
            # UPDATE INTERFACE DESCRIPTION
            # =============================================

            elif choice == "7":

                print("\n--- UPDATE INTERFACE DESCRIPTION ---")

                interface = get_interface("Interface: ")
                description = get_input("New Description: ")

                targets = pick_devices(devices)

                results = execute_on_devices(
                    targets,
                    crud.update_description,
                    interface,
                    description
                )

                show_results(results)

            # =============================================
            # UPDATE INTERFACE STATE
            # =============================================

            elif choice == "8":

                print("\n--- UPDATE INTERFACE STATE ---")

                interface = get_interface("Interface: ")
                state = get_interface_state()

                targets = pick_devices(devices)

                results = execute_on_devices(
                    targets,
                    crud.update_interface_state,
                    interface,
                    state
                )

                show_results(results)

            # =============================================
            # UPDATE INTERFACE IP
            # =============================================

            elif choice == "9":

                print("\n--- UPDATE INTERFACE IP ---")

                interface = get_interface("Interface: ")
                ip = get_ip_address("New IP Address: ")

                targets = pick_devices(devices)

                results = execute_on_devices(
                    targets,
                    crud.update_interface_ip,
                    interface,
                    ip
                )

                show_results(results)

            # =============================================
            # DELETE LOOPBACK
            # =============================================

            elif choice == "10":

                print("\n--- DELETE LOOPBACK ---")

                loopback_id = get_loopback_id(
                    "Loopback ID to delete: "
                )

                targets = pick_devices(devices)

                if not targets:
                    continue

                if not get_confirmation(
                    f"DELETE Loopback{loopback_id} "
                    f"on {len(targets)} device(s)"
                ):
                    print("Delete operation cancelled.")
                    continue

                results = execute_on_devices(
                    targets,
                    crud.delete_loopback,
                    loopback_id
                )

                show_results(results)

            # =============================================
            # DELETE STATIC ROUTE
            # =============================================

            elif choice == "11":

                print("\n--- DELETE STATIC ROUTE ---")

                network = get_network("Network to delete: ")
                next_hop = get_next_hop()

                targets = pick_devices(devices)

                if not targets:
                    continue

                if not get_confirmation(
                    f"DELETE static route {network} "
                    f"on {len(targets)} device(s)"
                ):
                    print("Delete operation cancelled.")
                    continue

                results = execute_on_devices(
                    targets,
                    crud.delete_static_route,
                    network,
                    next_hop
                )

                show_results(results)

            # =============================================
            # DELETE OSPF NETWORK
            # =============================================

            elif choice == "12":

                print("\n--- DELETE OSPF NETWORK ---")

                network = get_network(
                    "OSPF Network to delete: "
                )

                area = input(
                    "OSPF Area [0]: "
                ).strip() or "0"

                targets = pick_devices(devices)

                if not targets:
                    continue

                if not get_confirmation(
                    f"DELETE OSPF network {network}, "
                    f"area {area}, on {len(targets)} device(s)"
                ):
                    print("Delete operation cancelled.")
                    continue

                results = execute_on_devices(
                    targets,
                    crud.delete_ospf_network,
                    network,
                    area
                )

                show_results(results)

            # =============================================
            # INVALID OPTION
            # =============================================

            else:

                print(
                    "\nInvalid option. "
                    "Please choose from 0 to 12."
                )

        except KeyboardInterrupt:
            print("\n\nOperation interrupted.")
            continue

        except Exception as error:
            print(f"\nOperation error: {error}")


# =========================================================
# PROGRAM ENTRY POINT
# =========================================================

if __name__ == "__main__":

    try:
        main()

    except KeyboardInterrupt:
        print("\nProgram terminated.")
