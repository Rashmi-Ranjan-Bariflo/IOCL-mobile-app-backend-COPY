
import json
import logging
import os
import socket
import sys
import threading
import uuid

from dataclasses import dataclass
from datetime import datetime
from itertools import cycle

import paho.mqtt.client as mqtt

from django.conf import settings
from django.utils import timezone

from .topics import is_print_suppressed_topic


logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class ReceivedMessage:
    original: object
    received_at: datetime

    def __getattr__(self, name):
        return getattr(self.original, name)


class MQTTClient:

    def __init__(self):

        base_client_id = str(getattr(settings, "MQTT_CLIENT_ID", "") or "AQUAPOD_DJANGO").strip()
        # Keep the unique suffix even when the configured prefix is long.
        prefix = f"{base_client_id}-{socket.gethostname()}-{os.getpid()}"
        unique_client_id = f"{prefix[:51]}-{uuid.uuid4().hex[:12]}"

        self.client = mqtt.Client(
            client_id=unique_client_id,
            callback_api_version=mqtt.CallbackAPIVersion.VERSION2,
            protocol=mqtt.MQTTv311,
            clean_session=True,
        )

        self.client.username_pw_set(
            settings.MQTT_USER,
            settings.MQTT_PASSWORD,
        )

        self.client.on_connect = self._on_connect
        self.client.on_disconnect = self._on_disconnect
        self.client.on_message = self._on_message
        self.client.on_subscribe = self._on_subscribe

        self.client.reconnect_delay_set(
            min_delay=1,
            max_delay=30,
        )

        self._loop_started = False
        self._subscriptions = {}
        self._requested = {}
        self._pending = {}

        self._message_callback = None

        self._lock = threading.RLock()
        self._lifecycle_lock = threading.Lock()
        self._print_lock = threading.Lock()
        self._message_colors = cycle((96, 93, 92, 95, 94))

    # =====================================================
    #               FORMAT MQTT PAYLOAD
    # =====================================================

    @staticmethod
    def _format_payload(payload):

        if isinstance(payload, (bytes, bytearray)):
            payload = payload.decode(
                "utf-8",
                errors="backslashreplace",
            )

        if not isinstance(payload, str):
            payload = str(payload)

        try:
            parsed_payload = json.loads(payload)

            return json.dumps(
                parsed_payload,
                separators=(",", ":"),
                ensure_ascii=False,
            )

        except (ValueError, TypeError):
            return payload

    # =====================================================
    #               PRINT MQTT MESSAGE
    # =====================================================

    def _print_message(
        self,
        direction,
        topic,
        payload,
        timestamp,
        qos=None,
        retain=False,
        mid=None,
        dup=None,
    ):
        if is_print_suppressed_topic(topic):
            return

        try:

            topic_type = topic.rsplit("/", 1)[-1].upper()
            formatted_payload = self._format_payload(payload)
            if direction == "MESSAGE RECEIVED":
                output = f"Received: {topic}\nPayload: {formatted_payload}"
                color = {"HEARTBEAT": 96, "ACK": 93}.get(topic_type)
                if (
                    color and sys.stdout.isatty()
                    and not os.getenv("NO_COLOR") and os.getenv("TERM") != "dumb"
                ):
                    output = f"\033[{color}m{output}\033[0m"
                with self._print_lock:
                    print(output, end="\n\n", flush=True)
                return

            server_time = timezone.localtime(
                timestamp
            ).isoformat(timespec="milliseconds")

            lines = [
                "",
                "=" * 80,
                f"MQTT {direction}",
                "=" * 80,
                f"Message Type : {topic_type}",
                f"Server Time  : {server_time}",
                f"UTC Time     : {timestamp.isoformat()}",
                f"Topic        : {topic}",
                f"QoS          : {qos}",
                f"Retained     : {retain}",
                f"Message ID   : {mid}",
                f"Duplicate    : {dup}",
                "-" * 80,
                "PAYLOAD:",
                "",
                formatted_payload,
                "",
                "=" * 80,
                "",
                "",
            ]

            with self._print_lock:
                output = "\n".join(lines)
                if sys.stdout.isatty() and not os.getenv("NO_COLOR") and os.getenv("TERM") != "dumb":
                    color = 91 if topic_type == "HEARTBEAT" else next(self._message_colors)
                    output = f"\033[{color}m{output}\033[0m"
                print(output, flush=True)

        except Exception:
            logger.exception(
                "Failed to print MQTT message: %s",
                topic,
            )

    # =====================================================
    #               CONNECT MQTT
    # =====================================================

    def connect(self):

        with self._lifecycle_lock:

            if self._loop_started:
                return

            rc = self.client.connect(
                settings.MQTT_BROKER,
                settings.MQTT_PORT,
                keepalive=60,
            )

            if rc != mqtt.MQTT_ERR_SUCCESS:
                raise ConnectionError(
                    f"MQTT connect failed: {rc}"
                )

            try:

                rc = self.client.loop_start()

                if rc != mqtt.MQTT_ERR_SUCCESS:
                    raise RuntimeError(
                        f"MQTT loop failed: {rc}"
                    )

                self._loop_started = True

            except Exception:

                self.client.disconnect()
                raise

    # =====================================================
    #               DISCONNECT MQTT
    # =====================================================

    def disconnect(self):

        with self._lifecycle_lock:

            if not self._loop_started:
                return

            try:

                self.client.disconnect()

            finally:

                # Never hold the callback lock while
                # joining the network thread.

                self.client.loop_stop()

                self._loop_started = False

                with self._lock:

                    self._requested.clear()
                    self._pending.clear()

    # =====================================================
    #               PUBLISH MQTT MESSAGE
    # =====================================================

    def publish(
        self,
        topic,
        payload,
        qos=1,
        retain=False,
    ):

        if (
            not isinstance(topic, str)
            or not topic.strip()
            or "+" in topic
            or "#" in topic
        ):
            raise ValueError("Invalid publish topic")

        if not isinstance(
            payload,
            (str, bytes, bytearray),
        ):
            raise TypeError("Invalid MQTT payload type")

        if qos not in (0, 1, 2):
            raise ValueError("Invalid QoS")

        if retain and topic.endswith("/set"):
            raise ValueError(
                "Retained equipment commands are prohibited"
            )

        if not self.is_connected:
            raise ConnectionError(
                "MQTT broker is not connected"
            )

        publish_requested_at = timezone.now()

        result = self.client.publish(
            topic,
            payload,
            qos=qos,
            retain=retain,
        )

        if result.rc != mqtt.MQTT_ERR_SUCCESS:
            raise RuntimeError(
                f"MQTT publish failed: {result.rc}"
            )

        # Print every outgoing MQTT command.

        self._print_message(
            direction="PUBLISH QUEUED",
            topic=topic,
            payload=payload,
            timestamp=publish_requested_at,
            qos=qos,
            retain=retain,
            mid=result.mid,
        )

        return result

    # =====================================================
    #               SUBSCRIBE MQTT TOPIC
    # =====================================================

    def subscribe(self, topic, qos=1):

        if (
            not isinstance(topic, str)
            or not topic.strip()
        ):
            raise ValueError(
                "Invalid subscription topic"
            )

        if qos not in (0, 1, 2):
            raise ValueError("Invalid QoS")

        with self._lock:

            self._subscriptions[topic] = qos

            if not self.is_connected:
                return None

            return self._subscribe_locked(
                topic,
                qos,
            )

    def _subscribe_locked(self, topic, qos):

        previous = self._requested.get(topic)

        if previous and previous[0] == qos:
            return previous[1]

        rc, mid = self.client.subscribe(
            topic,
            qos,
        )

        if rc != mqtt.MQTT_ERR_SUCCESS:
            raise RuntimeError(
                f"MQTT subscribe failed: {topic}: {rc}"
            )

        self._requested[topic] = (qos, mid)
        self._pending[mid] = topic

        logger.info(
            "MQTT SUBSCRIBE REQUESTED | Topic: %s | MID: %s",
            topic,
            mid,
        )

        return mid

    # =====================================================
    #               SET MESSAGE CALLBACK
    # =====================================================

    def set_message_callback(self, callback):

        if not callable(callback):
            raise TypeError(
                "Message callback must be callable"
            )

        with self._lock:
            self._message_callback = callback

    # =====================================================
    #               MQTT CONNECTION CALLBACK
    # =====================================================

    def _on_connect(
        self,
        client,
        userdata,
        flags,
        reason_code,
        properties,
    ):

        if reason_code != 0:

            logger.error(
                "MQTT CONNECTION REJECTED: %s",
                reason_code,
            )

            return

        with self._lock:

            self._requested.clear()
            self._pending.clear()

            for topic, qos in self._subscriptions.items():

                try:

                    self._subscribe_locked(
                        topic,
                        qos,
                    )

                except Exception:

                    logger.exception(
                        "MQTT subscription failed: %s",
                        topic,
                    )

        logger.info(
            "MQTT CONNECTED SUCCESSFULLY"
        )

    # =====================================================
    #               SUBSCRIPTION ACK CALLBACK
    # =====================================================

    def _on_subscribe(
        self,
        client,
        userdata,
        mid,
        reason_code_list,
        properties,
    ):

        with self._lock:

            topic = self._pending.pop(
                mid,
                None,
            )

            if not reason_code_list or any(
                code.is_failure
                for code in reason_code_list
            ):

                if (
                    topic
                    and self._requested.get(
                        topic,
                        (None, None),
                    )[1] == mid
                ):

                    self._requested.pop(
                        topic,
                        None,
                    )

                logger.error(
                    "MQTT SUBSCRIPTION REJECTED | "
                    "Topic: %s | MID: %s",
                    topic,
                    mid,
                )

                return

        logger.info(
            "MQTT SUBSCRIPTION ACKNOWLEDGED | "
            "Topic: %s | MID: %s",
            topic,
            mid,
        )

    # =====================================================
    #               DISCONNECT CALLBACK
    # =====================================================

    def _on_disconnect(
        self,
        client,
        userdata,
        disconnect_flags,
        reason_code,
        properties,
    ):

        with self._lock:

            self._requested.clear()
            self._pending.clear()

        logger.info(
            "MQTT DISCONNECTED | Reason: %s",
            reason_code,
        )

    # =====================================================
    #               RECEIVE ALL MQTT MESSAGES
    # =====================================================

    def _on_message(
        self,
        client,
        userdata,
        message,
    ):

        # Capture Django server receipt time immediately.
        # Do not depend on firmware RTC for this timestamp.

        received_at = timezone.now()

        # Print every incoming message before validation.
        # Includes ACK, STATUS, HEARTBEAT, COMPLETION,
        # ALERT and retained messages.

        self._print_message(
            direction="MESSAGE RECEIVED",
            topic=message.topic,
            payload=message.payload,
            timestamp=received_at,
            qos=message.qos,
            retain=message.retain,
            mid=message.mid,
            dup=message.dup,
        )

        # Preserve existing retained-message protection.

        if (
            message.retain
            and message.topic.rsplit(
                "/", 1
            )[-1].lower() in {
                "ack",
                "status",
                "completion",
                "heartbeat",
                "power",
                "set",
            }
        ):

            logger.warning(
                "Retained control message ignored: %s",
                message.topic,
            )

            return

        # Preserve strict UTF-8 validation.

        try:

            message.payload.decode(
                "utf-8",
                errors="strict",
            )

        except UnicodeDecodeError:

            logger.warning(
                "Invalid MQTT UTF-8: %s",
                message.topic,
            )

            return

        with self._lock:
            callback = self._message_callback

        if callback is not None:

            try:

                callback(
                    ReceivedMessage(
                        message,
                        received_at,
                    )
                )

            except Exception:

                logger.exception(
                    "MQTT message handler failed"
                )

    # =====================================================
    #               CONNECTION PROPERTIES
    # =====================================================

    @property
    def is_connected(self):

        return self.client.is_connected()

    @property
    def subscriptions_ready(self):
        with self._lock:
            return (
                self.is_connected
                and not self._pending
                and self._requested.keys() == self._subscriptions.keys()
            )

    @property
    def is_loop_running(self):

        return self._loop_started
