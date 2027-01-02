DOSING_CONTROLLERS = ("controller006", "controller007")


def controller_is_online(controller_id, heartbeat):
    """Dosing equipment requires an ALIVE heartbeat for manual control."""
    if heartbeat == "ALIVE":
        return True
    return heartbeat == "FAULT" and controller_id.strip().casefold() not in DOSING_CONTROLLERS


SENSING_HEARTBEAT_KEY = "water_quality:controller009:heartbeat"
SENSING_HEARTBEAT_TTL = 15


def store_sensing_heartbeat(data, state, received_at):
    from django.core.cache import cache

    cache.set(SENSING_HEARTBEAT_KEY, {
        "heartbeat": state,
        "system_ready": data.get("system_ready"),
        "fault_active": data.get("fault_active"),
        "received_at": received_at,
    }, timeout=SENSING_HEARTBEAT_TTL)


def sensing_heartbeat():
    from django.core.cache import cache
    from django.utils import timezone

    report = cache.get(SENSING_HEARTBEAT_KEY)
    if not report:
        return {}
    age = (timezone.now() - report["received_at"]).total_seconds()
    return report if 0 <= age < SENSING_HEARTBEAT_TTL else {}


def sensing_ready(report):
    return (
        report.get("heartbeat") == "ALIVE"
        and report.get("system_ready") is True
        and report.get("fault_active") is False
    )
