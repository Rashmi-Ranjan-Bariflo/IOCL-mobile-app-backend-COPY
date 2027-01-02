from django.db import models

from sensors.models import Sensor

# ==========================================================
#                  WATER QUALITY PARAMETER
# ==========================================================


class WaterQualityParameter(models.Model):

    name = models.CharField(max_length=100, unique=True,)
    code = models.CharField(max_length=50, unique=True,)
    unit = models.CharField(max_length=30, blank=True, null=True,)
    description = models.TextField(blank=True,null=True,)
    min_value = models.DecimalField(max_digits=12,decimal_places=4,blank=True,null=True,)
    max_value = models.DecimalField(max_digits=12,decimal_places=4,blank=True,null=True,)
    is_active = models.BooleanField(default=True,)
    created_at = models.DateTimeField(auto_now_add=True,)
    updated_at = models.DateTimeField(auto_now=True,)

    class Meta:
        db_table = "water_quality_parameters"
        ordering = ["name"]

    def __str__(self):
        return f"{self.name} ({self.code})"


class WaterQualityCycle(models.Model):
    class Status(models.TextChoices):
        RUNNING = "RUNNING", "Running"
        COMPLETED = "COMPLETED", "Completed"
        INCOMPLETE = "INCOMPLETE", "Incomplete"

    stage = models.ForeignKey("treatment_process.TreatmentStage", on_delete=models.CASCADE)
    equipment = models.ForeignKey(
        "equipment.Equipment", on_delete=models.CASCADE, related_name="water_quality_cycles",
    )
    request_id = models.CharField(max_length=100, blank=True, null=True, db_index=True)
    start_tick = models.BigIntegerField(null=True, blank=True)
    started_at = models.DateTimeField()
    ended_at = models.DateTimeField(null=True, blank=True)
    status = models.CharField(max_length=12, choices=Status.choices, default=Status.RUNNING)

    def __str__(self):
        return f"Cycle #{self.pk}"

    class Meta:
        db_table = "water_quality_cycles"
        ordering = ["-started_at", "-pk"]
        indexes = [models.Index(fields=["equipment", "started_at"], name="wq_cycle_start_idx")]
        constraints = [
            models.UniqueConstraint(
                fields=["equipment"], condition=models.Q(status="RUNNING"),
                name="wq_one_running_cycle",
            ),
        ]


# ==========================================================
#                  WATER QUALITY READING
# ==========================================================


class WaterQualityReading(models.Model):

    SOURCE_CHOICES = [
        ("SENSOR", "Sensor"),
        ("LAB", "Laboratory"),
        ("MANUAL", "Manual"),
    ]

    STATUS_CHOICES = [
        ("NORMAL", "Normal"),
        ("WARNING", "Warning"),
        ("CRITICAL", "Critical"),
    ]

    parameter = models.ForeignKey(WaterQualityParameter,on_delete=models.CASCADE,related_name="readings",)
    sensor = models.ForeignKey(Sensor,on_delete=models.SET_NULL,null=True,blank=True,related_name="water_quality_readings",)
    equipment = models.ForeignKey(
        "equipment.Equipment", on_delete=models.SET_NULL, null=True, blank=True,
        related_name="water_quality_readings",
    )
    cycle = models.ForeignKey(
        WaterQualityCycle, on_delete=models.SET_NULL, null=True, blank=True, related_name="readings",
    )
    device_tick = models.BigIntegerField(null=True, blank=True)
    value = models.DecimalField(max_digits=12,decimal_places=4,)
    unit = models.CharField(max_length=30,)
    source = models.CharField(max_length=20,choices=SOURCE_CHOICES,default="SENSOR",)
    status = models.CharField(max_length=20,choices=STATUS_CHOICES,default="NORMAL",)
    recorded_at = models.DateTimeField()
    remarks = models.TextField(blank=True,null=True,)
    created_at = models.DateTimeField(auto_now_add=True,)
    updated_at = models.DateTimeField(auto_now=True,)

    class Meta:
        db_table = "water_quality_readings"
        constraints = [
            models.UniqueConstraint(
                fields=["cycle", "device_tick", "parameter"], name="wq_unique_cycle_measurement",
            ),
        ]
        ordering = ["-recorded_at"]

        indexes = [
            models.Index(fields=["equipment", "recorded_at"], name="wq_equipment_date_idx"),
            models.Index(
                fields=["parameter", "recorded_at"],
                name="wq_param_date_idx",
            ),
            models.Index(
                fields=["sensor", "recorded_at"],
                name="wq_sensor_date_idx",
            ),
        ]

    def __str__(self):
        return f"{self.parameter.name} - {self.value} {self.unit}"
