
from flask import Flask, render_template, request, jsonify
import crud_operation as crud
from concurrent.futures import ThreadPoolExecutor
import time

app = Flask(__name__)


# =========================================================
# DASHBOARD
# =========================================================

@app.route("/")
def index():
    devices = crud.load_devices()

    return render_template(
        "index.html",
        devices=devices
    )


# =========================================================
# ROUTER DEVICE MONITORING
# =========================================================

@app.route("/monitoring", methods=["GET"])
def monitoring():
    try:
        devices = crud.get_all_device_monitoring()

        return jsonify({
            "success": True,
            "devices": devices
        }), 200

    except Exception as error:
        return jsonify({
            "success": False,
            "message": str(error),
            "devices": []
        }), 500


# =========================================================
# BULK MULTI-DEVICE / MULTI-INTERFACE CONFIGURATION
# =========================================================

def run_bulk_interface_config(data, inventory):

    bulk_start = time.perf_counter()

    configurations = data.get("configurations")

    if not isinstance(configurations, list) or not configurations:
        return jsonify({
            "success": False,
            "message": "Please provide at least one device configuration."
        }), 400

    inventory_map = {
        device["name"]: device
        for device in inventory
    }

    # -----------------------------------------------------
    # VALIDATE ENTIRE REQUEST
    # -----------------------------------------------------

    validation_errors = []
    seen_devices = set()

    for device_config in configurations:

        if not isinstance(device_config, dict):
            validation_errors.append("Invalid device configuration entry.")
            continue

        device_name = device_config.get("device")
        interfaces = device_config.get("interfaces")

        if not isinstance(device_name, str) or device_name not in inventory_map:
            validation_errors.append(
                f"Invalid device: {device_name}"
            )
            continue

        if device_name in seen_devices:
            validation_errors.append(
                f"Duplicate device configuration: {device_name}"
            )

        seen_devices.add(device_name)

        if not isinstance(interfaces, list) or not interfaces:
            validation_errors.append(
                f"{device_name}: At least one interface is required."
            )
            continue

        seen_interfaces = set()

        for item in interfaces:

            if not isinstance(item, dict):
                validation_errors.append(
                    f"{device_name}: Invalid interface entry."
                )
                continue

            iface = item.get("iface")
            control = item.get("control")
            state = item.get("state")

            if not isinstance(iface, str) or not iface.strip():
                validation_errors.append(
                    f"{device_name}: Interface name is required."
                )
                continue

            if iface in seen_interfaces:
                validation_errors.append(
                    f"{device_name}: Duplicate interface {iface}."
                )

            seen_interfaces.add(iface)

            if control not in ("administrative", "peer"):
                validation_errors.append(
                    f"{device_name} {iface}: Invalid control type."
                )

            if state not in ("up", "down"):
                validation_errors.append(
                    f"{device_name} {iface}: State must be up or down."
                )

    if validation_errors :
        return jsonify({
            "success": False,
            "message": "Please correct the configuration errors.",
            "errors": validation_errors
        }), 400

    # -----------------------------------------------------
    # EXECUTE INTERFACE CONFIGURATION
    # -----------------------------------------------------

    results = []

    execution_start = time.perf_counter()

    for device_entry in configurations:

        device_name = device_entry["device"]
        device_object = inventory_map[device_name]

        interface_results = []

        for item in device_entry["interfaces"]:

            iface = item["iface"].strip()
            control = item["control"]
            state = item["state"]

            try:

                if control == "administrative":

                    result = crud.update_interface_state(
                        device_object,
                        interface=iface,
                        state=state
                    )

                else:

                    result = crud.update_peer_link_state(
                        device_object,
                        interface=iface,
                        state=state
                    )

                if not isinstance(result, dict):
                    result = {
                        "success": False,
                        "message": "Unexpected operation response."
                    }

                result.setdefault("device", device_name)
                result.setdefault("interface", iface)
                result.setdefault("control", control)
                result.setdefault("state", state)

                interface_results.append(result)

            except Exception as error:

                interface_results.append({
                    "success": False,
                    "device": device_name,
                    "interface": iface,
                    "control": control,
                    "state": state,
                    "message": str(error)
                })

        successful = sum(
            1 for result in interface_results
            if result.get("success") is True
        )

        results.append({
            "device": device_name,
            "success": successful == len(interface_results),
            "total_interfaces": len(interface_results),
            "successful_interfaces": successful,
            "failed_interfaces": len(interface_results) - successful,
            "interfaces": interface_results
        })

    execution_time = time.perf_counter() - execution_start

    total_interfaces = sum(
        item["total_interfaces"] for item in results
    )

    successful_interfaces = sum(
        item["successful_interfaces"] for item in results
    )

    response_data = {
        "success": successful_interfaces == total_interfaces,
        "message": (
            "Bulk configuration completed."
            if successful_interfaces == total_interfaces
            else "Bulk configuration completed with some failures."
        ),
        "total_devices": len(results),
        "total_interfaces": total_interfaces,
        "successful_interfaces": successful_interfaces,
        "failed_interfaces": total_interfaces - successful_interfaces,
        "results": results
    }

    print("\n========== NETAUTO BULK PERFORMANCE ==========")
    print(f"EXECUTION       : {execution_time:.2f}s")
    print(f"TOTAL ROUTE     : {time.perf_counter() - bulk_start:.2f}s")
    print("===============================================\n")

    return jsonify(response_data), 200


