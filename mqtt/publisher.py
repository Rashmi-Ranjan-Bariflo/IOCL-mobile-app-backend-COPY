import logging

from .heartbeat import DOSING_CONTROLLERS
from .redis_bus import redis_bus
from .topics import ASSET_CONTROL

logger = logging.getLogger(__name__)


class MQTTPublisher:
    def __init__(self, mqtt_client):
        self.client = mqtt_client

    def publish(self, topic, payload, qos=1, retain=False):
        try:
            # A fault can arrive after the API enqueues a manual command.
            for controller in DOSING_CONTROLLERS:
                if topic.casefold() == ASSET_CONTROL.format(controller):
                    key = f"iocl:controller:heartbeat:{controller}"
                    if redis_bus.client.get(key) != "ALIVE":
                        raise ConnectionError(f"{controller} requires an ALIVE heartbeat.")
            return self.client.publish(
                topic=topic,
                payload=payload,
                qos=qos,
                retain=retain,
            )

        except Exception:
            logger.exception(
                "Failed to publish MQTT message to topic: %s",
                topic,
            )
            raise
