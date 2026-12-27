from unittest.mock import patch

from asgiref.sync import async_to_sync
from django.test import TestCase
from rest_framework.exceptions import NotAuthenticated
from rest_framework.exceptions import ValidationError

from at_ontology.apps.ontology.models import Ontology
from at_ontology.apps.ontology.models import Relationship
from at_ontology.apps.ontology.models import RelationshipArtifactAssignment
from at_ontology.apps.ontology.models import RelationshipPropertyAssignment
from at_ontology.apps.ontology.models import Vertex
from at_ontology.apps.ontology.models import VertexArtifactAssignment
from at_ontology.apps.ontology.models import VertexPropertyAssignment
from at_ontology.apps.ontology_model.models import (
    RelationshipTypeArtifactDefinition,
)
from at_ontology.apps.ontology_model.models import (
    RelationshipTypePropertyDefinition,
)
from at_ontology.apps.ontology_model.models import VertexTypeArtifactDefinition
from at_ontology.apps.ontology_model.models import VertexTypePropertyDefinition
from at_ontology_union.apps.union import db_saver
from at_ontology_union.apps.union import service
from at_ontology_union.apps.union.tests.helpers import create_test_models
from at_ontology_union.apps.union.tests.helpers import create_test_ontology

MODEL = "applied-test-model"


