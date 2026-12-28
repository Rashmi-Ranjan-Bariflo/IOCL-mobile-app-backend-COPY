DOSING_CONTROLLERS = ("controller006", "controller007")


def controller_is_online(controller_id, heartbeat):
    """Dosing equipment requires an ALIVE heartbeat for manual control."""
    if heartbeat == "ALIVE":
        return True
    return heartbeat == "FAULT" and controller_id.strip().casefold() not in DOSING_CONTROLLERS
