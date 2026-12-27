import uuid
from collections import defaultdict

from django.db import transaction

from at_ontology.apps.ontology.models import Ontology
from at_ontology.apps.ontology.models import Relationship
from at_ontology.apps.ontology.models import RelationshipArtifactAssignment
from at_ontology.apps.ontology.models import RelationshipPropertyAssignment
from at_ontology.apps.ontology.models import Vertex
from at_ontology.apps.ontology.models import VertexArtifactAssignment
from at_ontology.apps.ontology.models import VertexPropertyAssignment
from at_ontology.apps.ontology_model.models import OntologyModel
from at_ontology.apps.ontology_model.models import RelationshipType
from at_ontology.apps.ontology_model.models import RelationshipTypeArtifactDefinition
from at_ontology.apps.ontology_model.models import (
    RelationshipTypePropertyDefinition,
)
from at_ontology.apps.ontology_model.models import VertexType
from at_ontology.apps.ontology_model.models import VertexTypeArtifactDefinition
from at_ontology.apps.ontology_model.models import VertexTypePropertyDefinition
from at_ontology_union.apps.union.graph_loader import LoadedOntology
from at_ontology_union.apps.union.merge import OperationResult

USING = "ontology"


def _unique_name(base_name: str, used_names: set[str]) -> str:
    if base_name not in used_names:
        used_names.add(base_name)
        return base_name
    candidate = f"{base_name}_2"
    counter = 3
    while candidate in used_names:
        candidate = f"{base_name}_{counter}"
        counter += 1
    used_names.add(candidate)
    return candidate


def _collect_type_ids(type_model, type_id: uuid.UUID) -> list[uuid.UUID]:
    result: list[uuid.UUID] = []
    seen: set[uuid.UUID] = set()
    current = type_id
    while current is not None and current not in seen:
        seen.add(current)
        result.append(current)
        row = (
            type_model.objects.using(USING)
            .filter(pk=current)
            .values("derived_from_id")
            .first()
        )
        if row is None:
            break
        current = row["derived_from_id"]
    return result


def _allowed_definition_ids(
    definition_model, type_field: str, type_model, type_id: uuid.UUID
) -> set[uuid.UUID]:
    type_ids = _collect_type_ids(type_model, type_id)
    return set(
        definition_model.objects.using(USING)
        .filter(**{f"{type_field}__in": type_ids})
        .values_list("id", flat=True)
    )


def _bulk_create_vertices(vertices: list[Vertex]) -> None:
    Vertex.objects.using(USING).bulk_create(vertices)


def _bulk_create_relationships(relationships: list[Relationship]) -> None:
    Relationship.objects.using(USING).bulk_create(relationships)


def _bulk_create_objects(model, objects: list) -> None:
    if objects:
        model.objects.using(USING).bulk_create(objects)


def _group_by(queryset, field_name: str) -> dict[str, list]:
    grouped: dict[str, list] = defaultdict(list)
    for item in queryset:
        grouped[str(getattr(item, field_name))].append(item)
    return grouped


def _copy_property_assignments(
    *,
    result_pairs: list[tuple[str, uuid.UUID, list[str], set[uuid.UUID]]],
    source_assignments: dict[str, list],
    assignment_model,
    owner_field: str,
) -> list:
    created = []
    for _result_owner_id, new_owner_id, source_ids, allowed_definition_ids in result_pairs:
        present_definition_ids: set[uuid.UUID] = set()
        for source_id in source_ids:
            grouped: dict[uuid.UUID, list] = defaultdict(list)
            for assignment in source_assignments.get(source_id, []):
                if assignment.definition_id not in allowed_definition_ids:
                    continue
                grouped[assignment.definition_id].append(assignment)
            for definition_id, assignments in grouped.items():
                if definition_id in present_definition_ids:
                    continue
                present_definition_ids.add(definition_id)
                for assignment in assignments:
                    created.append(
                        assignment_model(
                            id=uuid.uuid4(),
                            **{f"{owner_field}_id": new_owner_id},
                            definition_id=definition_id,
                            value=assignment.value,
                        )
                    )
    return created


