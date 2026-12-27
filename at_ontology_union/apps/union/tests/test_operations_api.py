from unittest.mock import patch

from asgiref.sync import async_to_sync
from django.test import TestCase
from rest_framework.test import APIClient

from at_ontology.apps.ontology.models import Ontology
from at_ontology.apps.ontology_model.models import VertexTypePropertyDefinition
from at_ontology_similarity import SimilarityLimitExceeded
from at_ontology_union.apps.union import service
from at_ontology_union.apps.union.tests.helpers import auth_as
from at_ontology_union.apps.union.tests.helpers import create_test_models
from at_ontology_union.apps.union.tests.helpers import create_test_ontology

MODEL = "applied-test-model"
PREVIEW_URL = "/api/preview/"
SAVE_URL = "/api/save/"


class OperationsApiTests(TestCase):
    databases = {"default", "ontology"}

    def setUp(self):
        self.types = create_test_models()
        self.client = APIClient()
        self.prop_title = VertexTypePropertyDefinition.objects.create(
            name="title", label="Title", vertex_type=self.types["applied_course"]
        )
        self.ontology_a, self.vertices_a, _ = create_test_ontology(
            "Ops ontology A",
            self.types["applied"],
            vertices=[
                {
                    "name": "a1",
                    "label": "Common one",
                    "type": self.types["applied_course"],
                },
                {
                    "name": "a2",
                    "label": "Common two",
                    "type": self.types["applied_course"],
                },
                {
                    "name": "a3",
                    "label": "Only A",
                    "type": self.types["applied_course"],
                },
            ],
            relationships=[
                {
                    "name": "ae1",
                    "type": self.types["applied_link"],
                    "source": "a1",
                    "target": "a2",
                },
                {
                    "name": "ae2",
                    "type": self.types["applied_link"],
                    "source": "a2",
                    "target": "a1",
                },
            ],
        )
        self.ontology_b, self.vertices_b, _ = create_test_ontology(
            "Ops ontology B",
            self.types["applied"],
            vertices=[
                {
                    "name": "b1",
                    "label": "Common one",
                    "type": self.types["applied_course"],
                },
                {
                    "name": "b2",
                    "label": "Common two",
                    "type": self.types["applied_course"],
                },
                {
                    "name": "b3",
                    "label": "Only B",
                    "type": self.types["applied_course"],
                },
            ],
            relationships=[
                {
                    "name": "be1",
                    "type": self.types["applied_link"],
                    "source": "b1",
                    "target": "b2",
                },
                {
                    "name": "be2",
                    "type": self.types["applied_link"],
                    "source": "b1",
                    "target": "b3",
                },
            ],
        )
        self.foreign_ontology, _, _ = create_test_ontology(
            "Ops foreign",
            self.types["foreign"],
            vertices=[
                {
                    "name": "f1",
                    "label": "Foreign",
                    "type": self.types["foreign_type"],
                }
            ],
        )
        self.personal_ontology, _, _ = create_test_ontology(
            "Ops personal",
            self.types["applied"],
            user_id=99,
            vertices=[
                {
                    "name": "p1",
                    "label": "Common one",
                    "type": self.types["applied_course"],
                }
            ],
        )

    def _payload(self, **overrides):
        data = {
            "ontology_model_name": MODEL,
            "ontology_ids": [str(self.ontology_a.id), str(self.ontology_b.id)],
            "min_score": 0.95,
        }
        data.update(overrides)
        return data

    def test_preview_union_does_not_persist_and_has_expected_shape(self):
        before = Ontology.objects.count()
        response = self.client.post(PREVIEW_URL, self._payload(), format="json")
        assert response.status_code == 200, response.content
        data = response.json()
        assert data["operation"] == "union"
        assert data["mode"] == "flat"
        assert data["hierarchy_relationship_type_id"] is None
        assert data["hierarchy_relationship_type_name"] is None
        assert data["tree"] is None
        assert {"vertices", "edges", "matches", "stats", "warnings"} <= set(data)
        assert data["stats"]["vertices"] == len(data["vertices"])
        assert data["stats"]["edges"] == len(data["edges"])
        assert len(data["vertices"]) == 4
        assert isinstance(data["vertices"][0]["sources"], list)
        assert isinstance(data["edges"][0]["sources"], list)
        assert Ontology.objects.count() == before

    def test_preview_hierarchy_mode_returns_tree(self):
        async_to_sync(service.create_model_setting)(
            {
                "ontology_model_name": MODEL,
                "vertex_type_ids": [str(self.types["applied_course"].id)],
                "relationship_type_ids": [str(self.types["applied_link"].id)],
                "hierarchy_relationship_type_id": str(
                    self.types["applied_hierarchy"].id
                ),
            }
        )
        ontology_c, _, _ = create_test_ontology(
            "Hierarchy A",
            self.types["applied"],
            vertices=[
                {
                    "name": "root",
                    "label": "Root",
                    "type": self.types["applied_course"],
                },
                {
                    "name": "child",
                    "label": "Child",
                    "type": self.types["applied_course"],
                },
            ],
            relationships=[
                {
                    "name": "hier",
                    "type": self.types["applied_hierarchy"],
                    "source": "root",
                    "target": "child",
                }
            ],
        )
        ontology_d, _, _ = create_test_ontology(
            "Hierarchy B",
            self.types["applied"],
            vertices=[
                {
                    "name": "root_d",
                    "label": "Root",
                    "type": self.types["applied_course"],
                },
                {
                    "name": "child_d",
                    "label": "Child",
                    "type": self.types["applied_course"],
                },
            ],
            relationships=[
                {
                    "name": "hier_d",
                    "type": self.types["applied_hierarchy"],
                    "source": "root_d",
                    "target": "child_d",
                }
            ],
        )
        response = self.client.post(
            PREVIEW_URL,
            self._payload(ontology_ids=[str(ontology_c.id), str(ontology_d.id)]),
            format="json",
        )
        assert response.status_code == 200, response.content
        data = response.json()
        assert data["mode"] == "hierarchy"
        assert data["hierarchy_relationship_type_name"] == "Hierarchy"
        assert data["tree"] is not None
        assert len(data["tree"]) == 1
        assert [child["label"] for child in data["tree"][0]["children"]] == ["Child"]
        assert {edge["relationship_type_name"] for edge in data["edges"]} == {
            "Hierarchy"
        }

    def test_property_selection_changes_preview_and_is_passed_to_save(self):
        from at_ontology.apps.ontology.models import VertexPropertyAssignment

        ontology_x, vertices_x, _ = create_test_ontology(
            "Property X",
            self.types["applied"],
            vertices=[
                {
                    "name": "x1",
                    "label": "Neural network",
                    "type": self.types["applied_course"],
                }
            ],
        )
        ontology_y, vertices_y, _ = create_test_ontology(
            "Property Y",
            self.types["applied"],
            vertices=[
                {
                    "name": "y1",
                    "label": "Neural nets",
                    "type": self.types["applied_course"],
                }
            ],
        )
        VertexPropertyAssignment.objects.create(
            vertex=vertices_x["x1"], definition=self.prop_title, value="alpha"
        )
        VertexPropertyAssignment.objects.create(
            vertex=vertices_y["y1"], definition=self.prop_title, value="alpha"
        )
        ids = [str(ontology_x.id), str(ontology_y.id)]
        without_props = self.client.post(
            PREVIEW_URL,
            self._payload(ontology_ids=ids, min_score=0.8),
            format="json",
        )
        assert without_props.status_code == 200, without_props.content
        assert len(without_props.json()["vertices"]) == 2
        with_props = self.client.post(
            PREVIEW_URL,
            self._payload(
                ontology_ids=ids,
                min_score=0.8,
                property_selection=[
                    {
                        "vertex_type_id": str(self.types["applied_course"].id),
                        "property_definition_ids": [str(self.prop_title.id)],
                    }
                ],
            ),
            format="json",
        )
        assert with_props.status_code == 200, with_props.content
        assert len(with_props.json()["vertices"]) == 1
        response = self.client.post(
            SAVE_URL,
            {
                **self._payload(ontology_ids=ids, min_score=0.8),
                "name": "Saved with properties",
                "property_selection": [
                    {
                        "vertex_type_id": str(self.types["applied_course"].id),
                        "property_definition_ids": [str(self.prop_title.id)],
                    }
                ],
            },
            format="json",
        )
        assert response.status_code == 201, response.content
        assert response.json()["name"] == "Saved with properties"
        saved = Ontology.objects.get(pk=response.json()["id"])
        from at_ontology.apps.ontology.models import Vertex
        from at_ontology.apps.ontology.models import VertexPropertyAssignment

        saved_vertices = list(Vertex.objects.filter(ontology=saved))
        assert len(saved_vertices) == 1
        saved_props = list(
            VertexPropertyAssignment.objects.filter(vertex=saved_vertices[0])
        )
        assert len(saved_props) == 1
        assert saved_props[0].value == "alpha"

    def test_preview_validation_and_access_errors(self):
        response = self.client.post(
            PREVIEW_URL,
            self._payload(ontology_ids=[str(self.ontology_a.id)]),
            format="json",
        )
        assert response.status_code == 400
        response = self.client.post(
            PREVIEW_URL,
            self._payload(
                ontology_ids=[str(self.ontology_a.id), str(self.ontology_a.id)]
            ),
            format="json",
        )
        assert response.status_code == 400
        response = self.client.post(
            PREVIEW_URL,
            self._payload(ontology_model_name="missing-model"),
            format="json",
        )
        assert response.status_code == 400
        response = self.client.post(
            PREVIEW_URL,
            self._payload(
                ontology_ids=[str(self.ontology_a.id), str(self.foreign_ontology.id)]
            ),
            format="json",
        )
        assert response.status_code == 400
        response = self.client.post(
            PREVIEW_URL,
            self._payload(
                ontology_ids=[
                    str(self.ontology_a.id),
                    str(self.personal_ontology.id),
                ]
            ),
            format="json",
        )
        assert response.status_code == 404
        for bad_score in (-0.1, 1.1, "abc"):
            response = self.client.post(
                PREVIEW_URL, self._payload(min_score=bad_score), format="json"
            )
            assert response.status_code == 400
        response = self.client.post(
            PREVIEW_URL,
            self._payload(
                property_selection=[
                    {
                        "vertex_type_id": str(self.types["applied_course"].id),
                        "property_definition_ids": ["bad-uuid"],
                    }
                ]
            ),
            format="json",
        )
        assert response.status_code == 400
        with patch(
            "at_ontology_union.apps.union.merge.match_ontologies",
            side_effect=SimilarityLimitExceeded("too many edges"),
        ):
            response = self.client.post(PREVIEW_URL, self._payload(), format="json")
        assert response.status_code == 400

    def test_save_api_permissions_and_duplicate_name(self):
        before = Ontology.objects.count()
        payload = self._payload()
        payload.update({"name": "API saved union", "is_public": True})
        response = self.client.post(SAVE_URL, payload, format="json")
        assert response.status_code == 201, response.content
        data = response.json()
        assert data["name"] == "API saved union"
        assert data["is_public"] is True
        saved = Ontology.objects.get(pk=data["id"])
        assert saved.user_id is None
        assert Ontology.objects.count() == before + 1
        duplicate = self.client.post(SAVE_URL, payload, format="json")
        assert duplicate.status_code == 400
        anonymous_personal = self.client.post(
            SAVE_URL,
            {**payload, "name": "API personal anon", "is_public": False},
            format="json",
        )
        assert anonymous_personal.status_code == 401
        with auth_as(99):
            personal = self.client.post(
                SAVE_URL,
                {**payload, "name": "API personal", "is_public": False},
                format="json",
                HTTP_AUTHORIZATION="Token tok",
            )
        assert personal.status_code == 201, personal.content
        personal_data = personal.json()
        assert personal_data["is_public"] is False
        assert Ontology.objects.get(pk=personal_data["id"]).user_id == 99
