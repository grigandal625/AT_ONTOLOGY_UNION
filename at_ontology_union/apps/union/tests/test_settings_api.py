from asgiref.sync import async_to_sync
from django.test import TestCase
from rest_framework.test import APIClient

from at_ontology.apps.ontology_model.models import VertexTypePropertyDefinition
from at_ontology_union.apps.union import service
from at_ontology_union.apps.union.tests.helpers import auth_as
from at_ontology_union.apps.union.tests.helpers import create_test_models

BASE_URL = "/api/model-settings/"
MODEL = "applied-test-model"


class ModelSettingsApiTests(TestCase):
    databases = {"default", "ontology"}

    def setUp(self):
        self.types = create_test_models()
        self.prop_title = VertexTypePropertyDefinition.objects.create(
            name="title", label="Title", vertex_type=self.types["applied_course"]
        )
        self.client = APIClient()

    def _payload(self, **overrides):
        data = {
            "ontology_model_name": MODEL,
            "vertex_type_ids": [str(self.types["applied_course"].id)],
            "relationship_type_ids": [str(self.types["applied_link"].id)],
            "hierarchy_relationship_type_id": str(
                self.types["applied_hierarchy"].id
            ),
        }
        data.update(overrides)
        return data

    def test_anonymous_can_read_defaults_effective_and_list(self):
        response = self.client.get(BASE_URL)
        assert response.status_code == 200
        assert response.json() == []

        response = self.client.get(f"{BASE_URL}defaults/?ontology_model_name={MODEL}")
        assert response.status_code == 200
        data = response.json()
        assert data["ontology_model_name"] == MODEL
        assert str(self.types["applied_course"].id) in data["vertex_type_ids"]
        assert data["hierarchy_relationship_type_id"] is None

        response = self.client.get(f"{BASE_URL}effective/?ontology_model_name={MODEL}")
        assert response.status_code == 200
        effective = response.json()
        assert effective["mode"] == "flat"
        assert str(self.types["applied_course"].id) in effective["vertex_type_ids"]
        assert effective["vertex_types"]

        response = self.client.get(f"{BASE_URL}defaults/")
        assert response.status_code == 400

        response = self.client.get(
            f"/api/ontology-models/{self.types['applied'].id}/vertex-types/"
            f"{self.types['applied_course'].id}/properties/"
        )
        assert response.status_code == 200
        assert [item["name"] for item in response.json()] == ["title"]
        response = self.client.get(
            f"/api/ontology-models/{self.types['applied'].id}/vertex-types/"
            "00000000-0000-0000-0000-000000000000/properties/"
        )
        assert response.status_code == 404

    def test_create_requires_superuser_and_returns_resolved_types(self):
        response = self.client.post(BASE_URL, self._payload(), format="json")
        assert response.status_code == 401
        with auth_as(10, is_superuser=False):
            response = self.client.post(
                BASE_URL,
                self._payload(),
                format="json",
                HTTP_AUTHORIZATION="Token tok",
            )
        assert response.status_code == 403
        with auth_as(1, is_superuser=True):
            response = self.client.post(
                BASE_URL,
                self._payload(),
                format="json",
                HTTP_AUTHORIZATION="Token tok",
            )
        assert response.status_code == 201, response.content
        data = response.json()
        assert data["ontology_model_name"] == MODEL
        assert data["vertex_type_ids"] == [str(self.types["applied_course"].id)]
        assert data["relationship_types"][0]["id"] == str(
            self.types["applied_link"].id
        )
        assert data["vertex_types"][0]["name"] == "CourseElement"

        response = self.client.get(f"{BASE_URL}effective/?ontology_model_name={MODEL}")
        assert response.status_code == 200
        effective = response.json()
        assert effective["mode"] == "hierarchy"
        assert set(effective["effective_relationship_type_ids"]) == {
            str(self.types["applied_link"].id),
            str(self.types["applied_hierarchy"].id),
        }

        stored_response = self.client.get(BASE_URL)
        assert stored_response.status_code == 200
        assert len(stored_response.json()) == 1
        detail_url = f"{BASE_URL}{data['id']}/"
        detail = self.client.get(detail_url)
        assert detail.status_code == 200
        assert detail.json()["id"] == data["id"]

    def test_patch_delete_permissions_validation_and_duplicate(self):
        with auth_as(1, is_superuser=True):
            created = self.client.post(
                BASE_URL,
                self._payload(),
                format="json",
                HTTP_AUTHORIZATION="Token tok",
            ).json()
            duplicate = self.client.post(
                BASE_URL,
                self._payload(),
                format="json",
                HTTP_AUTHORIZATION="Token tok",
            )
            invalid = self.client.post(
                BASE_URL,
                self._payload(ontology_model_name="missing-model"),
                format="json",
                HTTP_AUTHORIZATION="Token tok",
            )
            detail_url = f"{BASE_URL}{created['id']}/"
            updated = self.client.patch(
                detail_url,
                {"relationship_type_ids": []},
                format="json",
                HTTP_AUTHORIZATION="Token tok",
            )
            deleted = self.client.delete(detail_url, HTTP_AUTHORIZATION="Token tok")
        assert duplicate.status_code == 409
        assert invalid.status_code == 400
        assert updated.status_code == 200
        assert updated.json()["relationship_type_ids"] == []
        assert deleted.status_code == 204

        with auth_as(10, is_superuser=False):
            response = self.client.post(
                BASE_URL,
                self._payload(ontology_model_name="base-test-model"),
                format="json",
                HTTP_AUTHORIZATION="Token tok",
            )
        assert response.status_code == 403
        assert (
            self.client.get(f"{BASE_URL}00000000-0000-0000-0000-000000000000/").status_code
            == 404
        )
