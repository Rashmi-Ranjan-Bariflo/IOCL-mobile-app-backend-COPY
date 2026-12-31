# ============================================================
# BASE / DYNAMIC TOPICS
# ============================================================

MQTT_BASE_TOPIC = "aquapod/test"
MQTT_CONTROLLER_ID = "Controller001"
ASSET_CONTROL = "aquapod/test/{}/asset/set"
VALVE_CONTROL = ASSET_CONTROL
DEVICE_STATUS = "aquapod/test/+/status"

# ============================================================
# WILDCARD SUBSCRIPTION TOPICS
# ============================================================

WAST_WATER_ACK = "aquapod/test/+/ack"
WAST_WATER_STATUS = "aquapod/test/+/status"
WAST_WATER_ALERT = "aquapod/test/+/alert"
WAST_WATER_COMPLETION = "aquapod/test/+/completion"
WAST_WATER_HEARTBEAT = "aquapod/test/+/heartbeat"
WAST_WATER_POWER = "aquapod/test/Controller001/power"

# ============================================================
# COMMON / SHARED CONTROLLER TOPICS
# ============================================================

MQTT_ASSET_SET_TOPIC = f"{MQTT_BASE_TOPIC}/{MQTT_CONTROLLER_ID}/asset/set"
MQTT_COMMAND_TOPIC = MQTT_ASSET_SET_TOPIC
MQTT_ACK_TOPIC = f"{MQTT_BASE_TOPIC}/{MQTT_CONTROLLER_ID}/ack"
MQTT_STATUS_TOPIC = f"{MQTT_BASE_TOPIC}/{MQTT_CONTROLLER_ID}/status"
MQTT_ALERT_TOPIC = f"{MQTT_BASE_TOPIC}/{MQTT_CONTROLLER_ID}/alert"
MQTT_COMPLETION_TOPIC = f"{MQTT_BASE_TOPIC}/{MQTT_CONTROLLER_ID}/completion"
MQTT_HEARTBEAT_TOPIC = f"{MQTT_BASE_TOPIC}/{MQTT_CONTROLLER_ID}/heartbeat"

# ============================================================
# VALVE TOPICS
# ============================================================

MQTT_VALVE_SET_TOPIC = MQTT_ASSET_SET_TOPIC
MQTT_VALVE_ACK_TOPIC = MQTT_ACK_TOPIC
MQTT_VALVE_STATUS_TOPIC = MQTT_STATUS_TOPIC

# ============================================================
# PUMP / MOTOR TOPICS
# ============================================================

MQTT_PUMP_SET_TOPIC = MQTT_ASSET_SET_TOPIC
MQTT_PUMP_ACK_TOPIC = MQTT_ACK_TOPIC
MQTT_PUMP_STATUS_TOPIC = MQTT_STATUS_TOPIC
MQTT_PUMP_COMPLETION_ACK_TOPIC = MQTT_COMPLETION_TOPIC

# ============================================================
# FLOW SENSOR TOPICS
# ============================================================

MQTT_FLOW_SENSOR_SET_TOPIC = MQTT_ASSET_SET_TOPIC
MQTT_FLOW_SENSOR_ACK_TOPIC = MQTT_ACK_TOPIC
MQTT_FLOW_SENSOR_STATUS_TOPIC = MQTT_STATUS_TOPIC

# ============================================================
# LEVEL SENSOR TOPICS
# ============================================================

MQTT_LEVEL_SENSOR_SET_TOPIC = MQTT_ASSET_SET_TOPIC
MQTT_LEVEL_SENSOR_ACK_TOPIC = MQTT_ACK_TOPIC
MQTT_LEVEL_SENSOR_STATUS_TOPIC = MQTT_STATUS_TOPIC

# ============================================================
# HEARTBEAT CONFIGURATION
# ============================================================

HEARTBEAT_INTERVAL_MS = 5000
HEARTBEAT_INTERVAL_SECONDS = 5
CONTROLLER_HEARTBEAT_TIMEOUT_SECONDS = 30

# ============================================================
# MQTT WORKER SUBSCRIPTIONS
# ============================================================

MQTT_SUBSCRIPTION_TOPICS = [
    "aquapod/test/Controller009/data",
    WAST_WATER_ACK,
    WAST_WATER_STATUS,
    WAST_WATER_ALERT,
    WAST_WATER_COMPLETION,
    WAST_WATER_HEARTBEAT,
]

SILENT_STATUS_CONTROLLERS = frozenset({"controller002"})


def is_print_suppressed_topic(topic):
    """Return True when status console printing is disabled for this topic."""
    parts = [part.casefold() for part in str(topic or "").strip("/").split("/") if part]
    return (
        len(parts) >= 2
        and parts[-1] == "status"
        and parts[-2] in SILENT_STATUS_CONTROLLERS
    )
