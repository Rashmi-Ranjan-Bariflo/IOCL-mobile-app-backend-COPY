import logging

from .redis_bus import redis_bus
from .topics import ASSET_CONTROL

logger = logging.getLogger(__name__)


class MQTTPublisher:
    def __init__(self, mqtt_client):
        self.client = mqtt_client

    def publish(self, topic, payload, qos=1, retain=False):
        try:
            # A fault can arrive after the API enqueues a manual command.
            if topic.casefold() == ASSET_CONTROL.format("controller006").casefold():
                if redis_bus.client.get("iocl:controller:heartbeat:controller006") != "ALIVE":
                    raise ConnectionError("Controller006 requires an ALIVE heartbeat.")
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
