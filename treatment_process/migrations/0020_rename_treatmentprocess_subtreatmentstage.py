from django.db import migrations


class Migration(migrations.Migration):
    dependencies = [
        ("equipment", "0009_remove_equipmentdevicestatusevent_equipment_and_more"),
        ("treatment_process", "0019_alter_stagebatch_status"),
    ]

    operations = [
        migrations.RenameModel(
            old_name="TreatmentProcess",
            new_name="SubTreatmentStage",
        ),
    ]
