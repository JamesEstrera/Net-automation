
# NetAuto — Network Operations Automation

**Course:** Networking 2  
**Project:** Automated Network (CRUD)  
**Environment:** Ubuntu (WSL), Python, Flask, Netmiko, Containerlab, and FRRouting (FRR)

---

## 1. Project Overview

NetAuto is a Python-based network automation application designed to manage and monitor network devices through a web-based dashboard.

It uses Flask to handle dashboard requests and Netmiko to establish SSH connections to network devices. Device connection details are stored in an external YAML inventory.

The system implements Create, Read, Update, and Delete (CRUD) operations across three virtual network devices: R1, R2, and SW1.

Containerlab is used as the virtual network environment and was approved by the professor as an alternative to EVE-NG.

## 2. What Is Network Automation?

Network automation is the use of software and programming to perform network administration tasks automatically instead of manually configuring each device.

It allows network engineers to configure devices, retrieve information, monitor network conditions, and perform repetitive tasks more efficiently.

NetAuto uses Python and Netmiko to communicate with network devices through SSH.

## 3. Why Do We Automate Networks?

Network automation is important because it helps:

- Save time by reducing repetitive manual tasks.
- Improve efficiency when managing multiple devices.
- Reduce human errors during configuration.
- Apply configurations consistently.
- Simplify network monitoring and management.
- Verify configuration changes automatically.

## 4. System Functionalities

### Create
Creates new network configurations:
- Create Loopback interfaces.
- Create static routes.
- Configure OSPF.

### Read
Retrieves network information:
- Monitor interface status.
- Retrieve routing information.
- Display running configurations.
- Generate configuration backups.

### Update
Modifies existing network configurations:
- Update interface descriptions.
- Change interface IP addresses.
- Enable or disable interfaces.

### Delete
Removes existing network configurations:
- Delete Loopback interfaces.
- Delete static routes.
- Remove OSPF configuration.

## 5. System Features

- Web-based dashboard using Flask.
- YAML-based device inventory.
- SSH communication using Netmiko.
- Automated CRUD operations.
- Interface monitoring using FRR and Docker/Linux information.
- Configuration backup.
- Automatic configuration saving using `write memory`.
- Post-operation verification.
- Error handling for connection and authentication failures.

## 6. Network Topology

NetAuto uses Containerlab to create a virtual network environment consisting of three FRRouting containers.

| Device | Role | Management IP |
|---|---|---|
| R1 | Router | 172.20.20.2 |
| R2 | Router | 172.20.20.3 |
| SW1 | Switch in the lab topology | 172.20.20.4 |

### 6.1 Device Connections

| Device A | Interface | Device B | Interface |
|---|---|---|---|
| R1 | eth1 | SW1 | eth1 |
| R2 | eth1 | SW1 | eth2 |
| R1 | eth2 | R2 | eth2 |

### 6.2 Network Topology Diagram

**Figure 1. NetAuto Containerlab Network Topology**

Insert the provided network topology screenshot here.

The diagram illustrates the three virtual devices and their Ethernet connections. R1 and R2 are connected to SW1, while an additional direct connection exists between R1 and R2.

## 7. System Architecture

The application follows this workflow:

1. The user selects an operation from the NetAuto dashboard.
2. Flask processes the request.
3. The CRUD module reads device information from `devices.yaml`.
4. Netmiko establishes an SSH connection.
5. The application executes the requested network commands.
6. Configuration changes trigger the configuration-save routine.
7. The application verifies the result and displays the response.

### Main Project Components

- `app.py` — Flask application and dashboard routes.
- `crud_operation.py` — Network automation and CRUD functions.
- `devices.yaml` — Device inventory.
- `netauto-lab.clab.yml` — Containerlab topology configuration.
- `templates/` — HTML dashboard templates.
- `static/` — CSS and JavaScript files.
- `backups/` — Generated configuration backup files.

## 8. Technologies Used

