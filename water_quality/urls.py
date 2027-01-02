from .device_api import CycleDetail, CycleList, LiveReading, ReadingHistory, RunReadings
from django.urls import path
from .views import (
    WaterQualityParameterListCreateView,
    WaterQualityParameterDetailView,
    WaterQualityReadingListCreateView,
    WaterQualityReadingDetailView,
)


urlpatterns = [
    path("<int:equipment_id>/cycles/", CycleList.as_view(), name="water-quality-cycles"),
    path("<int:equipment_id>/cycles/latest/", CycleDetail.as_view(), name="water-quality-latest-cycle"),
    path("<int:equipment_id>/cycles/<int:cycle_id>/", CycleDetail.as_view(), name="water-quality-cycle"),
    path("<int:equipment_id>/cycles/<int:cycle_id>/readings/", CycleDetail.as_view(), name="water-quality-cycle-readings"),
    path("<int:equipment_id>/run-readings/", RunReadings.as_view(), name="water-quality-run-readings"),
    path("<int:equipment_id>/live/", LiveReading.as_view()),
    path("<int:equipment_id>/history/", ReadingHistory.as_view()),
    # ======================================================
    # WATER QUALITY PARAMETERS
    # ======================================================
    path("parameters/",WaterQualityParameterListCreateView.as_view(),name="water-quality-parameter-list-create",),
    path("parameters/<int:pk>/",WaterQualityParameterDetailView.as_view(),name="water-quality-parameter-detail",),
    # ======================================================
    # WATER QUALITY READINGS
    # ======================================================
    path("readings/",WaterQualityReadingListCreateView.as_view(), name="water-quality-reading-list-create",),
    path("readings/<int:pk>/", WaterQualityReadingDetailView.as_view(), name="water-quality-reading-detail",),
]