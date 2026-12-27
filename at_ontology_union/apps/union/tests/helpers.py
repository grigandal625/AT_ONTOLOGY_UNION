from contextlib import contextmanager
from unittest.mock import AsyncMock
from unittest.mock import patch

from at_ontology.apps.ontology.models import Ontology
from at_ontology.apps.ontology.models import Relationship
from at_ontology.apps.ontology.models import Vertex
from at_ontology.apps.ontology_model.models import OntologyModel
from at_ontology.apps.ontology_model.models import RelationshipType
from at_ontology.apps.ontology_model.models import VertexType


def create_test_models():
    base = OntologyModel.objects.create(name="base-test-model", label="Base")
    applied = OntologyModel.objects.create(name="applied-test-model", label="Applied")
    applied.imports.add(base)
    foreign = OntologyModel.objects.create(name="foreign-test-model", label="Foreign")

    types = {"base": base, "applied": applied, "foreign": foreign}
    types["base_node"] = VertexType.objects.create(
        name="Node", label="Node", ontology_model=base
    )
    types["applied_course"] = VertexType.objects.create(
        name="CourseElement", label="CourseElement", ontology_model=applied
    )
    types["applied_child_course"] = VertexType.objects.create(
        name="SpecialCourseElement",
        label="SpecialCourseElement",
        ontology_model=applied,
        derived_from=types["applied_course"],
    )
    types["base_shared_vertex"] = VertexType.objects.create(
        name="Shared", label="Shared base", ontology_model=base
    )
    types["applied_shared_vertex"] = VertexType.objects.create(
        name="Shared", label="Shared applied", ontology_model=applied
    )
    types["foreign_type"] = VertexType.objects.create(
        name="ForeignType", label="ForeignType", ontology_model=foreign
    )
    types["base_link"] = RelationshipType.objects.create(
        name="Link", label="Link", ontology_model=base
    )
    types["base_hierarchy"] = RelationshipType.objects.create(
        name="Hierarchy", label="Hierarchy", ontology_model=base
    )
    types["applied_link"] = RelationshipType.objects.create(
        name="Link", label="Link", ontology_model=applied
    )
    types["applied_hierarchy"] = RelationshipType.objects.create(
        name="Hierarchy", label="Hierarchy", ontology_model=applied
    )
    types["base_shared_rel"] = RelationshipType.objects.create(
        name="SharedRel", label="SharedRel base", ontology_model=base
    )
    types["applied_shared_rel"] = RelationshipType.objects.create(
        name="SharedRel", label="SharedRel applied", ontology_model=applied
    )
    types["foreign_link"] = RelationshipType.objects.create(
        name="ForeignLink", label="ForeignLink", ontology_model=foreign
    )
    return types


def create_test_ontology(
    name,
    model,
    *,
    user_id=None,
    vertices=None,
    relationships=None,
    label=None,
    description=None,
):
    ontology = Ontology.objects.create(
        name=name,
        label=label if label is not None else name,
        description=description,
        user_id=user_id,
    )
    ontology.imports.add(model)
    created_vertices = {}
    for vertex_data in vertices or []:
        vertex = Vertex.objects.create(
            ontology=ontology,
            name=vertex_data["name"],
            label=vertex_data.get("label", vertex_data["name"]),
            description=vertex_data.get("description"),
            type=vertex_data["type"],
            metadata=vertex_data.get("metadata"),
        )
        created_vertices[vertex.name] = vertex
    created_relationships = {}
    for relationship_data in relationships or []:
        relationship = Relationship.objects.create(
            ontology=ontology,
            name=relationship_data["name"],
            label=relationship_data.get("label"),
            description=relationship_data.get("description"),
            type=relationship_data["type"],
            source=created_vertices[relationship_data["source"]],
            target=created_vertices[relationship_data["target"]],
            metadata=relationship_data.get("metadata"),
        )
        created_relationships[relationship.name] = relationship
    return ontology, created_vertices, created_relationships


@contextmanager
def auth_as(user_id: int, *, username: str = "test", is_superuser: bool = False):
    from at_ontology_union.apps.union import auth

    fake_component = object()
    user_data = {"id": user_id, "username": username, "is_superuser": is_superuser}
    with patch.object(
        auth, "get_component_from_request", return_value=fake_component
    ), patch.object(
        auth, "verify_token_with_component", new=AsyncMock(return_value=user_id)
    ), patch.object(
        auth,
        "get_user_data_with_component",
        new=AsyncMock(return_value=user_data),
    ):
        yield