# =========================================================
# NETWORK OPERATIONS
# =========================================================

@app.route("/run", methods=["POST"])
def run_operation():

    request_start = time.perf_counter()

    data = request.get_json(silent=True)

    if not isinstance(data, dict):
        return jsonify({
            "success": False,
            "message": "Invalid request data."
        }), 400

    op = data.get("op")

    if not op:
        return jsonify({
            "success": False,
            "message": "No operation specified."
        }), 400

    # -----------------------------------------------------
    # LOAD DEVICE INVENTORY
    # -----------------------------------------------------

    try:
        inventory = crud.load_devices()

        valid_devices = {
            device["name"] for device in inventory
        }

    except Exception as error:
        return jsonify({
            "success": False,
            "message": f"Unable to load device inventory: {error}"
        }), 500


    # -----------------------------------------------------
    # BULK INTERFACE CONFIGURATION
    # -----------------------------------------------------

    if op == "bulk_interface_config":
        return run_bulk_interface_config(data, inventory)

    # -----------------------------------------------------
    # REQUEST VALIDATION
    # -----------------------------------------------------

    args = data.get("args", {})
    selected_devices = data.get("devices", [])

    if not isinstance(args, dict):
        return jsonify({
            "success": False,
            "message": "Operation arguments must be an object."
        }), 400

    if not isinstance(selected_devices, list) or not selected_devices:
        return jsonify({
            "success": False,
            "message": "Please select at least one device."
        }), 400

    invalid_devices = [
        device for device in selected_devices
        if device not in valid_devices
    ]

    if invalid_devices:
        return jsonify({
            "success": False,
            "message": "Invalid device selection.",
            "invalid_devices": invalid_devices
        }), 400

    # -----------------------------------------------------
    # OPERATION MAPPING
    # -----------------------------------------------------

    operations = {

        # CREATE
        "create_loopback": crud.create_loopback,
        "create_route": crud.create_static_route,
        "create_ospf_network": crud.create_ospf_network,

        # READ
        "read_interfaces": crud.read_interfaces,
        "read_routes": crud.read_routes,
        "backup": crud.backup_config,
        "read_ospf_status": crud.read_ospf_status,

        # UPDATE
        "update_desc": crud.update_description,
        "update_state": crud.update_interface_state,
        "update_ip": crud.update_interface_ip,
        "update_peer_link_state": crud.update_peer_link_state,

        # DELETE
        "delete_loopback": crud.delete_loopback,
        "delete_route": crud.delete_static_route,
        "delete_ospf_network": crud.delete_ospf_network

    }

    if op not in operations:
        return jsonify({
            "success": False,
            "message": f"Unsupported operation: {op}"
        }), 400

    operation_function = operations[op]

    # -----------------------------------------------------
    # REQUIRED FRONTEND ARGUMENTS
    # -----------------------------------------------------

    required_args = {

        "create_loopback": ["id", "ip"],
        "create_route": ["net", "hop"],
        "create_ospf_network": ["net", "area"],

        "update_desc": ["iface", "desc"],
        "update_state": ["iface", "state"],
        "update_ip": ["iface", "ip"],
        "update_peer_link_state": ["iface", "state"],

        "delete_loopback": ["id"],
        "delete_route": ["net", "hop"],
        "delete_ospf_network": ["net", "area"]

    }

    missing_args = [
        key for key in required_args.get(op, [])
        if key not in args
        or args[key] is None
        or str(args[key]).strip() == ""
    ]

    if missing_args:
        return jsonify({
            "success": False,
            "message": "Missing required arguments.",
            "missing_arguments": missing_args
        }), 400

    # -----------------------------------------------------
    # FRONTEND TO CRUD ARGUMENT TRANSLATION
    # -----------------------------------------------------

    argument_mapping = {

        "create_loopback": {
            "loopback_id": "id",
            "ip_address": "ip"
        },

        "create_route": {
            "network": "net",
            "next_hop": "hop"
        },

        "create_ospf_network": {
            "network": "net",
            "area": "area"
        },

        "update_desc": {
            "interface": "iface",
            "description": "desc"
        },

        "update_state": {
            "interface": "iface",
            "state": "state"
        },

        "update_ip": {
            "interface": "iface",
            "ip_address": "ip"
        },

        "update_peer_link_state": {
            "interface": "iface",
            "state": "state"
        },

        "delete_loopback": {
            "loopback_id": "id"
        },

        "delete_route": {
            "network": "net",
            "next_hop": "hop"
        },

        "delete_ospf_network": {
            "network": "net",
            "area": "area"
        }

    }

    crud_args = {
        crud_name: args[frontend_name]
        for crud_name, frontend_name
        in argument_mapping.get(op, {}).items()
    }

    # -----------------------------------------------------
    # EXECUTE OPERATION ON SELECTED DEVICES
    # -----------------------------------------------------

    def execute_device_operation(device):

        device_config = next(
            (
                item for item in inventory
                if item["name"] == device
            ),
            None
        )

        if device_config is None:
            return {
                "success": False,
                "device": device,
                "message": "Device configuration not found."
            }

        device_start = time.perf_counter()

        try:
            result = operation_function(
                device_config,
                **crud_args
            )

            device_time = time.perf_counter() - device_start

        
            if not isinstance(result, dict):
                result = {
                    "success": False,
                    "device": device,
                    "message": "Unexpected operation response."
                }

            result.setdefault("device", device)

            return result

        except Exception as error:

            device_time = time.perf_counter() - device_start

    

            return {
                "success": False,
                "device": device,
                "message": str(error)
            }

    # -----------------------------------------------------
    # CONCURRENT EXECUTION
    # -----------------------------------------------------

    max_workers = min(5, len(selected_devices))

    execution_start = time.perf_counter()

    with ThreadPoolExecutor(max_workers=max_workers) as executor:
        results = list(
            executor.map(
                execute_device_operation,
                selected_devices
            )
        )

    execution_time = time.perf_counter() - execution_start


    # -----------------------------------------------------
    # PREPARE RESPONSE
    # -----------------------------------------------------

    response_start = time.perf_counter()

    response = jsonify(results), 200

    response_time = time.perf_counter() - response_start
    total_time = time.perf_counter() - request_start

    return response


# =========================================================
# APPLICATION ENTRY POINT
# =========================================================

if __name__ == "__main__":

    app.run(
        host="127.0.0.1",
        port=5000,
        debug=False
    )
