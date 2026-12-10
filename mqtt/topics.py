# ============================================================
# BASE / DYNAMIC TOPICS
# ============================================================

VALVE_CONTROL = "aquapod/test/{}/valve/set"

DEVICE_STATUS = "aquapod/test/+/status"

# Wildcard subscriptions
WAST_WATER_ACK = "aquapod/test/+/ack"
WAST_WATER_STATUS = "aquapod/test/+/status"
WAST_WATER_ALERT = "aquapod/test/+/alert"
WAST_WATER_POWER = "aquapod/test/Controller001/power"
WAST_WATER_HEARTBEAT = "aquapod/test/+/heartbeat"
WAST_WATER_COMPLETION = "aquapod/test/+/completion/"


# ============================================================
# VALVE TOPICS
# ============================================================

MQTT_VALVE_SET_TOPIC = "aquapod/test/Valve_Device001/valve/set"
MQTT_VALVE_ACK_TOPIC = "aquapod/test/Controller001/ack"
MQTT_VALVE_STATUS_TOPIC = "aquapod/test/Controller001/status"


# ============================================================
# PUMP / MOTOR TOPICS
# ============================================================

MQTT_PUMP_SET_TOPIC = "aquapod/test/Pump_Device001/pump/set"
MQTT_PUMP_ACK_TOPIC = "aquapod/test/Controller001/ack"
MQTT_PUMP_STATUS_TOPIC = "aquapod/test/Controller001/status"
MQTT_PUMP_COMPLETION_ACK_TOPIC = "aquapod/test/Controller001/completion/ack"


# ============================================================
# FLOW SENSOR TOPICS
# ============================================================

MQTT_FLOW_SENSOR_SET_TOPIC = "aquapod/test/FlowSensor_Device001/flow-sensor/set"
MQTT_FLOW_SENSOR_ACK_TOPIC = "aquapod/test/Controller001/ack"


# ============================================================
# LEVEL SENSOR TOPICS
# ============================================================

MQTT_LEVEL_SENSOR_SET_TOPIC = "aquapod/test/LevelSensor_Device001/level-sensor/set"
MQTT_LEVEL_SENSOR_ACK_TOPIC = "aquapod/test/Controller001/ack"


# ============================================================
# COMMON / SHARED TOPICS
# ============================================================

MQTT_ASSET_SET_TOPIC = "aquapod/test/Controller001/asset/set"
MQTT_COMMAND_TOPIC = MQTT_ASSET_SET_TOPIC   

# ============================================================
# MQTT WORKER SUBSCRIPTIONS
# ============================================================

MQTT_SUBSCRIPTION_TOPICS = [
    WAST_WATER_ACK,              # aquapod/test/+/ack
    # WAST_WATER_STATUS,           # aquapod/test/+/status
    WAST_WATER_COMPLETION,   # aquapod/test/+/completion/ack
    WAST_WATER_HEARTBEAT,        # aquapod/test/+/heartbeat
    # WAST_WATER_ALERT,
    # WAST_WATER_POWER,
]