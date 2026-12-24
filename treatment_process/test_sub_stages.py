from rest_framework.test import APITestCase

from equipment.models import Equipment, EquipmentType
from users.models import User
from .models import TreatmentStage, SubTreatmentStage


class SubStageTests(APITestCase):
    def setUp(self):
        self.user = User.objects.create(email="owner@example.com")
        self.client.force_authenticate(self.user)
        self.stage = TreatmentStage.objects.create(
            user=self.user, name="Treatment", stage_type="TREATMENT", sequence=1
        )
        self.pump = Equipment.objects.create(
            user=self.user, name="Pump", code="P1",
            equipment_type=EquipmentType.objects.create(name="Pump"),
        )
        self.url = "/treatment-process/sub-treatment-stages/"
        self.data = {"name": "Fill", "stage": self.stage.pk, "sequence": 1}

    def test_nested_equipment_and_existing_response(self):
        response = self.client.post(
            self.url, {**self.data, "equipments": [self.pump.pk]}, format="json"
        )
        self.assertEqual(response.status_code, 201, response.data)
        self.assertNotIn("equipments", response.data["data"])
        self.assertNotIn("duration_seconds", response.data["data"])
        self.assertNotIn("target_volume_liters", response.data["data"])
        stage = self.client.get("/treatment-process/stages/").data["data"][0]
        self.assertEqual(stage["process_count"], 1)
        self.assertEqual(stage["equipments"], [])
        children = stage["sub_treatment_stages"]
        self.assertEqual(children[0]["equipments"], [
            {"id": self.pump.pk, "name": "Pump", "code": "P1"}
        ])
        detail = self.client.get(f"/treatment-process/stages/{self.stage.pk}/equipments/")
        self.assertEqual(detail.data["data"]["stage"]["sub_treatment_stages"], children)

    def test_attach_to_existing_and_check_owner(self):
        result = self.client.post("/treatment-process/processes/", self.data, format="json")
        self.assertEqual(result.status_code, 201, result.data)
        sub = SubTreatmentStage.objects.get()
        url = f"{self.url}{sub.pk}/equipments/"
        data = {"equipments": [self.pump.pk]}
        for _ in range(2):
            self.assertEqual(self.client.post(url, data, format="json").status_code, 200)
        self.assertEqual(sub.equipments.count(), 1)
        other = User.objects.create(email="other@example.com")
        self.pump.user = other
        self.pump.save()
        self.assertEqual(self.client.post(url, data, format="json").status_code, 400)
        self.client.force_authenticate(other)
        self.assertEqual(self.client.post(url, data, format="json").status_code, 404)
