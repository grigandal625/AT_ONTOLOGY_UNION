from unittest.mock import patch

from asgiref.sync import async_to_sync
from django.test import TestCase
from rest_framework.test import APIClient

from at_ontology.apps.ontology_model.models import (
    RelationshipTypePropertyDefinition,
)
from at_ontology.apps.ontology_model.models import VertexTypePropertyDefinition
from at_ontology_union.apps.union import service
from at_ontology_union.apps.union.tests.helpers import auth_as
from at_ontology_union.apps.union.tests.helpers import create_test_models
from at_ontology_union.apps.union.tests.helpers import create_test_ontology

MODEL = "applied-test-model"
STATS_URL = "/api/selection-stats/"
PREVIEW_URL = "/api/preview/"


class SelectionStatsTests(TestCase):
    databases = {"default", "ontology"}

    def setUp(self):
        self.types = create_test_models()
        self.client = APIClient()
        self.ontology_a, _, _ = create_test_ontology(
            "Stats A",
            self.types["applied"],
            vertices=[
                {
                    "name": "v1",
                    "label": "V1",
                    "type": self.types["applied_course"],
                },
                {
                    "name": "v2",
                    "label": "V2",
                    "type": self.types["applied_course"],
                },
                {
                    "name": "v3",
                    "label": "V3",
                    "type": self.types["base_node"],
                },
                {
                    "name": "v4_foreign",
                    "label": "V4",
                    "type": self.types["foreign_type"],
                },
            ],
            relationships=[
                {
                    "name": "r1",
                    "type": self.types["applied_link"],
                    "source": "v1",
                    "target": "v2",
                },
                {
                    "name": "r2",
                    "type": self.types["base_link"],
                    "source": "v1",
                    "target": "v3",
                },
                {
                    "name": "r3_excluded_target",
                    "type": self.types["base_link"],
                    "source": "v1",
                    "target": "v4_foreign",
                },
                {
                    "name": "r4_foreign_type",
                    "type": self.types["foreign_link"],
                    "source": "v1",
                    "target": "v2",
                },
            ],
        )
        self.ontology_b, _, _ = create_test_ontology(
            "Stats B",
            self.types["applied"],
            vertices=[
                {
                    "name": "v5",
                    "label": "V5",
                    "type": self.types["applied_course"],
                },
                {
                    "name": "v6",
                    "label": "V6",
                    "type": self.types["applied_child_course"],
                },
            ],
            relationships=[
                {
                    "name": "r5",
                    "type": self.types["applied_hierarchy"],
                    "source": "v5",
                    "target": "v6",
                }
            ],
        )

    def _payload(self, **overrides):
        data = {
            "ontology_model_name": MODEL,
            "ontology_ids": [str(self.ontology_a.id), str(self.ontology_b.id)],
        }
        data.update(overrides)
        return data

    def test_stats_counts_grouped_by_types_and_per_ontology(self):
        response = self.client.post(STATS_URL, self._payload(), format="json")
        assert response.status_code == 200, response.content
        data = response.json()
        assert data["mode"] == "flat"
        assert data["limits"] == {"max_vertices": 600, "max_relationships": 2000}
        assert data["totals"] == {"vertices": 5, "relationships": 3}
        assert data["exceeds"] is False
        assert data["exceeded"] == []
        vertex_counts = {
            (item["vertex_type_name"], item["model_name"]): item["count"]
            for item in data["by_vertex_type"]
        }
        assert vertex_counts[("CourseElement", "applied-test-model")] == 3
        assert vertex_counts[("SpecialCourseElement", "applied-test-model")] == 1
        assert vertex_counts[("Node", "base-test-model")] == 1
        relationship_counts = {
            (item["relationship_type_name"], item["model_name"]): item["count"]
            for item in data["by_relationship_type"]
        }
        assert relationship_counts[("Link", "applied-test-model")] == 1
        assert relationship_counts[("Link", "base-test-model")] == 1
        assert relationship_counts[("Hierarchy", "applied-test-model")] == 1
        per_ontology = {item["ontology_name"]: item for item in data["per_ontology"]}
        assert per_ontology["Stats A"]["vertices"] == 3
        assert per_ontology["Stats A"]["relationships"] == 2
        assert per_ontology["Stats B"]["vertices"] == 2
        assert per_ontology["Stats B"]["relationships"] == 1

    def test_stats_respects_effective_settings(self):
        async_to_sync(service.create_model_setting)(
            {
                "ontology_model_name": MODEL,
                "vertex_type_ids": [
                    str(self.types["applied_course"].id),
                    str(self.types["applied_child_course"].id),
                ],
                "relationship_type_ids": [str(self.types["applied_link"].id)],
                "hierarchy_relationship_type_id": str(
                    self.types["applied_hierarchy"].id
                ),
            }
        )
        response = self.client.post(STATS_URL, self._payload(), format="json")
        assert response.status_code == 200
        data = response.json()
        assert data["mode"] == "hierarchy"
        assert data["totals"] == {"vertices": 4, "relationships": 2}
        assert {item["relationship_type_name"] for item in data["by_relationship_type"]} == {
            "Link",
            "Hierarchy",
        }
        # Only applied Link remains (base Link is filtered by relationship types).
        assert {
            (item["relationship_type_name"], item["model_name"]): item["count"]
            for item in data["by_relationship_type"]
        } == {("Link", "applied-test-model"): 1, ("Hierarchy", "applied-test-model"): 1}

    def test_stats_exceeds_limits_and_preview_is_blocked(self):
        with patch.object(service, "MAX_TOTAL_VERTICES", 4), patch.object(
            service, "MAX_TOTAL_RELATIONSHIPS", 2
        ):
            response = self.client.post(STATS_URL, self._payload(), format="json")
            assert response.status_code == 200
            data = response.json()
            assert data["limits"] == {"max_vertices": 4, "max_relationships": 2}
            assert data["exceeds"] is True
            assert {item["kind"] for item in data["exceeded"]} == {
                "vertices",
                "relationships",
            }
            preview = self.client.post(
                PREVIEW_URL,
                {
                    **self._payload(),
                    "min_score": 0.9,
                },
                format="json",
            )
            assert preview.status_code == 400, preview.content
            assert "Превышен лимит" in preview.json()["detail"]

    def test_stats_access_and_validation(self):
        personal, _, _ = create_test_ontology(
            "Stats personal",
            self.types["applied"],
            user_id=99,
            vertices=[
                {
                    "name": "p1",
                    "label": "P1",
                    "type": self.types["applied_course"],
                }
            ],
        )
        response = self.client.post(
            STATS_URL,
            self._payload(ontology_ids=[str(self.ontology_a.id), str(personal.id)]),
            format="json",
        )
        assert response.status_code == 404
        with auth_as(99):
            response = self.client.post(
                STATS_URL,
                self._payload(ontology_ids=[str(self.ontology_a.id), str(personal.id)]),
                format="json",
                HTTP_AUTHORIZATION="Token tok",
            )
        assert response.status_code == 200
        response = self.client.post(
            STATS_URL,
            self._payload(ontology_model_name="missing-model"),
            format="json",
        )
        assert response.status_code == 400
        response = self.client.post(
            STATS_URL,
            self._payload(ontology_ids=["not-a-uuid"]),
            format="json",
        )
        assert response.status_code == 400
        response = self.client.post(STATS_URL, self._payload(ontology_ids=[]), format="json")
        assert response.status_code == 200
        assert response.json()["totals"] == {"vertices": 0, "relationships": 0}
