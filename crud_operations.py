"""crud_operations.py - connection manager and CRUD functions for the website."""
import os
import re
import ipaddress
import warnings
from datetime import datetime

# Hide harmless Paramiko/cryptography warnings (must come before netmiko import)
warnings.filterwarnings("ignore")

import yaml
from netmiko import ConnectHandler
from netmiko.exceptions import NetmikoTimeoutException, NetmikoAuthenticationException

INVENTORY_FILE = "devices.yaml"
BACKUP_DIR = "backups"
ERROR_MARKERS = ("% Invalid", "% Incomplete", "% Ambiguous", "% Unknown")

# Interfaces that carry our SSH management traffic: never shut down or re-IP these
PROTECTED = {"fa0/0", "fastethernet0/0", "e0/0", "ethernet0/0", "e0/1", "ethernet0/1",
             "e0/2", "ethernet0/2", "gi0/0", "gigabitethernet0/0", "vlan1"}


# ---------------------------------------------------------------- inventory / connection

def load_inventory(path=INVENTORY_FILE):
    """Read the device list from the YAML file."""
    with open(path) as f:
        data = yaml.safe_load(f)
    return data["devices"]


def connect(device):
    """Open an SSH session. Returns (connection, error_message)."""
    params = dict(device)
    params.pop("name")  # ConnectHandler does not accept "name"
    try:
        return ConnectHandler(**params), None
    except NetmikoTimeoutException:
        return None, f"Timeout: cannot reach {params['host']}"
    except NetmikoAuthenticationException:
        return None, "Authentication failed (check username/password in devices.yaml)"
    except Exception as err:
        return None, str(err)


def result(device, ok, output):
    """Standard result format used by every function."""
    return {"device": device["name"], "ok": ok, "output": output}


# ---------------------------------------------------------------- input checks

def check_ip(value):
    try:
        return str(ipaddress.IPv4Address(value))
    except ValueError:
        raise ValueError(f"'{value}' is not a valid IPv4 address")


def check_mask(value):
    try:
        if "." not in value:
            raise ValueError
        ipaddress.IPv4Network(f"0.0.0.0/{value}")
        return value
    except ValueError:
        raise ValueError(f"'{value}' is not a valid subnet mask (example: 255.255.255.0)")


def check_number(value, low, high, label):
    if not (value.isascii() and value.isdigit() and low <= int(value) <= high):
        raise ValueError(f"{label} must be a number from {low} to {high}")
    return int(value)


def check_text(value, pattern, label):
    if not re.fullmatch(pattern, value):
        raise ValueError(f"{label} is empty or has invalid characters")
    return value


def check_interface(value):
    return check_text(value, r"[A-Za-z]+ ?\d+(/\d+)*(\.\d+)?", "Interface name")


def is_protected(interface):
    return re.sub(r"\s", "", interface).lower() in PROTECTED


# ---------------------------------------------------------------- READ (send_command)

def run_show(device, command):
    conn, error = connect(device)
    if conn is None:
        return result(device, False, error)
    try:
        output = conn.send_command(command)
    except Exception as err:
        return result(device, False, f"Command failed: {err}")
    finally:
        conn.disconnect()
    return result(device, True, output)


def show_interfaces(device):
    return run_show(device, "show ip interface brief")


def show_routes(device):
    return run_show(device, "show ip route")


def show_vlans(device):
    return run_show(device, "show vlan brief")


def backup_config(device):
    """Save the running-config to a timestamped .txt file."""
    res = run_show(device, "show running-config")
    if not res["ok"]:
        return res
    os.makedirs(BACKUP_DIR, exist_ok=True)
    stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    filename = os.path.join(BACKUP_DIR, f"{device['name']}_{stamp}.txt")
    with open(filename, "w") as f:
        f.write(res["output"])
    return result(device, True, f"Backup saved: {filename}")


# ---------------------------------------------------------------- CREATE / UPDATE / DELETE (send_config_set)

