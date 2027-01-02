from django.contrib import admin
from django.db.models import Count
from django.urls import reverse
from django.utils.html import format_html

from .models import (
    WaterQualityCycle,
    WaterQualityParameter,
    WaterQualityReading,
)

# ==========================================================
#                WATER QUALITY PARAMETER
# ==========================================================


@admin.register(WaterQualityParameter)
class WaterQualityParameterAdmin(admin.ModelAdmin):

    list_display = (
        "id",
        "name",
        "code",
        "unit",
        "min_value",
        "max_value",
        "is_active",
        "created_at",
        "updated_at",
    )

    list_display_links = (
        "id",
        "name",
    )

    search_fields = (
        "name",
        "code",
    )

    list_filter = ("is_active",)

    ordering = ("name",)

    readonly_fields = (
        "created_at",
        "updated_at",
    )


@admin.register(WaterQualityCycle)
class WaterQualityCycleAdmin(admin.ModelAdmin):
    list_display = (
        "id", "equipment_code", "controller", "status", "started_at", "ended_at",
        "samples", "view_readings",
    )
    list_filter = ("status", "started_at", "equipment__code")
    search_fields = ("id__exact", "equipment__id__exact", "equipment__code",
                     "equipment__name", "stage__controller_id", "request_id")
    ordering = ("-started_at", "-pk")
    readonly_fields = ("id", "equipment_code", "controller", "samples", "view_readings")

    def get_queryset(self, request):
        return super().get_queryset(request).select_related("equipment", "stage").annotate(
            sample_count=Count("readings__recorded_at", distinct=True)
        )

    @admin.display(description="Equipment", ordering="equipment__code")
    def equipment_code(self, obj):
        return obj.equipment.code

    @admin.display(ordering="stage__controller_id")
    def controller(self, obj):
        return obj.stage.controller_id

    @admin.display(ordering="sample_count")
    def samples(self, obj):
        return obj.sample_count

    @admin.display(description="Measurements")
    def view_readings(self, obj):
        url = reverse("admin:water_quality_waterqualityreading_changelist")
        return format_html('<a href="{}?cycle__id__exact={}">View readings</a>', url, obj.pk)

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False

    def has_delete_permission(self, request, obj=None):
        return False


# ==========================================================
#                WATER QUALITY READING
# ==========================================================


@admin.register(WaterQualityReading)
class WaterQualityReadingAdmin(admin.ModelAdmin):

    list_select_related = ("parameter", "sensor", "equipment", "cycle")

    @admin.display(description="Cycle ID", ordering="cycle_id")
    def cycle_link(self, obj):
        if not obj.cycle_id:
            return None
        url = reverse("admin:water_quality_waterqualitycycle_change", args=[obj.cycle_id])
        return format_html('<a href="{}">#{}</a>', url, obj.cycle_id)

    @admin.display(description="Equipment", ordering="equipment__code")
    def equipment_code(self, obj):
        return obj.equipment.code if obj.equipment_id else None

    @admin.display(description="Sensor ID")
    def display_sensor_id(self, obj):
        if obj.sensor_id is not None:
            return obj.sensor_id
        if obj.source == "SENSOR" and obj.equipment_id:
            return f"{obj.equipment_id} ({obj.equipment.code})"
        return None

    list_display = (
        "id",
        "cycle_link",
        "equipment_code",
        "parameter",
        "display_sensor_id",
        "value",
        "unit",
        "source",
        "status",
        "recorded_at",
        "created_at",
    )

    list_display_links = (
        "id",
        "parameter",
    )

    search_fields = (
        "cycle__id__exact",
        "sensor__id__exact",
        "equipment__id__exact",
        "equipment__code",
        "parameter__name",
        "parameter__code",
        "sensor__name",
        "sensor__code",
    )

    list_filter = (
        "source",
        "status",
        "recorded_at",
    )

    ordering = ("-recorded_at",)

    readonly_fields = (
        "cycle",
        "device_tick",
        "created_at",
        "updated_at",
    )

    autocomplete_fields = (
        "parameter",
        "sensor",
    )
