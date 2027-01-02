from water_quality.device_api import SensorCommand
from django.urls import path
from .views import (
    EquipmentStatusAPIView,
    VerifyPumpFaultView,
    FlocculationDosingInletPumpEnableAPIView,
    FlocculationDosingInletPumpOnAPIView,
    FlocculationDosingInletPumpOffAPIView,
    FlocculationDosingInletPumpDisableAPIView,
    FlocculationDosingOutletPumpEnableAPIView,
    FlocculationDosingOutletPumpOnAPIView,
    FlocculationDosingOutletPumpOffAPIView,
    FlocculationDosingOutletPumpDisableAPIView,
    FlocculationDosingCompressorEnableAPIView,
    FlocculationDosingCompressorOnAPIView,
    FlocculationDosingCompressorOffAPIView,
    FlocculationDosingCompressorDisableAPIView,
    FlocculationDosingStepperEnableAPIView,
    FlocculationDosingStepperOnAPIView,
    FlocculationDosingStepperOffAPIView,
    FlocculationDosingStepperDisableAPIView,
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
    path("sensor/<int:equipment_id>/on/", SensorCommand.as_view(command="ON")),
    path("pump/config/<int:config_id>/fault/<int:event_id>/verify/",VerifyPumpFaultView.as_view(), name="verify-pump-fault"),
    path("stage/<int:stage_id>/<int:equipment_id>/status/",EquipmentStatusAPIView.as_view(),),
    path("<int:equipment_id>/status/", EquipmentStatusAPIView.as_view(),),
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

    path("valve/<int:equipment_id>/enable/", ValveEnableView.as_view(),),
    path("valve/<int:equipment_id>/disable/", ValveDisableView.as_view(),),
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

    # Flocculation Dosing (Controller006)
    path("flocculation-dosing/inletpump/<int:equipment_id>/enable/", FlocculationDosingInletPumpEnableAPIView.as_view(controller_id="Controller006"), name="flocculation-dosing-inletpump-enable"),
    path("flocculation-dosing/inletpump/<int:equipment_id>/on/", FlocculationDosingInletPumpOnAPIView.as_view(controller_id="Controller006"), name="flocculation-dosing-inletpump-on"),
    path("flocculation-dosing/inletpump/<int:equipment_id>/off/", FlocculationDosingInletPumpOffAPIView.as_view(controller_id="Controller006"), name="flocculation-dosing-inletpump-off"),
    path("flocculation-dosing/inletpump/<int:equipment_id>/disable/", FlocculationDosingInletPumpDisableAPIView.as_view(controller_id="Controller006"), name="flocculation-dosing-inletpump-disable"),
    path("flocculation-dosing/outletpump/<int:equipment_id>/enable/", FlocculationDosingOutletPumpEnableAPIView.as_view(controller_id="Controller006"), name="flocculation-dosing-outletpump-enable"),
    path("flocculation-dosing/outletpump/<int:equipment_id>/on/", FlocculationDosingOutletPumpOnAPIView.as_view(controller_id="Controller006"), name="flocculation-dosing-outletpump-on"),
    path("flocculation-dosing/outletpump/<int:equipment_id>/off/", FlocculationDosingOutletPumpOffAPIView.as_view(controller_id="Controller006"), name="flocculation-dosing-outletpump-off"),
    path("flocculation-dosing/outletpump/<int:equipment_id>/disable/", FlocculationDosingOutletPumpDisableAPIView.as_view(controller_id="Controller006"), name="flocculation-dosing-outletpump-disable"),
    path("flocculation-dosing/compressor/<int:equipment_id>/enable/", FlocculationDosingCompressorEnableAPIView.as_view(controller_id="Controller006"), name="flocculation-dosing-compressor-enable"),
    path("flocculation-dosing/compressor/<int:equipment_id>/on/", FlocculationDosingCompressorOnAPIView.as_view(controller_id="Controller006"), name="flocculation-dosing-compressor-on"),
    path("flocculation-dosing/compressor/<int:equipment_id>/off/", FlocculationDosingCompressorOffAPIView.as_view(controller_id="Controller006"), name="flocculation-dosing-compressor-off"),
    path("flocculation-dosing/compressor/<int:equipment_id>/disable/", FlocculationDosingCompressorDisableAPIView.as_view(controller_id="Controller006"), name="flocculation-dosing-compressor-disable"),
    path("flocculation-dosing/stepper/<int:equipment_id>/enable/", FlocculationDosingStepperEnableAPIView.as_view(controller_id="Controller006"), name="flocculation-dosing-stepper-enable"),
    path("flocculation-dosing/stepper/<int:equipment_id>/on/", FlocculationDosingStepperOnAPIView.as_view(controller_id="Controller006"), name="flocculation-dosing-stepper-on"),
    path("flocculation-dosing/stepper/<int:equipment_id>/off/", FlocculationDosingStepperOffAPIView.as_view(controller_id="Controller006"), name="flocculation-dosing-stepper-off"),
    path("flocculation-dosing/stepper/<int:equipment_id>/disable/", FlocculationDosingStepperDisableAPIView.as_view(controller_id="Controller006"), name="flocculation-dosing-stepper-disable"),

    # Coagulation Dosing (Controller007)
    path("coagulation-dosing/inletpump/<int:equipment_id>/enable/", FlocculationDosingInletPumpEnableAPIView.as_view(controller_id="Controller007"), name="coagulation-dosing-inletpump-enable"),
    path("coagulation-dosing/inletpump/<int:equipment_id>/on/", FlocculationDosingInletPumpOnAPIView.as_view(controller_id="Controller007"), name="coagulation-dosing-inletpump-on"),
    path("coagulation-dosing/inletpump/<int:equipment_id>/off/", FlocculationDosingInletPumpOffAPIView.as_view(controller_id="Controller007"), name="coagulation-dosing-inletpump-off"),
    path("coagulation-dosing/inletpump/<int:equipment_id>/disable/", FlocculationDosingInletPumpDisableAPIView.as_view(controller_id="Controller007"), name="coagulation-dosing-inletpump-disable"),
    path("coagulation-dosing/outletpump/<int:equipment_id>/enable/", FlocculationDosingOutletPumpEnableAPIView.as_view(controller_id="Controller007"), name="coagulation-dosing-outletpump-enable"),
    path("coagulation-dosing/outletpump/<int:equipment_id>/on/", FlocculationDosingOutletPumpOnAPIView.as_view(controller_id="Controller007"), name="coagulation-dosing-outletpump-on"),
    path("coagulation-dosing/outletpump/<int:equipment_id>/off/", FlocculationDosingOutletPumpOffAPIView.as_view(controller_id="Controller007"), name="coagulation-dosing-outletpump-off"),
    path("coagulation-dosing/outletpump/<int:equipment_id>/disable/", FlocculationDosingOutletPumpDisableAPIView.as_view(controller_id="Controller007"), name="coagulation-dosing-outletpump-disable"),
    path("coagulation-dosing/compressor/<int:equipment_id>/enable/", FlocculationDosingCompressorEnableAPIView.as_view(controller_id="Controller007"), name="coagulation-dosing-compressor-enable"),
    path("coagulation-dosing/compressor/<int:equipment_id>/on/", FlocculationDosingCompressorOnAPIView.as_view(controller_id="Controller007"), name="coagulation-dosing-compressor-on"),
    path("coagulation-dosing/compressor/<int:equipment_id>/off/", FlocculationDosingCompressorOffAPIView.as_view(controller_id="Controller007"), name="coagulation-dosing-compressor-off"),
    path("coagulation-dosing/compressor/<int:equipment_id>/disable/", FlocculationDosingCompressorDisableAPIView.as_view(controller_id="Controller007"), name="coagulation-dosing-compressor-disable"),
    path("coagulation-dosing/stepper/<int:equipment_id>/enable/", FlocculationDosingStepperEnableAPIView.as_view(controller_id="Controller007"), name="coagulation-dosing-stepper-enable"),
    path("coagulation-dosing/stepper/<int:equipment_id>/on/", FlocculationDosingStepperOnAPIView.as_view(controller_id="Controller007"), name="coagulation-dosing-stepper-on"),
    path("coagulation-dosing/stepper/<int:equipment_id>/off/", FlocculationDosingStepperOffAPIView.as_view(controller_id="Controller007"), name="coagulation-dosing-stepper-off"),
    path("coagulation-dosing/stepper/<int:equipment_id>/disable/", FlocculationDosingStepperDisableAPIView.as_view(controller_id="Controller007"), name="coagulation-dosing-stepper-disable"),

    # Controller009 sensing stage

    # Waste Water Inlet Pump
    path("sensing/waste-water-inlet-pump/<int:equipment_id>/enable/", SensorCommand.as_view(asset="waste-water-inlet-pump", command="ENABLE"), name="sensing-waste-water-inlet-pump-enable"),
    path("sensing/waste-water-inlet-pump/<int:equipment_id>/on/", SensorCommand.as_view(asset="waste-water-inlet-pump", command="ON"), name="sensing-waste-water-inlet-pump-on"),
    path("sensing/waste-water-inlet-pump/<int:equipment_id>/disable/", SensorCommand.as_view(asset="waste-water-inlet-pump", command="DISABLE"), name="sensing-waste-water-inlet-pump-disable"),

    # Outlet Pump
    path("sensing/outlet-pump/<int:equipment_id>/enable/", SensorCommand.as_view(asset="outlet-pump", command="ENABLE"), name="sensing-outlet-pump-enable"),
    path("sensing/outlet-pump/<int:equipment_id>/on/", SensorCommand.as_view(asset="outlet-pump", command="ON"), name="sensing-outlet-pump-on"),
    path("sensing/outlet-pump/<int:equipment_id>/disable/", SensorCommand.as_view(asset="outlet-pump", command="DISABLE"), name="sensing-outlet-pump-disable"),

    # Treated Water Inlet Pump
    path("sensing/treated-water-inlet-pump/<int:equipment_id>/enable/", SensorCommand.as_view(asset="treated-water-inlet-pump", command="ENABLE"), name="sensing-treated-water-inlet-pump-enable"),
    path("sensing/treated-water-inlet-pump/<int:equipment_id>/on/", SensorCommand.as_view(asset="treated-water-inlet-pump", command="ON"), name="sensing-treated-water-inlet-pump-on"),
    path("sensing/treated-water-inlet-pump/<int:equipment_id>/disable/", SensorCommand.as_view(asset="treated-water-inlet-pump", command="DISABLE"), name="sensing-treated-water-inlet-pump-disable"),

    # Level Sensor
    path("sensing/level-sensor/<int:equipment_id>/enable/", SensorCommand.as_view(asset="level-sensor", command="ENABLE"), name="sensing-level-sensor-enable"),
    path("sensing/level-sensor/<int:equipment_id>/disable/", SensorCommand.as_view(asset="level-sensor", command="DISABLE"), name="sensing-level-sensor-disable"),

    # Water Quality Sensor
    path("sensing/water-quality-sensor/<int:equipment_id>/enable/", SensorCommand.as_view(asset="water-quality-sensor", command="ENABLE"), name="sensing-water-quality-sensor-enable"),
    path("sensing/water-quality-sensor/<int:equipment_id>/on/", SensorCommand.as_view(asset="water-quality-sensor", command="ON"), name="sensing-water-quality-sensor-on"),
    path("sensing/water-quality-sensor/<int:equipment_id>/disable/", SensorCommand.as_view(asset="water-quality-sensor", command="DISABLE"), name="sensing-water-quality-sensor-disable"),
]