def config_change(device, commands, verify_command):
    """Send config, save it to startup-config, then run a show command to verify."""
    conn, error = connect(device)
    if conn is None:
        return result(device, False, error)
    try:
        sent = conn.send_config_set(commands)
        failed = any(marker in sent for marker in ERROR_MARKERS)
        saved = "Skipped (the device rejected a command)" if failed else conn.save_config()
        verification = conn.send_command(verify_command)
    except Exception as err:
        return result(device, False, f"Command failed: {err}")
    finally:
        conn.disconnect()
    output = (f"Device output:\n{sent}\n\n"
              f"Saved to startup-config:\n{saved}\n\n"
              f"Verification ({verify_command}):\n{verification}")
    return result(device, not failed, output)


# ----- CREATE

def create_loopback(device, number, ip, mask):
    n = check_number(number, 0, 2147483647, "Loopback number")
    ip, mask = check_ip(ip), check_mask(mask)
    return config_change(device, [f"interface Loopback{n}", f"ip address {ip} {mask}"],
                         "show ip interface brief")


def create_vlan(device, vlan_id, vlan_name):
    v = check_number(vlan_id, 2, 4094, "VLAN ID")
    name = check_text(vlan_name, r"[A-Za-z0-9_\-]{1,32}", "VLAN name")
    return config_change(device, [f"vlan {v}", f"name {name}"], "show vlan brief")


def create_route(device, network, mask, next_hop):
    network, mask, next_hop = check_ip(network), check_mask(mask), check_ip(next_hop)
    return config_change(device, [f"ip route {network} {mask} {next_hop}"],
                         "show running-config | include ip route")


def create_user(device, username, password):
    user = check_text(username, r"[A-Za-z0-9_\-]{1,32}", "Username")
    pw = check_text(password, r"[A-Za-z0-9!@#$%^&*_\-+=.]{4,64}", "Password")
    res = config_change(device, [f"username {user} privilege 15 secret {pw}"],
                        "show running-config | include username")
    res["output"] = res["output"].replace(pw, "******")  # never show the password
    return res


# ----- UPDATE

def update_description(device, interface, description):
    iface = check_interface(interface)
    desc = check_text(description, r"[A-Za-z0-9_.\- ]{1,60}", "Description")
    return config_change(device, [f"interface {iface}", f"description {desc}"],
                         f"show running-config interface {iface}")


def update_state(device, interface, state):
    iface = check_interface(interface)
    if state not in ("shutdown", "no shutdown"):
        raise ValueError("State must be shutdown or no shutdown")
    if state == "shutdown" and is_protected(iface):
        raise ValueError(f"{iface} carries the management connection; shutting it would cut SSH")
    return config_change(device, [f"interface {iface}", state], "show ip interface brief")


def update_ip(device, interface, ip, mask):
    iface = check_interface(interface)
    ip, mask = check_ip(ip), check_mask(mask)
    if is_protected(iface):
        raise ValueError(f"{iface} carries the management connection; changing its IP would cut SSH")
    return config_change(device, [f"interface {iface}", f"ip address {ip} {mask}"],
                         f"show running-config interface {iface}")


# ----- DELETE

def delete_loopback(device, number):
    n = check_number(number, 0, 2147483647, "Loopback number")
    return config_change(device, [f"no interface Loopback{n}"], "show ip interface brief")


def delete_vlan(device, vlan_id):
    v = check_number(vlan_id, 2, 1001, "VLAN ID")  # default VLANs 1 and 1002-1005 are protected
    return config_change(device, [f"no vlan {v}"], "show vlan brief")


def delete_route(device, network, mask, next_hop):
    network, mask, next_hop = check_ip(network), check_mask(mask), check_ip(next_hop)
    return config_change(device, [f"no ip route {network} {mask} {next_hop}"],
                         "show running-config | include ip route")


def delete_user(device, username):
    user = check_text(username, r"[A-Za-z0-9_\-]{1,32}", "Username")
    if user.lower() == "admin":
        raise ValueError("'admin' is the automation account; deleting it would lock the app out")
    return config_change(device, [f"no username {user}"],
                         "show running-config | include username")