def _copy_artifact_assignments(
    *,
    result_pairs: list[tuple[str, uuid.UUID, list[str], set[uuid.UUID]]],
    source_assignments: dict[str, list],
    assignment_model,
    owner_field: str,
) -> list:
    created = []
    for _result_owner_id, new_owner_id, source_ids, allowed_definition_ids in result_pairs:
        present_keys: set[tuple[uuid.UUID, str]] = set()
        for source_id in source_ids:
            grouped: dict[tuple[uuid.UUID, str], list] = defaultdict(list)
            for assignment in source_assignments.get(source_id, []):
                if assignment.definition_id not in allowed_definition_ids:
                    continue
                key = (assignment.definition_id, assignment.path or "")
                grouped[key].append(assignment)
            for key, assignments in grouped.items():
                if key in present_keys:
                    continue
                present_keys.add(key)
                for assignment in assignments:
                    content = assignment.content
                    if content is not None and not isinstance(content, bytes):
                        content = bytes(content)
                    created.append(
                        assignment_model(
                            id=uuid.uuid4(),
                            **{f"{owner_field}_id": new_owner_id},
                            definition_id=assignment.definition_id,
                            path=assignment.path,
                            content=content,
                        )
                    )
    return created


def save_result_as_ontology_sync(
    result: OperationResult,
    loaded: list[LoadedOntology],
    *,
    name: str,
    label: str | None,
    description: str | None,
    is_public: bool,
    user_id: int | None,
) -> Ontology:
    source_vertex_ids = {
        uuid.UUID(source.entity_id)
        for vertex in result.vertices
        for source in vertex.sources
    }
    source_relationship_ids = {
        uuid.UUID(source.entity_id)
        for edge in result.edges
        for source in edge.sources
    }
    source_vertices = {
        str(vertex.id): vertex
        for vertex in Vertex.objects.using(USING).filter(pk__in=source_vertex_ids)
    }
    source_relationships = {
        str(relationship.id): relationship
        for relationship in Relationship.objects.using(USING).filter(
            pk__in=source_relationship_ids
        )
    }
    source_vertex_props = _group_by(
        VertexPropertyAssignment.objects.using(USING).filter(
            vertex_id__in=source_vertex_ids
        ),
        "vertex_id",
    )
    source_vertex_artifacts = _group_by(
        VertexArtifactAssignment.objects.using(USING).filter(
            vertex_id__in=source_vertex_ids
        ),
        "vertex_id",
    )
    source_relationship_props = _group_by(
        RelationshipPropertyAssignment.objects.using(USING).filter(
            relationship_id__in=source_relationship_ids
        ),
        "relationship_id",
    )
    source_relationship_artifacts = _group_by(
        RelationshipArtifactAssignment.objects.using(USING).filter(
            relationship_id__in=source_relationship_ids
        ),
        "relationship_id",
    )
    vertex_allowed_props: dict[uuid.UUID, set[uuid.UUID]] = {}
    vertex_allowed_artifacts: dict[uuid.UUID, set[uuid.UUID]] = {}
    relationship_allowed_props: dict[uuid.UUID, set[uuid.UUID]] = {}
    relationship_allowed_artifacts: dict[uuid.UUID, set[uuid.UUID]] = {}
    imports_ids = sorted({value for item in loaded for value in item.imports_ids})
    import_models = list(OntologyModel.objects.using(USING).filter(pk__in=imports_ids))

    with transaction.atomic(using=USING):
        ontology = Ontology.objects.using(USING).create(
            name=name.strip(),
            label=label,
            description=description,
            user_id=None if is_public else user_id,
        )
        if import_models:
            ontology.imports.add(*import_models)

        result_vertex_ids: dict[str, uuid.UUID] = {}
        new_vertices: list[Vertex] = []
        for result_vertex in result.vertices:
            new_id = uuid.uuid4()
            result_vertex_ids[result_vertex.id] = new_id
            primary_source_id = (
                result_vertex.sources[0].entity_id if result_vertex.sources else None
            )
            primary_source = source_vertices.get(primary_source_id)
            new_vertices.append(
                Vertex(
                    id=new_id,
                    ontology_id=ontology.id,
                    name=result_vertex.name,
                    label=result_vertex.label,
                    description=(
                        primary_source.description if primary_source is not None else None
                    ),
                    type_id=uuid.UUID(result_vertex.vertex_type_id),
                    metadata=result_vertex.metadata,
                )
            )
        _bulk_create_vertices(new_vertices)

        used_relationship_names: set[str] = set()
        result_edge_ids: dict[str, uuid.UUID] = {}
        new_relationships: list[Relationship] = []
        for result_edge in result.edges:
            new_id = uuid.uuid4()
            result_edge_ids[result_edge.id] = new_id
            primary_source_id = (
                result_edge.sources[0].entity_id if result_edge.sources else None
            )
            primary_source = source_relationships.get(primary_source_id)
            new_relationships.append(
                Relationship(
                    id=new_id,
                    ontology_id=ontology.id,
                    name=_unique_name(result_edge.name, used_relationship_names),
                    label=result_edge.label,
                    description=(
                        primary_source.description if primary_source is not None else None
                    ),
                    type_id=uuid.UUID(result_edge.relationship_type_id),
                    source_id=result_vertex_ids[result_edge.source_id],
                    target_id=result_vertex_ids[result_edge.target_id],
                    metadata=(
                        primary_source.metadata if primary_source is not None else None
                    ),
                )
            )
        _bulk_create_relationships(new_relationships)

        vertex_property_objects = []
        vertex_artifact_objects = []
        for result_vertex in result.vertices:
            type_id = uuid.UUID(result_vertex.vertex_type_id)
            if type_id not in vertex_allowed_props:
                vertex_allowed_props[type_id] = _allowed_definition_ids(
                    VertexTypePropertyDefinition,
                    "vertex_type_id",
                    VertexType,
                    type_id,
                )
                vertex_allowed_artifacts[type_id] = _allowed_definition_ids(
                    VertexTypeArtifactDefinition,
                    "vertex_type_id",
                    VertexType,
                    type_id,
                )
            source_ids = [source.entity_id for source in result_vertex.sources]
            vertex_property_objects.extend(
                _copy_property_assignments(
                    result_pairs=[
                        (
                            result_vertex.id,
                            result_vertex_ids[result_vertex.id],
                            source_ids,
                            vertex_allowed_props[type_id],
                        )
                    ],
                    source_assignments=source_vertex_props,
                    assignment_model=VertexPropertyAssignment,
                    owner_field="vertex",
                )
            )
            vertex_artifact_objects.extend(
                _copy_artifact_assignments(
                    result_pairs=[
                        (
                            result_vertex.id,
                            result_vertex_ids[result_vertex.id],
                            source_ids,
                            vertex_allowed_artifacts[type_id],
                        )
                    ],
                    source_assignments=source_vertex_artifacts,
                    assignment_model=VertexArtifactAssignment,
                    owner_field="vertex",
                )
            )
        _bulk_create_objects(VertexPropertyAssignment, vertex_property_objects)
        _bulk_create_objects(VertexArtifactAssignment, vertex_artifact_objects)

        relationship_property_objects = []
        relationship_artifact_objects = []
        for result_edge in result.edges:
            type_id = uuid.UUID(result_edge.relationship_type_id)
            if type_id not in relationship_allowed_props:
                relationship_allowed_props[type_id] = _allowed_definition_ids(
                    RelationshipTypePropertyDefinition,
                    "relationship_type_id",
                    RelationshipType,
                    type_id,
                )
                relationship_allowed_artifacts[type_id] = _allowed_definition_ids(
                    RelationshipTypeArtifactDefinition,
                    "relationship_type_id",
                    RelationshipType,
                    type_id,
                )
            source_ids = [source.entity_id for source in result_edge.sources]
            relationship_property_objects.extend(
                _copy_property_assignments(
                    result_pairs=[
                        (
                            result_edge.id,
                            result_edge_ids[result_edge.id],
                            source_ids,
                            relationship_allowed_props[type_id],
                        )
                    ],
                    source_assignments=source_relationship_props,
                    assignment_model=RelationshipPropertyAssignment,
                    owner_field="relationship",
                )
            )
            relationship_artifact_objects.extend(
                _copy_artifact_assignments(
                    result_pairs=[
                        (
                            result_edge.id,
                            result_edge_ids[result_edge.id],
                            source_ids,
                            relationship_allowed_artifacts[type_id],
                        )
                    ],
                    source_assignments=source_relationship_artifacts,
                    assignment_model=RelationshipArtifactAssignment,
                    owner_field="relationship",
                )
            )
        _bulk_create_objects(
            RelationshipPropertyAssignment, relationship_property_objects
        )
        _bulk_create_objects(
            RelationshipArtifactAssignment, relationship_artifact_objects
        )
    return ontology
