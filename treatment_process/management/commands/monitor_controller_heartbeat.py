
import logging
import time
import redis

from django.core.management.base import BaseCommand
from django.db import close_old_connections
from django.db.models import Q

from treatment_process.models import TreatmentStage,StageEquipmentConfig
from mqtt.redis_bus import redis_bus
from mqtt.heartbeat import controller_is_online


logger = logging.getLogger(__name__)

CHECK_INTERVAL = 2


class Command(BaseCommand):

    help = "Monitor controller heartbeat and update online/offline status."

    def handle(self, *args, **options):

        self.stdout.write(
            self.style.SUCCESS(
                "Controller heartbeat watchdog started."
            )
        )

        while True:

            try:
                close_old_connections()

                # 1. Get active treatment stages with controller IDs
                stages = list(
                    TreatmentStage.objects.filter(
                        is_active=True,
                    ).exclude(
                        Q(controller_id__isnull=True)
                        | Q(controller_id="")
                    ).values(
                        "id",
                        "controller_id",
                        "controller_status",
                    )
                )

                if not stages:
                    time.sleep(CHECK_INTERVAL)
                    continue

                # 2. Generate Redis heartbeat keys
                keys = [
                    f"iocl:controller:heartbeat:{str(stage['controller_id']).casefold()}"
                    for stage in stages
                ]

                # 3. Fetch all heartbeat keys in one Redis request
                heartbeat_results = redis_bus.client.mget(keys)

                online_ids = []
                alive_online_ids = []
                offline_ids = []

                # 4. Compare Redis heartbeat with database status
                for stage, heartbeat_value in zip(
                    stages,
                    heartbeat_results,
                ):

                    if controller_is_online(stage["controller_id"], heartbeat_value):

                        if stage["controller_status"] != "ONLINE":
                            online_ids.append(stage["id"])
                        if heartbeat_value == "ALIVE":
                            alive_online_ids.append(stage["id"])

                    else:

                        if stage["controller_status"] != "OFFLINE":
                            offline_ids.append(stage["id"])

                # 5. Mark controllers ONLINE
                if online_ids:

                    TreatmentStage.objects.filter(
                        id__in=online_ids,
                        controller_status="OFFLINE",
                    ).update(
                        controller_status="ONLINE"
                    )

                    logger.info(
                        "Controllers marked ONLINE: %s",
                        online_ids,
                    )

                if alive_online_ids:
                    activated_configs = StageEquipmentConfig.objects.filter(
                        stage_id__in=alive_online_ids,
                        is_active=True,
                        status="INACTIVE",
                    ).update(status="ACTIVE")
                    if activated_configs:
                        logger.info(
                            "Activated configurations for ALIVE controllers: %s",
                            activated_configs,
                        )

                # 6. Mark controllers OFFLINE
                if offline_ids:

                    # Mark stages OFFLINE
                    TreatmentStage.objects.filter(
                        id__in=offline_ids,
                        controller_status="ONLINE",
                    ).update(
                        controller_status="OFFLINE"
                    )

                    # Deactivate ACTIVE equipment configurations
                    updated_configs = StageEquipmentConfig.objects.filter(
                        stage_id__in=offline_ids,
                        is_active=True,
                        status="ACTIVE",
                    ).update(
                        status="INACTIVE"
                    )

                    logger.warning(
                        "Controllers marked OFFLINE: %s | Deactivated Configurations: %s",
                        offline_ids,
                        updated_configs,
                    )

            except redis.RedisError:

                # Redis failure must not mark controllers OFFLINE.
                logger.exception(
                    "Redis unavailable. Skipping heartbeat check."
                )

            except Exception:

                logger.exception(
                    "Heartbeat watchdog encountered an error."
                )

            finally:
                close_old_connections()

            time.sleep(CHECK_INTERVAL)
