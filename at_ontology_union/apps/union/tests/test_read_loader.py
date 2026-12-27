from asgiref.sync import async_to_sync
from django.test import TestCase
from rest_framework.exceptions import NotFound
from rest_framework.exceptions import ValidationError

from at_ontology.apps.ontology_model.models import VertexTypePropertyDefinition
from at_ontology_union.apps.union import service
from at_ontology_union.apps.union.graph_loader import load_loaded_ontology
from at_ontology_union.apps.union.tests.helpers import create_test_models
from at_ontology_union.apps.union.tests.helpers import create_test_ontology

MODEL = "applied-test-model"


class GraphLoaderTests(TestCase):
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
        self.ontology, self.vertices, self.relationships = create_test_ontology(
            "Loader ontology",
            self.types["applied"],
            vertices=[
                {
                    "name": "root",
                    "label": "Root",
                    "type": self.types["applied_course"],
                    "metadata": {"legacy_db_id": 2},
                },
                {
                    "name": "child",
                    "label": "Child",
                    "type": self.types["applied_course"],
                },
                {
                    "name": "base_node",
                    "label": "Base node",
                    "type": self.types["base_node"],
                },
                {
                    "name": "shared_applied",
                    "label": "Shared applied",
                    "type": self.types["applied_shared_vertex"],
                },
                {
                    "name": "shared_base",
                    "label": "Shared base",
                    "type": self.types["base_shared_vertex"],
                },
                {
                    "name": "foreign",
                    "label": "Foreign",
                    "type": self.types["foreign_type"],
                },
            ],
            relationships=[
                {
                    "name": "h1",
                    "type": self.types["applied_hierarchy"],
                    "source": "root",
                    "target": "child",
                },
                {
                    "name": "l1",
                    "type": self.types["applied_link"],
                    "source": "root",
                    "target": "base_node",
                },
                {
                    "name": "l2",
                    "type": self.types["base_link"],
                    "source": "base_node",
                    "target": "shared_base",
                },
            ],
        )
        from at_ontology.apps.ontology.models import VertexPropertyAssignment

        VertexPropertyAssignment.objects.create(
            vertex=self.vertices["root"],
            definition=self.prop_title,
            value="Alpha",
        )
        VertexPropertyAssignment.objects.create(
            vertex=self.vertices["root"],
            definition=self.prop_title,
            value="Beta",
        )
        VertexPropertyAssignment.objects.create(
            vertex=self.vertices["root"],
            definition=self.prop_extra,
            value={"b": 1, "a": 2},
        )
        VertexPropertyAssignment.objects.create(
            vertex=self.vertices["base_node"],
            definition=self.prop_title,
            value="ignored",
        )

    def _settings(self):
        async_to_sync(service.create_model_setting)(
            {
                "ontology_model_name": MODEL,
                "vertex_type_ids": [
                    str(self.types["applied_course"].id),
                    str(self.types["base_node"].id),
                ],
                "relationship_type_ids": [str(self.types["applied_link"].id)],
                "hierarchy_relationship_type_id": str(
                    self.types["applied_hierarchy"].id
                ),
            }
        )
        return async_to_sync(service.get_effective_model_settings)(MODEL)

    def test_loader_filters_by_type_ids_and_includes_hierarchy(self):
        settings = self._settings()
        loaded = async_to_sync(load_loaded_ontology)(
            str(self.ontology.id), MODEL, settings, user_id=None
        )
        assert set(loaded.graph.vertices) == {
            str(self.vertices[name].id)
            for name in ("root", "child", "base_node")
        }
        assert loaded.graph.hierarchy_relationship_type == str(
            self.types["applied_hierarchy"].id
        )
        assert {edge.id for edge in loaded.graph.edges} == {
            str(self.relationships["h1"].id),
            str(self.relationships["l1"].id),
        }
        record = loaded.vertices[str(self.vertices["root"].id)]
        assert record.name == "root"
        assert record.label == "Root"
        assert record.type_id == str(self.types["applied_course"].id)
        assert record.type_name == "CourseElement"
        assert record.metadata == {"legacy_db_id": 2}
        assert loaded.imports_ids == [str(self.types["applied"].id)]

    def test_shared_type_names_and_default_flat_mode(self):
        async_to_sync(service.create_model_setting)(
            {
                "ontology_model_name": MODEL,
                "vertex_type_ids": [str(self.types["applied_shared_vertex"].id)],
                "relationship_type_ids": [],
            }
        )
        settings = async_to_sync(service.get_effective_model_settings)(MODEL)
        loaded = async_to_sync(load_loaded_ontology)(
            str(self.ontology.id), MODEL, settings, user_id=None
        )
        assert set(loaded.graph.vertices) == {
            str(self.vertices["shared_applied"].id)
        }
        assert loaded.graph.hierarchy_relationship_type is None

    def test_default_flat_mode_loads_all_family_types_but_not_foreign(self):
        settings = async_to_sync(service.get_effective_model_settings)(MODEL)
        assert settings.mode == "flat"
        loaded = async_to_sync(load_loaded_ontology)(
            str(self.ontology.id), MODEL, settings, user_id=None
        )
        loaded_names = {record.name for record in loaded.vertices.values()}
        assert loaded_names == {
            "root",
            "child",
            "base_node",
            "shared_applied",
            "shared_base",
        }
        assert loaded.graph.hierarchy_relationship_type is None

    def test_personal_ontology_access_and_model_compatibility(self):
        personal, _, _ = create_test_ontology(
            "Personal loader",
            self.types["applied"],
            user_id=99,
            vertices=[
                {
                    "name": "v",
                    "label": "V",
                    "type": self.types["applied_course"],
                }
            ],
        )
        settings = async_to_sync(service.get_effective_model_settings)(MODEL)
        with self.assertRaises(NotFound):
            async_to_sync(load_loaded_ontology)(
                str(personal.id), MODEL, settings, user_id=None
            )
        with self.assertRaises(NotFound):
            async_to_sync(load_loaded_ontology)(
                str(personal.id), MODEL, settings, user_id=10
            )
        loaded = async_to_sync(load_loaded_ontology)(
            str(personal.id), MODEL, settings, user_id=99
        )
        assert len(loaded.graph.vertices) == 1
        foreign_ontology, _, _ = create_test_ontology(
            "Foreign",
            self.types["foreign"],
            vertices=[
                {"name": "v", "label": "V", "type": self.types["foreign_type"]}
            ],
        )
        with self.assertRaises(ValidationError):
            async_to_sync(load_loaded_ontology)(
                str(foreign_ontology.id), MODEL, settings, user_id=None
            )

    def test_property_selection_validation(self):
        settings = self._settings()
        selected = async_to_sync(service.validate_property_selection)(
            [
                {
                    "vertex_type_id": str(self.types["applied_course"].id),
                    "property_definition_ids": [
                        str(self.prop_extra.id),
                        str(self.prop_title.id),
                        str(self.prop_title.id),
                    ],
                },
                {
                    "vertex_type_id": str(self.types["base_node"].id),
                    "property_definition_ids": [],
                },
            ],
            settings,
        )
        assert selected == {
            str(self.types["applied_course"].id): [
                str(self.prop_extra.id),
                str(self.prop_title.id),
            ]
        }
        # Inherited property definitions are allowed for derived vertex types.
        child_settings = service.EffectiveModelSettings(
            ontology_model_name=MODEL,
            vertex_type_ids=[str(self.types["applied_child_course"].id)],
            relationship_type_ids=[],
            hierarchy_relationship_type_id=None,
            effective_relationship_type_ids=[],
            mode="flat",
        )
        selected_child = async_to_sync(service.validate_property_selection)(
            [
                {
                    "vertex_type_id": str(self.types["applied_child_course"].id),
                    "property_definition_ids": [str(self.prop_title.id)],
                }
            ],
            child_settings,
        )
        assert selected_child == {
            str(self.types["applied_child_course"].id): [str(self.prop_title.id)]
        }
        invalid_cases = [
            "not-a-list",
            [
                {
                    "vertex_type_id": str(self.types["foreign_type"].id),
                    "property_definition_ids": [str(self.prop_title.id)],
                }
            ],
            [
                {
                    "vertex_type_id": str(self.types["applied_course"].id),
                    "property_definition_ids": [str(self.prop_child.id)],
                }
            ],
            [
                {
                    "vertex_type_id": str(self.types["base_node"].id),
                    "property_definition_ids": [str(self.prop_title.id)],
                }
            ],
            [
                {
                    "vertex_type_id": str(self.types["applied_course"].id),
                    "property_definition_ids": ["bad-uuid"],
                }
            ],
        ]
        for raw in invalid_cases:
            with self.assertRaises(ValidationError):
                async_to_sync(service.validate_property_selection)(raw, settings)

    def test_loader_builds_profile_text_from_property_selection(self):
        settings = self._settings()
        selection = {
            str(self.types["applied_course"].id): [
                str(self.prop_extra.id),
                str(self.prop_title.id),
            ]
        }
        loaded = async_to_sync(load_loaded_ontology)(
            str(self.ontology.id),
            MODEL,
            settings,
            user_id=None,
            property_selection=selection,
        )
        root_vertex = loaded.graph.vertices[str(self.vertices["root"].id)]
        assert root_vertex.profile_text == (
            'extra: {"a": 2, "b": 1}; title: Alpha, Beta'
        )
        child_vertex = loaded.graph.vertices[str(self.vertices["child"].id)]
        assert child_vertex.profile_text == ""
        base_vertex = loaded.graph.vertices[str(self.vertices["base_node"].id)]
        assert base_vertex.profile_text is None

        loaded_no_props = async_to_sync(load_loaded_ontology)(
            str(self.ontology.id), MODEL, settings, user_id=None
        )
        assert all(
            vertex.profile_text is None
            for vertex in loaded_no_props.graph.vertices.values()
        )