class DbSaverTests(TestCase):
    databases = {"default", "ontology"}

    def setUp(self):
        self.types = create_test_models()
        self.prop_title = VertexTypePropertyDefinition.objects.create(
            name="title", label="Title", vertex_type=self.types["applied_course"]
        )
        self.prop_extra = VertexTypePropertyDefinition.objects.create(
            name="extra", label="Extra", vertex_type=self.types["applied_course"]
        )
        self.art_def = VertexTypeArtifactDefinition.objects.create(
            name="file", label="File", vertex_type=self.types["applied_course"]
        )
        self.rel_prop_weight = RelationshipTypePropertyDefinition.objects.create(
            name="weight",
            label="Weight",
            relationship_type=self.types["applied_link"],
        )
        self.rel_prop_note = RelationshipTypePropertyDefinition.objects.create(
            name="note",
            label="Note",
            relationship_type=self.types["applied_link"],
        )
        self.rel_art_def = RelationshipTypeArtifactDefinition.objects.create(
            name="rel_file",
            label="RelFile",
            relationship_type=self.types["applied_link"],
        )
        self.ontology_a, self.vertices_a, self.rels_a = create_test_ontology(
            "Save ontology A",
            self.types["applied"],
            vertices=[
                {
                    "name": "root",
                    "label": "Root concept",
                    "type": self.types["applied_course"],
                },
                {
                    "name": "child",
                    "label": "Child concept",
                    "type": self.types["applied_course"],
                },
            ],
            relationships=[
                {
                    "name": "Link_1",
                    "type": self.types["applied_link"],
                    "source": "root",
                    "target": "child",
                }
            ],
        )
        self.ontology_b, self.vertices_b, self.rels_b = create_test_ontology(
            "Save ontology B",
            self.types["applied"],
            vertices=[
                {
                    "name": "root_b",
                    "label": "Root concept",
                    "type": self.types["applied_course"],
                },
                {
                    "name": "child_b",
                    "label": "Child concept",
                    "type": self.types["applied_course"],
                },
                {
                    "name": "Alpha",
                    "label": "Extra concept",
                    "type": self.types["applied_course"],
                },
            ],
            relationships=[
                {
                    "name": "Link_2",
                    "type": self.types["applied_link"],
                    "source": "root_b",
                    "target": "child_b",
                }
            ],
        )
        VertexPropertyAssignment.objects.create(
            vertex=self.vertices_a["root"], definition=self.prop_title, value="A title"
        )
        VertexArtifactAssignment.objects.create(
            vertex=self.vertices_a["root"],
            definition=self.art_def,
            path="a.txt",
            content=b"A file",
        )
        VertexPropertyAssignment.objects.create(
            vertex=self.vertices_b["root_b"], definition=self.prop_title, value="B title"
        )
        VertexPropertyAssignment.objects.create(
            vertex=self.vertices_b["root_b"], definition=self.prop_extra, value="B extra"
        )
        VertexArtifactAssignment.objects.create(
            vertex=self.vertices_b["root_b"],
            definition=self.art_def,
            path="a.txt",
            content=b"B conflict",
        )
        VertexArtifactAssignment.objects.create(
            vertex=self.vertices_b["root_b"],
            definition=self.art_def,
            path="b.txt",
            content=b"B file",
        )
        RelationshipPropertyAssignment.objects.create(
            relationship=self.rels_a["Link_1"],
            definition=self.rel_prop_weight,
            value=1,
        )
        RelationshipPropertyAssignment.objects.create(
            relationship=self.rels_b["Link_2"],
            definition=self.rel_prop_weight,
            value=2,
        )
        RelationshipPropertyAssignment.objects.create(
            relationship=self.rels_b["Link_2"],
            definition=self.rel_prop_note,
            value="B note",
        )
        RelationshipArtifactAssignment.objects.create(
            relationship=self.rels_b["Link_2"],
            definition=self.rel_art_def,
            path="rel.txt",
            content=b"rel file",
        )

    def _save(self, **overrides):
        params = {
            "ontology_model_name": MODEL,
            "ontology_ids": [str(self.ontology_a.id), str(self.ontology_b.id)],
            "name": "Saved union",
            "label": "Saved label",
            "description": "Saved description",
            "is_public": True,
            "user_id": None,
            "min_score": 0.9,
        }
        params.update(overrides)
        return async_to_sync(service.save_operation_result)(**params)

    def test_save_union_copies_entities_properties_and_artifacts(self):
        created = self._save()
        assert created["name"] == "Saved union"
        assert created["label"] == "Saved label"
        assert created["description"] == "Saved description"
        assert created["is_public"] is True
        assert {item["name"] for item in created["imports"]} == {MODEL}
        ontology = Ontology.objects.get(pk=created["id"])
        vertices = {
            vertex.name: vertex
            for vertex in Vertex.objects.filter(ontology=ontology).select_related("type")
        }
        assert set(vertices) == {"root", "child", "Alpha"}
        root = vertices["root"]
        assert root.label == "Root concept"
        assert root.type_id == self.types["applied_course"].id
        properties = {
            assignment.definition_id: assignment.value
            for assignment in VertexPropertyAssignment.objects.filter(vertex=root)
        }
        assert properties[self.prop_title.id] == "A title"
        assert properties[self.prop_extra.id] == "B extra"
        artifacts = {
            (assignment.definition_id, assignment.path): bytes(assignment.content)
            for assignment in VertexArtifactAssignment.objects.filter(vertex=root)
        }
        assert artifacts[(self.art_def.id, "a.txt")] == b"A file"
        assert artifacts[(self.art_def.id, "b.txt")] == b"B file"
        relationships = list(
            Relationship.objects.filter(ontology=ontology).select_related("type")
        )
        assert len(relationships) == 1
        relationship = relationships[0]
        assert relationship.source_id == root.id
        assert relationship.target_id == vertices["child"].id
        relationship_props = {
            assignment.definition_id: assignment.value
            for assignment in RelationshipPropertyAssignment.objects.filter(
                relationship=relationship
            )
        }
        assert relationship_props[self.rel_prop_weight.id] == 1
        assert relationship_props[self.rel_prop_note.id] == "B note"
        relationship_artifacts = list(
            RelationshipArtifactAssignment.objects.filter(relationship=relationship)
        )
        assert len(relationship_artifacts) == 1
        assert bytes(relationship_artifacts[0].content) == b"rel file"

    def test_save_provenance_primary_b1_over_b2_and_null_artifacts(self):
        ontology_a, vertices_a, _ = create_test_ontology(
            "Prov A",
            self.types["applied"],
            vertices=[
                {
                    "name": "r",
                    "label": "Common root",
                    "type": self.types["applied_course"],
                }
            ],
        )
        ontology_b, vertices_b, _ = create_test_ontology(
            "Prov B",
            self.types["applied"],
            vertices=[
                {
                    "name": "r_b",
                    "label": "Common root",
                    "type": self.types["applied_course"],
                }
            ],
        )
        ontology_c, vertices_c, _ = create_test_ontology(
            "Prov C",
            self.types["applied"],
            vertices=[
                {
                    "name": "r_c",
                    "label": "Common root",
                    "type": self.types["applied_course"],
                }
            ],
        )
        VertexPropertyAssignment.objects.create(
            vertex=vertices_a["r"], definition=self.prop_title, value="A title"
        )
        VertexPropertyAssignment.objects.create(
            vertex=vertices_b["r_b"], definition=self.prop_title, value="B1 title"
        )
        VertexPropertyAssignment.objects.create(
            vertex=vertices_b["r_b"], definition=self.prop_extra, value="B1 extra"
        )
        VertexPropertyAssignment.objects.create(
            vertex=vertices_c["r_c"], definition=self.prop_title, value="C title"
        )
        VertexPropertyAssignment.objects.create(
            vertex=vertices_c["r_c"], definition=self.prop_extra, value="C extra"
        )
        VertexArtifactAssignment.objects.create(
            vertex=vertices_b["r_b"],
            definition=self.art_def,
            path=None,
            content=b"one",
        )
        VertexArtifactAssignment.objects.create(
            vertex=vertices_b["r_b"],
            definition=self.art_def,
            path=None,
            content=b"two",
        )
        VertexArtifactAssignment.objects.create(
            vertex=vertices_c["r_c"],
            definition=self.art_def,
            path=None,
            content=b"three",
        )
        created = self._save(
            ontology_ids=[str(ontology_a.id), str(ontology_b.id), str(ontology_c.id)],
            name="Provenance saved",
        )
        ontology = Ontology.objects.get(pk=created["id"])
        root = Vertex.objects.get(ontology=ontology, name="r")
        properties = {
            assignment.definition_id: assignment.value
            for assignment in VertexPropertyAssignment.objects.filter(vertex=root)
        }
        assert properties[self.prop_title.id] == "A title"
        assert properties[self.prop_extra.id] == "B1 extra"
        artifacts = list(VertexArtifactAssignment.objects.filter(vertex=root))
        assert sorted(bytes(a.content) for a in artifacts) == [b"one", b"two"]

    def test_save_duplicate_name_and_permissions_and_rollback(self):
        self._save()
        with self.assertRaises(ValidationError):
            self._save()
        with self.assertRaises(NotAuthenticated):
            self._save(name="Personal without token", is_public=False)
        personal = self._save(name="Personal saved", is_public=False, user_id=99)
        assert Ontology.objects.get(pk=personal["id"]).user_id == 99
        before_ontologies = Ontology.objects.count()
        before_vertices = Vertex.objects.count()
        with patch.object(
            db_saver,
            "_bulk_create_relationships",
            side_effect=RuntimeError("boom"),
        ):
            with self.assertRaises(RuntimeError):
                self._save(name="Rollback test")
        assert not Ontology.objects.filter(name="Rollback test").exists()
        assert Ontology.objects.count() == before_ontologies
        assert Vertex.objects.count() == before_vertices
