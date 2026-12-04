import yaml
from netmiko import ConnectHandler
from netmiko.exceptions import NetmikoTimeoutException, NetmikoAuthenticationException

# Read the inventory from the YAML file
with open("devices.yaml") as f:
    data = yaml.safe_load(f)

device = dict(data["devices"][0])   # first device = R1
name = device.pop("name")           # ConnectHandler does not accept "name"

try:
    conn = ConnectHandler(**device)
    print(f"Connected to {name}")
    print(conn.send_command("show ip interface brief"))
    conn.disconnect()
except NetmikoTimeoutException:
    print(f"Timeout: cannot reach {name}")
except NetmikoAuthenticationException:
    print(f"Login failed on {name}")