| Technology | Purpose |
|---|---|
| Python | Main programming language |
| Flask | Web application framework |
| Netmiko | SSH network automation |
| PyYAML | Reads device inventory |
| Containerlab | Virtual network environment |
| FRRouting | Routing and network configuration |
| Docker | Runs network containers |
| Ubuntu on WSL | Development environment |
| HTML, CSS, JavaScript | Dashboard interface |

## 9. Technical Report

### 9.1 Development Environment

The project was developed using Ubuntu through Windows Subsystem for Linux (WSL). Python dependencies were installed inside a virtual environment named `netauto-env`.

Containerlab was used to create and manage the three FRR containers. The professor approved Containerlab as an alternative to EVE-NG.

### 9.2 Challenges Encountered and Solutions

**Ubuntu and WSL**

Challenge: Setting up the Linux development environment and Python dependencies on Windows.

Solution: Used Ubuntu through WSL and created a separate Python virtual environment.

**Containerlab Setup**

Challenge: The original project instructions specified EVE-NG.

Solution: Used Containerlab as an alternative after receiving the professor's approval.

**Netmiko and FRR Compatibility**

Challenge: Some Cisco-specific commands did not work with the FRR environment.

Solution: Changed the Netmiko device type to `linux` and used commands supported by the FRR environment.

**SSH Prompt and Cleanup Delay**

Challenge: The application experienced an approximately 60-second delay during SSH disconnection.

Solution: Adjusted the SSH cleanup process to close the SSH channel and client directly instead of using the standard Netmiko disconnect sequence that caused the delay. A tested Delete request then completed in approximately 3.81 seconds.

**Interface Monitoring**

Challenge: FRR output alone did not provide all the Linux interface-state information required by the dashboard.

Solution: Combined FRR interface information with Docker/Linux interface data.

**FRR Configuration Saving**

Challenge: The `write memory` command displayed a warning about a missing `/etc/frr/vtysh.conf` file.

Solution: The observed output subsequently reported that the integrated configuration was saved to `/etc/frr/frr.conf` and displayed `[OK]`. The warning remains something to investigate separately.

### 9.3 Sample Console Output — Delete Operation

The following is an observed sample from deleting Loopback88 on R1:

```text
✓ R1 — Operation completed successfully.

configure terminal
r1(config)# no interface Loopback88
r1(config)# end

--- SAVE CONFIGURATION ---
Note: this version of vtysh never writes vtysh.conf
% Can't open configuration file /etc/frr/vtysh.conf due to 'No such file or directory'.
Configuration file[/etc/frr/frr.conf] processing failure: 11
Building Configuration...
Integrated configuration saved to /etc/frr/frr.conf
[OK]
```

The running configuration was retrieved afterward. Loopback88 was no longer present, confirming that the deletion was reflected in the displayed configuration.

### 9.4 Interface Monitoring Performance

An observed monitoring result:

```text
connection: 0.30s
interface_brief: 0.09s
running_config: 0.09s
docker_interfaces: 0.24s
processing: 0.00s
TOTAL: 0.72s
```

Other observed device results were approximately 0.72–0.78 seconds per device. These are sample measurements and may vary between runs.

### 9.5 Configuration Persistence and Verification

Create, Update, and Delete operations trigger the application's configuration-save routine using `write memory`.

After a configuration change, the application executes verification commands or checks the running configuration to confirm the requested change.

Configuration saving and verification are separate checks. Persistence after a container restart should also be tested.

## 10. Testing and Demonstration

The following features should be demonstrated during the final presentation:

- Successful connection to R1, R2, and SW1.
- Create a network configuration.
- Read interface and routing information.
- Generate a configuration backup.
- Update an existing configuration.
- Delete a network configuration.
- Show automatic configuration saving.
- Verify changes after each operation.
- Demonstrate operations across at least two devices simultaneously, as required by the assignment.

## 11. Conclusion

NetAuto demonstrates how Python-based network automation can simplify network management through a centralized web dashboard.

By combining Flask, Netmiko, YAML, Containerlab, and FRRouting, the system provides automated CRUD operations, interface monitoring, configuration backup, and post-operation verification.

The project also provides practical experience in network automation, SSH communication, virtual network environments, and network troubleshooting.
