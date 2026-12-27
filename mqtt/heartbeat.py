def controller_is_online(controller_id, heartbeat):
    """Controller006 requires an ALIVE heartbeat for manual control."""
    if heartbeat == "ALIVE":
        return True
    return heartbeat == "FAULT" and controller_id.strip().casefold() != "controller006"
