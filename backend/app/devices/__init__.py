"""Device registry: the single place that lists which device types exist."""
from .base import DeviceDefinition, FieldDef
from .camera import CAMERA
from .encoder import ENCODER
from .photoelectric import PHOTOELECTRIC
from .plc import PLC
from .nas import NAS
from .network_switch import NETWORK_SWITCH
from .nvr import NVR
from .power_supply import POWER_SUPPLY
from .qr_scanner import QR_SCANNER

DEVICES: dict[str, DeviceDefinition] = {d.key: d for d in (CAMERA, ENCODER, PHOTOELECTRIC, PLC, QR_SCANNER, NVR, POWER_SUPPLY, NETWORK_SWITCH, NAS)}

# Every device with a brand list gets the same optional "Preferred brand" dropdown (services/brands.py).
for _device in DEVICES.values():
    if _device.brands and not any(f.name == "preferred_brand" for f in _device.fields):
        _device.fields.append(FieldDef(
            name="preferred_brand", label="Preferred brand", kind="select", options=list(_device.brands),
            has_required_toggle=False, help="Shown first and searched for; other brands still appear"))

# Shown in the dropdown but not selectable yet.
COMING_SOON: dict[str, str] = {}


class UnsupportedDevice(ValueError):
    pass


def get_device(key: str) -> DeviceDefinition:
    try:
        return DEVICES[key]
    except KeyError:
        raise UnsupportedDevice(f"Device type '{key}' is not supported yet") from None


def list_devices() -> list[dict]:
    """What the frontend dropdown needs."""
    live = [{"key": d.key, "label": d.label, "enabled": True} for d in DEVICES.values()]
    soon = [{"key": k, "label": v, "enabled": False} for k, v in COMING_SOON.items()]
    return live + soon
