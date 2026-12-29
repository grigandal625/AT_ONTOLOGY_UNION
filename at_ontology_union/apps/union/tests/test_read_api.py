from django.test import TestCase
from rest_framework.test import APIClient

from at_ontology_union.apps.union.tests.helpers import auth_as
from at_ontology_union.apps.union.tests.helpers import create_test_models
from at_ontology_union.apps.union.tests.helpers import create_test_ontology

MODEL = "applied-test-model"


class ReadApiTests(TestCase):
    databases = {"default", "ontology"}

    def setUp(self):
        self.types = create_test_models()
        self.client = APIClient()
        self.public_applied, _, _ = create_test_ontology(
            "Public applied",
            self.types["applied"],
            vertices=[
                {
                    "name": "v1",
                    "label": "First",
                    "type": self.types["applied_course"],
                }
            ],
        )
        self.personal_applied, _, _ = create_test_ontology(
            "Personal applied",
            self.types["applied"],
            user_id=99,
            vertices=[
                {
                    "name": "v2",
                    "label": "Second",
                    "type": self.types["applied_course"],
                }
            ],
        )
        self.foreign_ontology, _, _ = create_test_ontology(
            "Foreign ontology",
            self.types["foreign"],
            vertices=[
                {
                    "name": "v3",
                    "label": "Third",
                    "type": self.types["foreign_type"],
                }
            ],
        )
        self.base_only, _, _ = create_test_ontology(
            "Base only ontology",
            self.types["base"],
            vertices=[
                {"name": "v4", "label": "Fourth", "type": self.types["base_node"]}
            ],
        )

    def test_models_and_type_options(self):
        response = self.client.get("/api/ontology-models/")
        assert response.status_code == 200
        models = response.json()
        assert {item["name"] for item in models} >= {
            "base-test-model",
            "applied-test-model",
            "foreign-test-model",
        }
        applied = next(item for item in models if item["name"] == MODEL)
        assert applied["id"] == str(self.types["applied"].id)
        response = self.client.get(
            f"/api/ontology-models/{self.types['applied'].id}/vertex-types/"
        )
        assert response.status_code == 200
        options = response.json()
        assert {
            (item["name"], item["model_name"]) for item in options
        } >= {
            ("Node", "base-test-model"),
            ("CourseElement", "applied-test-model"),
            ("Shared", "base-test-model"),
            ("Shared", "applied-test-model"),
        }
        response = self.client.get(
            f"/api/ontology-models/{self.types['applied'].id}/relationship-types/"
        )
        assert response.status_code == 200
        relationship_options = response.json()
        assert any(
            item["name"] == "SharedRel" and item["model_name"] == "base-test-model"
            for item in relationship_options
        )
        response = self.client.get(
            "/api/ontology-models/00000000-0000-0000-0000-000000000000/vertex-types/"
        )
        assert response.status_code == 404

    def test_ontologies_list_filtering_and_access(self):
        response = self.client.get(f"/api/ontologies/?models={MODEL}")
        assert response.status_code == 200
        data = response.json()
        public_names = {item["name"] for item in data["public"]}
        assert "Public applied" in public_names
        assert "Base only ontology" not in public_names
        assert "Foreign ontology" not in public_names
        assert "Personal applied" not in public_names
        item = next(
            item for item in data["public"] if item["name"] == "Public applied"
        )
        assert item["is_public"] is True
        assert any(imported["name"] == MODEL for imported in item["imports"])

        response = self.client.get("/api/ontologies/?scope=public")
        assert response.status_code == 200
        assert {item["name"] for item in response.json()["public"]} >= {
            "Public applied",
            "Foreign ontology",
            "Base only ontology",
        }
        assert response.json()["personal"] == []
        with auth_as(99):
            response = self.client.get(
                f"/api/ontologies/?models={MODEL}",
                HTTP_AUTHORIZATION="Token tok",
            )
        assert response.status_code == 200
        assert {item["name"] for item in response.json()["personal"]} == {
            "Personal applied"
        }
        response = self.client.get("/api/ontologies/?models=unknown-model")
        assert response.status_code == 400
        response = self.client.get("/api/ontologies/?scope=personal")
        assert response.status_code == 200
        assert response.json()["personal"] == []

    def test_ontology_detail_and_access(self):
        response = self.client.get(f"/api/ontologies/{self.public_applied.id}/")
        assert response.status_code == 200
        data = response.json()
        assert data["name"] == "Public applied"
        assert data["vertices_count"] == 1
        assert data["relationships_count"] == 0
        assert data["is_public"] is True
        assert (
            self.client.get(f"/api/ontologies/{self.personal_applied.id}/").status_code
            == 404
        )
        with auth_as(10):
            response = self.client.get(
                f"/api/ontologies/{self.personal_applied.id}/",
                HTTP_AUTHORIZATION="Token tok",
            )
        assert response.status_code == 404
        with auth_as(99):
            response = self.client.get(
                f"/api/ontologies/{self.personal_applied.id}/",
                HTTP_AUTHORIZATION="Token tok",
            )
        assert response.status_code == 200
        assert response.json()["is_public"] is False
        assert (
            self.client.get(
                "/api/ontologies/00000000-0000-0000-0000-000000000000/"
            ).status_code
            == 404
        )
