"""main.py - Flask web app for the Network Automation (CRUD) project."""
from concurrent.futures import ThreadPoolExecutor
from flask import Flask, render_template, request
import crud_operations as ops

app = Flask(__name__)

# action key -> (function, form fields it needs, label shown on the website)
ACTIONS = {
    "create_loopback":   (ops.create_loopback,   ["number", "ip", "mask"],              "Loopback interface"),
    "create_vlan":       (ops.create_vlan,       ["vlan_id", "vlan_name"],              "VLAN (switch)"),
    "create_route":      (ops.create_route,      ["network", "mask", "next_hop"],       "Static route"),
    "create_user":       (ops.create_user,       ["username", "password"],              "Admin user account"),
    "read_interfaces":   (ops.show_interfaces,   [],                                    "Interface status"),
    "read_routes":       (ops.show_routes,       [],                                    "Routing table"),
    "read_vlans":        (ops.show_vlans,        [],                                    "VLAN database"),
    "read_backup":       (ops.backup_config,     [],                                    "Backup running-config"),
    "update_description": (ops.update_description, ["interface", "description"],        "Interface description"),
    "update_state":      (ops.update_state,      ["interface", "state"],                "Interface shutdown / no shutdown"),
    "update_ip":         (ops.update_ip,         ["interface", "ip", "mask"],           "Interface IP address"),
    "delete_loopback":   (ops.delete_loopback,   ["number"],                            "Loopback interface"),
    "delete_vlan":       (ops.delete_vlan,       ["vlan_id"],                           "VLAN (switch)"),
    "delete_route":      (ops.delete_route,      ["network", "mask", "next_hop"],       "Static route"),
    "delete_user":       (ops.delete_user,       ["username"],                          "User account"),
}
CATEGORIES = ["create", "read", "update", "delete"]


def run_one(device, func, params):
    """Run one action on one device. Never lets an error crash the website."""
    try:
        return func(device, **params)
    except ValueError as err:
        return ops.result(device, False, f"Invalid input: {err}")
    except Exception as err:
        return ops.result(device, False, f"Unexpected error: {err}")


@app.route("/", methods=["GET", "POST"])
def index():
    devices = ops.load_inventory()
    selected = [d["name"] for d in devices]
    current = "read_interfaces"
    results, title, message = [], "", ""

    if request.method == "POST":
        current = request.form.get("action", current)
        selected = request.form.getlist("devices")
        chosen = [d for d in devices if d["name"] in selected]
        if current not in ACTIONS:
            message = "Unknown action."
        elif not chosen:
            message = "Select at least one device."
        else:
            func, fields, label = ACTIONS[current]
            params = {f: request.form.get(f, "").strip() for f in fields}
            title = f"{current.split('_')[0].title()}: {label}"
            # run on all selected devices at the same time
            with ThreadPoolExecutor(max_workers=len(chosen)) as pool:
                results = list(pool.map(lambda d: run_one(d, func, params), chosen))

    menu = {c: [(k, v[2]) for k, v in ACTIONS.items() if k.startswith(c + "_")] for c in CATEGORIES}
    fields_map = {k: v[1] for k, v in ACTIONS.items()}
    return render_template("index.html", devices=devices, selected=selected, current=current,
                           menu=menu, fields_map=fields_map, form=request.form,
                           results=results, title=title, message=message)


if __name__ == "__main__":
    app.run(debug=True)