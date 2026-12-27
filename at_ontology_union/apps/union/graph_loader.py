import json
import uuid
from collections import defaultdict
from dataclasses import dataclass

from rest_framework.exceptions import NotFound
from rest_framework.exceptions import ValidationError

from at_ontology.apps.ontology.models import Ontology
from at_ontology.apps.ontology.models import Relationship
from at_ontology.apps.ontology.models import Vertex
from at_ontology.apps.ontology.models import VertexPropertyAssignment
from at_ontology.apps.ontology_model.models import OntologyModel
from at_ontology.apps.ontology_model.models import VertexTypePropertyDefinition
from at_ontology_union.apps.union import service
from at_ontology_similarity import GraphEdge
from at_ontology_similarity import GraphVertex
from at_ontology_similarity import OntologyGraph


@dataclass(frozen=True)
class VertexRecord:
    id: str
    name: str
    label: str
    type_id: str
    type_name: str
    metadata: dict | None


@dataclass(frozen=True)
class RelationshipRecord:
    id: str
    source_id: str
    target_id: str
    type_id: str
    type_name: str
    name: str
    label: str | None


@dataclass
class LoadedOntology:
    ontology_id: str
    ontology_name: str
    graph: OntologyGraph
    vertices: dict[str, VertexRecord]
    relationships: dict[str, RelationshipRecord]
    imports_ids: list[str]


def _parse_uuid_or_not_found(value, message):
    try:
        return uuid.UUID(str(value))
    except (ValueError, AttributeError, TypeError) as exc:
        raise NotFound(message) from exc


def _parse_uuid_set(values: list[str]) -> set[uuid.UUID]:
    result: set[uuid.UUID] = set()
    for value in values:
        try:
            result.add(uuid.UUID(str(value)))
        except (ValueError, AttributeError, TypeError):
            continue
    return result


def _value_text(value) -> str:
    if isinstance(value, str):
        return value
    return json.dumps(value, ensure_ascii=False, sort_keys=True)


async def load_loaded_ontology(
    ontology_id: str,
    model_name: str,
    settings: service.EffectiveModelSettings,
    *,
    user_id: int | None,
    property_selection: dict[str, list[str]] | None = None,
) -> LoadedOntology:
    looked_up_id = _parse_uuid_or_not_found(ontology_id, "Онтология не найдена")
    ontology = await Ontology.objects.filter(pk=looked_up_id).afirst()
    if ontology is None:
        raise NotFound("Онтология не найдена")
    if ontology.user_id is not None and ontology.user_id != user_id:
        raise NotFound("Онтология не найдена")

    model = await OntologyModel.objects.filter(name=model_name).afirst()
    if model is None:
        raise ValidationError(
            {"ontology_model_name": f"Модель онтологии «{model_name}» не найдена"}
        )
    model_ids = await service.get_ontology_model_ids(ontology.id)
    if model.id not in model_ids:
        raise ValidationError(
            {
                "ontology_ids": (
                    f"Онтология «{ontology.name}» несовместима с моделью "
                    f"«{model_name}»"
                )
            }
        )

    vertex_type_ids = _parse_uuid_set(settings.vertex_type_ids)
    relationship_type_ids = _parse_uuid_set(settings.effective_relationship_type_ids)

    vertices: dict[str, VertexRecord] = {}
    graph_vertices: dict[str, GraphVertex] = {}
    async for row in Vertex.objects.filter(
        ontology_id=ontology.id, type_id__in=vertex_type_ids
    ).values("id", "name", "label", "type_id", "type__name", "metadata"):
        vertex_id = str(row["id"])
        record = VertexRecord(
            id=vertex_id,
            name=row["name"],
            label=row["label"] or row["name"] or "",
            type_id=str(row["type_id"]),
            type_name=row["type__name"],
            metadata=row["metadata"],
        )
        vertices[vertex_id] = record
        graph_vertices[vertex_id] = GraphVertex(
            id=vertex_id,
            label=record.label,
            name=record.name,
            vertex_type=record.type_id,
        )

    selection = property_selection or {}
    if selection and graph_vertices:
        selected_definition_ids = sorted(
            {
                uuid.UUID(definition_id)
                for definition_ids in selection.values()
                for definition_id in definition_ids
            }
        )
        definition_names: dict[str, str] = {}
        async for row in VertexTypePropertyDefinition.objects.filter(
            pk__in=selected_definition_ids
        ).values("id", "name"):
            definition_names[str(row["id"])] = row["name"]
        assignments: dict[str, dict[str, list[str]]] = defaultdict(
            lambda: defaultdict(list)
        )
        async for row in VertexPropertyAssignment.objects.filter(
            vertex_id__in=set(vertices), definition_id__in=selected_definition_ids
        ).values("vertex_id", "definition_id", "value"):
            vertex_id = str(row["vertex_id"])
            definition_id = str(row["definition_id"])
            value = row["value"]
            if isinstance(value, str) and value == "":
                continue
            assignments[vertex_id][definition_id].append(_value_text(value))
        for vertex_id, record in vertices.items():
            definition_ids = selection.get(record.type_id)
            if not definition_ids:
                continue
            blocks: list[str] = []
            vertex_assignments = assignments.get(vertex_id, {})
            for definition_id in definition_ids:
                values = sorted(vertex_assignments.get(definition_id, []))
                if not values:
                    continue
                name = definition_names.get(definition_id, "")
                blocks.append(f"{name}: {', '.join(values)}")
            existing = graph_vertices[vertex_id]
            graph_vertices[vertex_id] = GraphVertex(
                id=existing.id,
                label=existing.label,
                name=existing.name,
                vertex_type=existing.vertex_type,
                profile_text="; ".join(blocks),
            )

    relationships: dict[str, RelationshipRecord] = {}
    graph_edges: list[GraphEdge] = []
    if graph_vertices:
        selected_ids = set(graph_vertices)
        async for row in Relationship.objects.filter(
            ontology_id=ontology.id,
            type_id__in=relationship_type_ids,
            source_id__in=selected_ids,
            target_id__in=selected_ids,
        ).values(
            "id",
            "name",
            "label",
            "type_id",
            "type__name",
            "source_id",
            "target_id",
        ):
            relationship_id = str(row["id"])
            record = RelationshipRecord(
                id=relationship_id,
                source_id=str(row["source_id"]),
                target_id=str(row["target_id"]),
                type_id=str(row["type_id"]),
                type_name=row["type__name"],
                name=row["name"],
                label=row["label"],
            )
            relationships[relationship_id] = record
            graph_edges.append(
                GraphEdge(
                    id=relationship_id,
                    source_id=record.source_id,
                    target_id=record.target_id,
                    relationship_type=record.type_id,
                    label=record.label,
                )
            )

    imports: list[tuple[str, str]] = []
    async for imported in ontology.imports.all():
        imports.append((imported.name, str(imported.id)))
    imports.sort(key=lambda item: item[0])

    graph = OntologyGraph(
        vertices=graph_vertices,
        edges=graph_edges,
        hierarchy_relationship_type=settings.hierarchy_relationship_type_id,
    )
    return LoadedOntology(
        ontology_id=str(ontology.id),
        ontology_name=ontology.name,
        graph=graph,
        vertices=vertices,
        relationships=relationships,
        imports_ids=[model_id for _name, model_id in imports],
    )
