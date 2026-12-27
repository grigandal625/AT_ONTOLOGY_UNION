from asgiref.sync import async_to_sync
from django.test import TestCase
from rest_framework.exceptions import NotFound
from rest_framework.exceptions import ValidationError

from at_ontology.apps.ontology_model.models import VertexTypePropertyDefinition
from at_ontology_union.apps.union import service
from at_ontology_union.apps.union.exceptions import Conflict
from at_ontology_union.apps.union.tests.helpers import create_test_models

MODEL = "applied-test-model"


class ModelSettingsServiceTests(TestCase):
    databases = {"default", "ontology"}

    def setUp(self):
        self.types = create_test_models()
        self.prop_title = VertexTypePropertyDefinition.objects.create(
            name="title", label="Title", vertex_type=self.types["applied_course"]
        )
        self.prop_extra = VertexTypePropertyDefinition.objects.create(
            name="extra", label="Extra", vertex_type=self.types["applied_course"]
        )
        self.prop_child = VertexTypePropertyDefinition.objects.create(
            name="child_prop",
            label="Child property",
            vertex_type=self.types["applied_child_course"],
        )

    def test_default_settings_include_whole_model_family(self):
        effective = async_to_sync(service.get_effective_model_settings)(MODEL)
        expected_vertices = {
            str(self.types[key].id)
            for key in (
                "base_node",
                "applied_course",
                "applied_child_course",
                "base_shared_vertex",
                "applied_shared_vertex",
            )
        }
        expected_relationships = {
            str(self.types[key].id)
            for key in (
                "base_link",
                "base_hierarchy",
                "applied_link",
                "applied_hierarchy",
                "base_shared_rel",
                "applied_shared_rel",
            )
        }
        assert set(effective.vertex_type_ids) == expected_vertices
        assert set(effective.relationship_type_ids) == expected_relationships
        assert set(effective.effective_relationship_type_ids) == expected_relationships
        assert effective.hierarchy_relationship_type_id is None
        assert effective.hierarchy_relationship_type_name is None
        assert effective.mode == "flat"

    def test_hierarchy_not_in_relationship_ids_is_included_implicitly(self):
        created = async_to_sync(service.create_model_setting)(
            {
                "ontology_model_name": MODEL,
                "vertex_type_ids": [str(self.types["applied_course"].id)],
                "relationship_type_ids": [str(self.types["applied_link"].id)],
                "hierarchy_relationship_type_id": str(
                    self.types["applied_hierarchy"].id
                ),
            }
        )
        assert created["vertex_type_ids"] == [str(self.types["applied_course"].id)]
        assert created["hierarchy_relationship_type_id"] == str(
            self.types["applied_hierarchy"].id
        )
        assert {item["id"] for item in created["vertex_types"]} == {
            str(self.types["applied_course"].id)
        }
        effective = async_to_sync(service.get_effective_model_settings)(MODEL)
        assert effective.mode == "hierarchy"
        assert effective.hierarchy_relationship_type_name == "Hierarchy"
        assert set(effective.effective_relationship_type_ids) == {
            str(self.types["applied_link"].id),
            str(self.types["applied_hierarchy"].id),
        }

    def test_empty_relationship_ids_means_all_family_types(self):
        async_to_sync(service.create_model_setting)(
            {
                "ontology_model_name": MODEL,
                "vertex_type_ids": [str(self.types["applied_course"].id)],
                "relationship_type_ids": [],
                "hierarchy_relationship_type_id": str(
                    self.types["applied_hierarchy"].id
                ),
            }
        )
        effective = async_to_sync(service.get_effective_model_settings)(MODEL)
        assert str(self.types["base_link"].id) in effective.effective_relationship_type_ids
        assert str(self.types["applied_hierarchy"].id) in effective.effective_relationship_type_ids

    def test_hierarchy_from_imported_model_is_accepted(self):
        async_to_sync(service.create_model_setting)(
            {
                "ontology_model_name": MODEL,
                "vertex_type_ids": [str(self.types["base_node"].id)],
                "relationship_type_ids": [str(self.types["applied_link"].id)],
                "hierarchy_relationship_type_id": str(
                    self.types["base_hierarchy"].id
                ),
            }
        )
        effective = async_to_sync(service.get_effective_model_settings)(MODEL)
        assert str(self.types["base_hierarchy"].id) in effective.effective_relationship_type_ids
        assert effective.mode == "hierarchy"

    def test_validation_errors(self):
        cases = [
            {
                "ontology_model_name": MODEL,
                "vertex_type_ids": [],
                "relationship_type_ids": [],
            },
            {
                "ontology_model_name": MODEL,
                "vertex_type_ids": [str(self.types["foreign_type"].id)],
                "relationship_type_ids": [],
            },
            {
                "ontology_model_name": MODEL,
                "vertex_type_ids": [str(self.types["applied_course"].id)],
                "relationship_type_ids": [str(self.types["foreign_link"].id)],
            },
            {
                "ontology_model_name": MODEL,
                "vertex_type_ids": [str(self.types["applied_course"].id)],
                "relationship_type_ids": [],
                "hierarchy_relationship_type_id": str(
                    self.types["applied_course"].id
                ),
            },
            {
                "ontology_model_name": MODEL,
                "vertex_type_ids": ["not-a-uuid"],
                "relationship_type_ids": [],
            },
        ]
        for payload in cases:
            with self.assertRaises(ValidationError):
                async_to_sync(service.create_model_setting)(payload)
        with self.assertRaises(ValidationError):
            async_to_sync(service.get_effective_model_settings)("missing-model")

    def test_duplicate_update_delete_and_effective_data(self):
        payload = {
            "ontology_model_name": MODEL,
            "vertex_type_ids": [str(self.types["applied_course"].id)],
            "relationship_type_ids": [str(self.types["applied_link"].id)],
        }
        created = async_to_sync(service.create_model_setting)(payload)
        with self.assertRaises(Conflict):
            async_to_sync(service.create_model_setting)(payload)
        updated = async_to_sync(service.update_model_setting)(
            created["id"],
            {
                "relationship_type_ids": [],
                "hierarchy_relationship_type_id": str(
                    self.types["applied_hierarchy"].id
                ),
            },
        )
        assert updated["relationship_type_ids"] == []
        effective_data = async_to_sync(service.get_effective_model_settings_data)(MODEL)
        assert effective_data["mode"] == "hierarchy"
        assert effective_data["hierarchy_relationship_type_name"] == "Hierarchy"
        assert str(self.types["applied_course"].id) in effective_data["vertex_type_ids"]
        assert any(
            item["name"] == "Hierarchy"
            for item in effective_data["relationship_types"]
        )
        assert [item["name"] for item in effective_data["vertex_types"]] == [
            "CourseElement"
        ]
        listing = async_to_sync(service.list_model_settings)()
        assert [item["ontology_model_name"] for item in listing] == [MODEL]
        async_to_sync(service.delete_model_setting)(created["id"])
        with self.assertRaises(NotFound):
            async_to_sync(service.get_model_setting)(created["id"])

    def test_defaults_type_options_and_properties(self):
        defaults = async_to_sync(service.get_default_model_settings)(MODEL)
        assert defaults["ontology_model_name"] == MODEL
        assert str(self.types["base_node"].id) in defaults["vertex_type_ids"]
        assert str(self.types["applied_course"].id) in defaults["vertex_type_ids"]
        assert defaults["hierarchy_relationship_type_id"] is None

        vertex_options = async_to_sync(service.list_model_vertex_types)(
            str(self.types["applied"].id)
        )
        assert {
            (item["name"], item["model_name"]) for item in vertex_options
        } >= {
            ("Node", "base-test-model"),
            ("CourseElement", "applied-test-model"),
            ("Shared", "base-test-model"),
            ("Shared", "applied-test-model"),
        }
        relationship_options = async_to_sync(service.list_model_relationship_types)(
            str(self.types["applied"].id)
        )
        assert any(
            item["name"] == "SharedRel" and item["model_name"] == "base-test-model"
            for item in relationship_options
        )
        properties = async_to_sync(service.list_model_vertex_type_properties)(
            str(self.types["applied"].id), str(self.types["applied_course"].id)
        )
        assert {item["name"] for item in properties} == {"title", "extra"}
        child_properties = async_to_sync(service.list_model_vertex_type_properties)(
            str(self.types["applied"].id),
            str(self.types["applied_child_course"].id),
        )
        assert {item["name"] for item in child_properties} == {
            "title",
            "extra",
            "child_prop",
        }
        with self.assertRaises(NotFound):
            async_to_sync(service.list_model_vertex_types)(
                "00000000-0000-0000-0000-000000000000"
            )
        with self.assertRaises(NotFound):
            async_to_sync(service.list_model_vertex_type_properties)(
                str(self.types["applied"].id),
                "00000000-0000-0000-0000-000000000000",
            )
