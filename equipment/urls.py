from django.urls import path
from .views import (
    AssetDetailsByIdAPIView,
    CoagulantDosingMotorOffView,
    CoagulantDosingMotorOnView,
    CompressorDisableView,
    CompressorEnableView,
    CompressorOffView,
    CompressorOnView,
    EquipmentManualExecutionByEquipmentView,
    EquipmentTypeListCreateView,
    EquipmentTypeDetailView,
    EquipmentListCreateView,
    EquipmentDetailView,
    FlowSensorOffView,
    FlowSensorOnView,
    LevelSensorDisableView,
    LevelSensorEnableView,
    LevelSensorOffView,
    LevelSensorOnView,
    MergeManualDurationView,
    StageSensorListView,
    StepperMotorOffView,
    StepperMotorOnView,
    ValveDisableView,
    ValveEnableView,
    ValveOnView,
    ValveOffView,
    MotorOnView,
    MotorOffView,
    AssetCategoryCardsAPIView,AssetDetailsListAPIView, AssetOverviewAPIView, MixingMotorOffAPIView, MixingMotorOnAPIView
)

urlpatterns = [
    # ======================================================
    #                  EQUIPMENT TYPES
    # ======================================================
    path("types/", EquipmentTypeListCreateView.as_view(),),
    path("types/<int:pk>/", EquipmentTypeDetailView.as_view(),),
    # ======================================================
    #                     EQUIPMENT
    # ====================================================== 
    path("", EquipmentListCreateView.as_view(),),
    path("<int:pk>/",EquipmentDetailView.as_view(),),
    # Valve
    path("valve/<int:equipment_id>/on/", ValveOnView.as_view(),),
    path("valve/<int:equipment_id>/off/", ValveOffView.as_view(),),

    path("valve/<int:equipment_id>/enable/", ValveEnableView.as_view(), name="valve-enable",),
    path("valve/<int:equipment_id>/disable/", ValveDisableView.as_view(), name="valve-disable",),
    # Motor
    path("pump/<int:equipment_id>/on/", MotorOnView.as_view(),),
    path("pump/<int:equipment_id>/off/", MotorOffView.as_view(),),
    # Compressor
    path("compressor/<int:equipment_id>/on/", CompressorOnView.as_view(), name="compressor-on",),
    path("compressor/<int:equipment_id>/off/", CompressorOffView.as_view(), name="compressor-off",),
    path("compressor/<int:equipment_id>/enable/", CompressorEnableView.as_view(), name="compressor-enable",),
    path("compressor/<int:equipment_id>/disable/", CompressorDisableView.as_view(), name="compressor-disable",),
    # Stepper Motor
    path("stepper-motor/<int:equipment_id>/on/", StepperMotorOnView.as_view(), name="stepper-motor-on",),
    path("stepper-motor/<int:equipment_id>/off/", StepperMotorOffView.as_view(), name="stepper-motor-off",),

    path("motor/on/",MixingMotorOnAPIView.as_view(),name="motor-on"),
    path("motor/off/",MixingMotorOffAPIView.as_view(),name="motor-off"),

    path("stage/<int:stage_id>/sensors/", StageSensorListView.as_view(),),

    path("manual-logs/<int:equipment_id>/", EquipmentManualExecutionByEquipmentView.as_view()),
    # Merge manual duration for all equipment of a stage
    path("stages/<int:stage_id>/merge-duration/", MergeManualDurationView.as_view(),),

    path("motor/<int:equipment_id>/on/", CoagulantDosingMotorOnView.as_view(),),
    path("motor/<int:equipment_id>/off/", CoagulantDosingMotorOffView.as_view(),),
     
    path("flow-sensor/<int:equipment_id>/on/",FlowSensorOnView.as_view(),name="flow-sensor-on",),
    path("flow-sensor/<int:equipment_id>/off/",FlowSensorOffView.as_view(),name="flow-sensor-off",),
    path("level-sensor/<int:equipment_id>/on/",LevelSensorOnView.as_view(),name="level-sensor-on",),
    path("level-sensor/<int:equipment_id>/off/",LevelSensorOffView.as_view(),name="level-sensor-off",),
    path("level-sensor/<int:equipment_id>/enable/",LevelSensorEnableView.as_view(),name="level-sensor-enable",),
    path("level-sensor/<int:equipment_id>/disable/",LevelSensorDisableView.as_view(),name="level-sensor-disable",),

    # ===================== Web ===========================
    path("assets/category-cards/",AssetCategoryCardsAPIView.as_view(),name="asset-category-cards"),
    path("assets/detail/",AssetDetailsListAPIView.as_view(),name="asset-details-list"),
    path("assets/detail/<int:pk>/", AssetDetailsByIdAPIView.as_view(), name="asset-details-by-id",),
    path("assets/overview/",AssetOverviewAPIView.as_view(),name="asset-overview"),
]

