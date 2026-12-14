"""Hotkey handling shared by the arming prompt and the farm."""

import errno

from evdev import ecodes as E

# These composite devices expose F8/F10-capable keyboard interfaces as well
# as their normal gamepad or mouse interfaces. Only skip the keyboard part.
AUXILIARY_USB = {
    (0x2DC8, 0x310B),  # 8BitDo Ultimate 2 Wireless
    (0x2DC8, 0x6013),  # 8BitDo Ultimate 2 receiver
    (0x373B, 0x1278),  # Compx wireless mouse receiver
}


def auxiliary(info):
    return info.bustype == E.BUS_USB and (info.vendor, info.product) in AUXILIARY_USB


def pressed(keyboards, code, pending=()):
    """Discard stale evdev handles only when another keyboard can still stop us."""
    for dev in tuple(keyboards):
        try:
            if dev in pending and any(
                event.type == E.EV_KEY and event.code == code and event.value
                for event in dev.read()
            ):
                return True
            if code in dev.active_keys():
                return True
        except (OSError, SystemError) as exc:
            # Some versions of evdev wrap an ioctl failure in SystemError.
            cause = exc if isinstance(exc, OSError) else exc.__cause__ or exc.__context__
            if not isinstance(cause, OSError) or cause.errno != errno.ENODEV:
                raise
            keyboards.remove(dev)
            if not keyboards:
                raise RuntimeError(
                    "Last F10 keyboard disconnected. Reconnect it before restarting."
                ) from exc
            print(f"Keyboard disconnected ({dev.name}). Checking remaining keyboards.", flush=True)
    return False
