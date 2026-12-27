import uuid
from collections import defaultdict
from dataclasses import dataclass
from dataclasses import field

from at_ontology_union.apps.union.graph_loader import LoadedOntology
from at_ontology_union.apps.union.graph_loader import VertexRecord
from at_ontology_union.apps.union.service import EffectiveModelSettings
from at_ontology_similarity import GraphEdge
from at_ontology_similarity import GraphVertex
from at_ontology_similarity import MatchingConfig
from at_ontology_similarity import OntologyGraph
from at_ontology_similarity import match_ontologies


@dataclass(frozen=True)
class SourceRef:
    ontology_id: str
    entity_id: str


@dataclass
class ResultVertex:
    id: str
    name: str
    label: str | None
    vertex_type_id: str
    vertex_type_name: str
    metadata: dict | None
    sources: list[SourceRef] = field(default_factory=list)
    similarity: float = 0.0
    profile_text: str | None = None


@dataclass
class ResultEdge:
    id: str
    source_id: str
    target_id: str
    relationship_type_id: str
    relationship_type_name: str
    name: str
    label: str | None
    sources: list[SourceRef] = field(default_factory=list)


@dataclass
class MatchInfo:
    vertex_a_id: str
    vertex_b_id: str
    vertex_a_label: str
    vertex_b_label: str
    score: float
    initial_score: float
    kind: str


@dataclass
class OperationResult:
    operation: str
    mode: str
    hierarchy_relationship_type_id: str | None
    hierarchy_relationship_type_name: str | None
    vertices: list[ResultVertex]
    edges: list[ResultEdge]
    matches: list[MatchInfo]
    tree: list[dict] | None
    stats: dict
    warnings: list[str]
    vertex_sources: dict[str, list[SourceRef]]
    edge_sources: dict[str, list[SourceRef]]


@dataclass(frozen=True)
class _VertexView:
    id: str
    name: str
    label: str
    type_id: str
    metadata: dict | None
    display_label: str


def _normalize_label(value: str | None) -> str:
    return (value or "").strip().casefold()


def _view_from_record(record: VertexRecord) -> _VertexView:
    return _VertexView(
        id=record.id,
        name=record.name,
        label=record.label,
        type_id=record.type_id,
        metadata=record.metadata,
        display_label=record.label or record.name,
    )


def _view_from_result(vertex: ResultVertex) -> _VertexView:
    label = vertex.label or vertex.name
    return _VertexView(
        id=vertex.id,
        name=vertex.name,
        label=vertex.label or "",
        type_id=vertex.vertex_type_id,
        metadata=vertex.metadata,
        display_label=label,
    )


def _exact_pairs(
    views_a: dict[str, _VertexView], views_b: dict[str, _VertexView]
) -> list[tuple[str, str, float, float, str]]:
    used_a: set[str] = set()
    used_b: set[str] = set()
    pairs: list[tuple[str, str, float, float, str]] = []
    legacy_a: dict[object, list[str]] = defaultdict(list)
    legacy_b: dict[object, list[str]] = defaultdict(list)
    for vertex_id in sorted(views_a):
        view = views_a[vertex_id]
        if isinstance(view.metadata, dict):
            legacy_id = view.metadata.get("legacy_db_id")
            if legacy_id is not None:
                legacy_a[legacy_id].append(vertex_id)
    for vertex_id in sorted(views_b):
        view = views_b[vertex_id]
        if isinstance(view.metadata, dict):
            legacy_id = view.metadata.get("legacy_db_id")
            if legacy_id is not None:
                legacy_b[legacy_id].append(vertex_id)
    for legacy_id in sorted(legacy_a, key=str):
        ids_a = legacy_a[legacy_id]
        ids_b = legacy_b.get(legacy_id, [])
        if len(ids_a) != 1 or len(ids_b) != 1:
            continue
        vertex_a_id, vertex_b_id = ids_a[0], ids_b[0]
        if vertex_a_id in used_a or vertex_b_id in used_b:
            continue
        if views_a[vertex_a_id].type_id != views_b[vertex_b_id].type_id:
            continue
        used_a.add(vertex_a_id)
        used_b.add(vertex_b_id)
        pairs.append((vertex_a_id, vertex_b_id, 1.0, 1.0, "exact"))

    groups_a: dict[tuple[str, str], list[str]] = defaultdict(list)
    groups_b: dict[tuple[str, str], list[str]] = defaultdict(list)
    for vertex_id in sorted(views_a):
        if vertex_id in used_a:
            continue
        view = views_a[vertex_id]
        key = (view.type_id, _normalize_label(view.label or view.name))
        if key[1]:
            groups_a[key].append(vertex_id)
    for vertex_id in sorted(views_b):
        if vertex_id in used_b:
            continue
        view = views_b[vertex_id]
        key = (view.type_id, _normalize_label(view.label or view.name))
        if key[1]:
            groups_b[key].append(vertex_id)
    for key in sorted(groups_a):
        ids_a = groups_a[key]
        ids_b = groups_b.get(key, [])
        if len(ids_a) != 1 or len(ids_b) != 1:
            continue
        vertex_a_id, vertex_b_id = ids_a[0], ids_b[0]
        if vertex_a_id in used_a or vertex_b_id in used_b:
            continue
        used_a.add(vertex_a_id)
        used_b.add(vertex_b_id)
        pairs.append((vertex_a_id, vertex_b_id, 1.0, 1.0, "exact"))
    pairs.sort(key=lambda item: (item[0], item[1]))
    return pairs


def find_exact_matches(
    loaded_a: LoadedOntology, loaded_b: LoadedOntology
) -> list[MatchInfo]:
    views_a = {
        vertex_id: _view_from_record(record)
        for vertex_id, record in loaded_a.vertices.items()
    }
    views_b = {
        vertex_id: _view_from_record(record)
        for vertex_id, record in loaded_b.vertices.items()
    }
    return [
        MatchInfo(
            vertex_a_id=vertex_a_id,
            vertex_b_id=vertex_b_id,
            vertex_a_label=views_a[vertex_a_id].display_label,
            vertex_b_label=views_b[vertex_b_id].display_label,
            score=score,
            initial_score=initial_score,
            kind=kind,
        )
        for vertex_a_id, vertex_b_id, score, initial_score, kind in _exact_pairs(
            views_a, views_b
        )
    ]


def _copy_result_vertex(
    vertex: ResultVertex,
    *,
    sources: list[SourceRef] | None = None,
    similarity: float | None = None,
) -> ResultVertex:
    return ResultVertex(
        id=vertex.id,
        name=vertex.name,
        label=vertex.label,
        vertex_type_id=vertex.vertex_type_id,
        vertex_type_name=vertex.vertex_type_name,
        metadata=vertex.metadata,
        sources=list(vertex.sources) if sources is None else list(sources),
        similarity=vertex.similarity if similarity is None else similarity,
        profile_text=vertex.profile_text,
    )


def _copy_result_edge(
    edge: ResultEdge, *, sources: list[SourceRef] | None = None
) -> ResultEdge:
    return ResultEdge(
        id=edge.id,
        source_id=edge.source_id,
        target_id=edge.target_id,
        relationship_type_id=edge.relationship_type_id,
        relationship_type_name=edge.relationship_type_name,
        name=edge.name,
        label=edge.label,
        sources=list(edge.sources) if sources is None else list(sources),
    )


def _unique_name(base_name: str, used_names: set[str]) -> str:
    if base_name not in used_names:
        used_names.add(base_name)
        return base_name
    candidate = f"{base_name}_b"
    counter = 2
    while candidate in used_names:
        candidate = f"{base_name}_b{counter}"
        counter += 1
    used_names.add(candidate)
    return candidate


def _new_id() -> str:
    return str(uuid.uuid4())


def _hierarchy_type_name(
    settings: EffectiveModelSettings, loaded: list[LoadedOntology]
) -> str | None:
    if settings.hierarchy_relationship_type_name:
        return settings.hierarchy_relationship_type_name
    hierarchy_id = settings.hierarchy_relationship_type_id
    if not hierarchy_id:
        return None
    for loaded_ontology in loaded:
        for record in loaded_ontology.relationships.values():
            if record.type_id == hierarchy_id:
                return record.type_name
    return None


def _initial_accumulator(
    loaded: LoadedOntology,
) -> tuple[dict[str, ResultVertex], dict[str, ResultEdge]]:
    vertices: dict[str, ResultVertex] = {}
    mapping: dict[str, str] = {}
    for record in sorted(
        loaded.vertices.values(), key=lambda item: (item.name, item.id)
    ):
        result_id = _new_id()
        mapping[record.id] = result_id
        graph_vertex = loaded.graph.vertices.get(record.id)
        vertices[result_id] = ResultVertex(
            id=result_id,
            name=record.name,
            label=record.label,
            vertex_type_id=record.type_id,
            vertex_type_name=record.type_name,
            metadata=record.metadata,
            sources=[SourceRef(loaded.ontology_id, record.id)],
            similarity=0.0,
            profile_text=graph_vertex.profile_text if graph_vertex is not None else None,
        )
    edges: dict[str, ResultEdge] = {}
    for record in sorted(loaded.relationships.values(), key=lambda item: item.id):
        if record.source_id not in mapping or record.target_id not in mapping:
            continue
        edge_id = _new_id()
        edges[edge_id] = ResultEdge(
            id=edge_id,
            source_id=mapping[record.source_id],
            target_id=mapping[record.target_id],
            relationship_type_id=record.type_id,
            relationship_type_name=record.type_name,
            name=record.name,
            label=record.label,
            sources=[SourceRef(loaded.ontology_id, record.id)],
        )
    return vertices, edges


def _remaining_graph_a(
    vertices: dict[str, ResultVertex],
    edges: dict[str, ResultEdge],
    remaining_ids: set[str],
    hierarchy_id: str | None,
) -> OntologyGraph:
    graph_vertices = {
        vertex_id: GraphVertex(
            id=vertex_id,
            label=vertex.label or vertex.name,
            name=vertex.name,
            vertex_type=vertex.vertex_type_id,
            profile_text=vertex.profile_text,
        )
        for vertex_id, vertex in vertices.items()
        if vertex_id in remaining_ids
    }
    graph_edges = [
        GraphEdge(
            id=edge.id,
            source_id=edge.source_id,
            target_id=edge.target_id,
            relationship_type=edge.relationship_type_id,
            label=edge.label,
        )
        for edge in edges.values()
        if edge.source_id in remaining_ids and edge.target_id in remaining_ids
    ]
    return OntologyGraph(
        vertices=graph_vertices,
        edges=graph_edges,
        hierarchy_relationship_type=hierarchy_id,
    )


def _remaining_graph_b(
    loaded: LoadedOntology,
    remaining_ids: set[str],
    hierarchy_id: str | None,
) -> OntologyGraph:
    graph_vertices = {
        vertex_id: GraphVertex(
            id=vertex_id,
            label=record.label or record.name,
            name=record.name,
            vertex_type=record.type_id,
            profile_text=(
                loaded.graph.vertices[vertex_id].profile_text
                if vertex_id in loaded.graph.vertices
                else None
            ),
        )
        for vertex_id, record in loaded.vertices.items()
        if vertex_id in remaining_ids
    }
    graph_edges = [
        GraphEdge(
            id=edge.id,
            source_id=edge.source_id,
            target_id=edge.target_id,
            relationship_type=edge.relationship_type,
            label=edge.label,
        )
        for edge in loaded.graph.edges
        if edge.source_id in remaining_ids and edge.target_id in remaining_ids
    ]
    return OntologyGraph(
        vertices=graph_vertices,
        edges=graph_edges,
        hierarchy_relationship_type=hierarchy_id,
    )


def _merge_step_union(
    acc_vertices: dict[str, ResultVertex],
    acc_edges: dict[str, ResultEdge],
    loaded_b: LoadedOntology,
    settings: EffectiveModelSettings,
    *,
    min_score: float,
) -> tuple[dict[str, ResultVertex], dict[str, ResultEdge], list[MatchInfo]]:
    views_a = {
        vertex_id: _view_from_result(vertex)
        for vertex_id, vertex in acc_vertices.items()
    }
    views_b = {
        vertex_id: _view_from_record(record)
        for vertex_id, record in loaded_b.vertices.items()
    }
    exact_pairs = _exact_pairs(views_a, views_b)
    matched_a = {pair[0] for pair in exact_pairs}
    matched_b = {pair[1] for pair in exact_pairs}
    steps_matches: list[MatchInfo] = [
        MatchInfo(
            vertex_a_id=vertex_a_id,
            vertex_b_id=vertex_b_id,
            vertex_a_label=views_a[vertex_a_id].display_label,
            vertex_b_label=views_b[vertex_b_id].display_label,
            score=score,
            initial_score=initial_score,
            kind=kind,
        )
        for vertex_a_id, vertex_b_id, score, initial_score, kind in exact_pairs
    ]
    remaining_a_ids = set(acc_vertices) - matched_a
    remaining_b_ids = set(loaded_b.vertices) - matched_b
    if remaining_a_ids and remaining_b_ids:
        graph_a = _remaining_graph_a(
            acc_vertices, acc_edges, remaining_a_ids, settings.hierarchy_relationship_type_id
        )
        graph_b = _remaining_graph_b(
            loaded_b, remaining_b_ids, settings.hierarchy_relationship_type_id
        )
        sf_matches = match_ontologies(
            graph_a,
            graph_b,
            MatchingConfig(min_score=min_score, match_same_vertex_type=True),
        )
        for match in sf_matches:
            matched_a.add(match.vertex_a_id)
            matched_b.add(match.vertex_b_id)
            steps_matches.append(
                MatchInfo(
                    vertex_a_id=match.vertex_a_id,
                    vertex_b_id=match.vertex_b_id,
                    vertex_a_label=views_a[match.vertex_a_id].display_label,
                    vertex_b_label=views_b[match.vertex_b_id].display_label,
                    score=match.score,
                    initial_score=match.initial_score,
                    kind="similar",
                )
            )

    b_mapping: dict[str, str] = {}
    score_by_a: dict[str, float] = {}
    for match in steps_matches:
        b_mapping[match.vertex_b_id] = match.vertex_a_id
        score_by_a[match.vertex_a_id] = match.score
    source_ref_b = lambda entity_id: SourceRef(loaded_b.ontology_id, entity_id)

    used_names = {vertex.name for vertex in acc_vertices.values()}
    new_vertices: dict[str, ResultVertex] = {}
    for vertex_id, vertex in acc_vertices.items():
        if vertex_id in score_by_a:
            new_vertices[vertex_id] = _copy_result_vertex(
                vertex,
                sources=list(vertex.sources)
                + [
                    source_ref_b(b_id)
                    for b_id, a_id in b_mapping.items()
                    if a_id == vertex_id
                ],
                similarity=score_by_a[vertex_id],
            )
        else:
            new_vertices[vertex_id] = vertex
    for vertex_id in sorted(loaded_b.vertices):
        if vertex_id in b_mapping:
            continue
        record = loaded_b.vertices[vertex_id]
        result_id = _new_id()
        b_mapping[vertex_id] = result_id
        graph_vertex = loaded_b.graph.vertices.get(vertex_id)
        new_vertices[result_id] = ResultVertex(
            id=result_id,
            name=_unique_name(record.name, used_names),
            label=record.label,
            vertex_type_id=record.type_id,
            vertex_type_name=record.type_name,
            metadata=record.metadata,
            sources=[source_ref_b(vertex_id)],
            similarity=0.0,
            profile_text=graph_vertex.profile_text if graph_vertex is not None else None,
        )

    new_edges: dict[str, ResultEdge] = {
        edge_id: _copy_result_edge(edge) for edge_id, edge in acc_edges.items()
    }
    key_to_edge_id = {
        (edge.source_id, edge.target_id, edge.relationship_type_id): edge_id
        for edge_id, edge in new_edges.items()
    }
    used_edge_names = {edge.name for edge in new_edges.values()}
    for relationship in sorted(
        loaded_b.relationships.values(), key=lambda item: item.id
    ):
        source_id = b_mapping.get(relationship.source_id)
        target_id = b_mapping.get(relationship.target_id)
        if source_id is None or target_id is None:
            continue
        key = (source_id, target_id, relationship.type_id)
        existing_id = key_to_edge_id.get(key)
        if existing_id is not None:
            existing = new_edges[existing_id]
            new_edges[existing_id] = _copy_result_edge(
                existing,
                sources=list(existing.sources) + [source_ref_b(relationship.id)],
            )
            continue
        edge_id = _new_id()
        new_edges[edge_id] = ResultEdge(
            id=edge_id,
            source_id=source_id,
            target_id=target_id,
            relationship_type_id=relationship.type_id,
            relationship_type_name=relationship.type_name,
            name=_unique_name(relationship.name, used_edge_names),
            label=relationship.label,
            sources=[source_ref_b(relationship.id)],
        )
        key_to_edge_id[key] = edge_id
    return new_vertices, new_edges, steps_matches


def build_tree(result: OperationResult) -> tuple[list[dict] | None, list[str]]:
    if result.mode != "hierarchy":
        return None, []
    hierarchy_id = result.hierarchy_relationship_type_id
    if not hierarchy_id:
        return None, []
    vertices = {vertex.id: vertex for vertex in result.vertices}
    warnings: list[str] = []
    parents: dict[str, list[str]] = defaultdict(list)
    for edge in result.edges:
        if edge.relationship_type_id != hierarchy_id:
            continue
        if edge.source_id not in vertices or edge.target_id not in vertices:
            warnings.append(
                f"Иерархическая связь {edge.id} пропущена: неизвестный конец"
            )
            continue
        if edge.source_id == edge.target_id:
            warnings.append(f"Иерархическая связь {edge.id} образует петлю и пропущена")
            continue
        if edge.source_id not in parents[edge.target_id]:
            parents[edge.target_id].append(edge.source_id)

    def sort_key(vertex_id: str) -> tuple[str, str, str]:
        vertex = vertices[vertex_id]
        return ((vertex.label or vertex.name or "").casefold(), vertex.name or "", vertex_id)

    chosen_parent: dict[str, str | None] = {}
    for child_id, parent_ids in parents.items():
        ordered_parents = sorted(parent_ids, key=sort_key)
        if len(ordered_parents) > 1:
            child_label = vertices[child_id].label or vertices[child_id].name
            warnings.append(
                f"Вершина «{child_label}» имеет несколько родителей; выбран первый"
            )
        chosen_parent[child_id] = ordered_parents[0]

    for start_id in sorted(vertices, key=sort_key):
        visited: list[str] = []
        visited_set: set[str] = set()
        current: str | None = start_id
        while current is not None:
            if current in visited_set:
                cycle_start = visited.index(current)
                cycle_nodes = visited[cycle_start:]
                break_node = sorted(cycle_nodes, key=sort_key)[0]
                warnings.append(
                    f"Обнаружен цикл иерархии; вершина «"
                    f"{(vertices[break_node].label or vertices[break_node].name)}"
                    "» сделана корнем"
                )
                chosen_parent[break_node] = None
                break
            visited.append(current)
            visited_set.add(current)
            current = chosen_parent.get(current)

    children: dict[str, list[str]] = defaultdict(list)
    roots: list[str] = []
    for vertex_id in vertices:
        parent_id = chosen_parent.get(vertex_id)
        if parent_id is None:
            roots.append(vertex_id)
        else:
            children[parent_id].append(vertex_id)

    def make_node(vertex_id: str) -> dict:
        vertex = vertices[vertex_id]
        return {
            "id": vertex.id,
            "name": vertex.name,
            "label": vertex.label,
            "vertex_type_id": vertex.vertex_type_id,
            "vertex_type_name": vertex.vertex_type_name,
            "children": [
                make_node(child_id)
                for child_id in sorted(children.get(vertex_id, []), key=sort_key)
            ],
        }

    tree = [make_node(root_id) for root_id in sorted(roots, key=sort_key)]
    return tree, warnings


def run_union(
    loaded: list[LoadedOntology],
    settings: EffectiveModelSettings,
    *,
    min_score: float | None = None,
) -> OperationResult:
    if not loaded:
        raise ValueError("At least one ontology is required")
    threshold = 0.85 if min_score is None else min_score
    hierarchy_id = settings.hierarchy_relationship_type_id
    acc_vertices, acc_edges = _initial_accumulator(loaded[0])
    all_matches: list[MatchInfo] = []
    for loaded_b in loaded[1:]:
        acc_vertices, acc_edges, step_matches = _merge_step_union(
            acc_vertices,
            acc_edges,
            loaded_b,
            settings,
            min_score=threshold,
        )
        all_matches.extend(step_matches)
    vertices = list(acc_vertices.values())
    edges = list(acc_edges.values())
    stats = {
        "vertices": len(vertices),
        "edges": len(edges),
        "matches": len(all_matches),
        "exact_matches": sum(1 for match in all_matches if match.kind == "exact"),
        "similar_matches": sum(1 for match in all_matches if match.kind == "similar"),
        "source_ontologies": len(loaded),
    }
    result = OperationResult(
        operation="union",
        mode=settings.mode,
        hierarchy_relationship_type_id=hierarchy_id,
        hierarchy_relationship_type_name=_hierarchy_type_name(settings, loaded),
        vertices=vertices,
        edges=edges,
        matches=all_matches,
        tree=None,
        stats=stats,
        warnings=[],
        vertex_sources={vertex.id: list(vertex.sources) for vertex in vertices},
        edge_sources={edge.id: list(edge.sources) for edge in edges},
    )
    tree, warnings = build_tree(result)
    result.tree = tree
    result.warnings.extend(warnings)
    return result


def serialize_operation_result(result) -> dict:
    def source_dict(source):
        return {
            "ontology_id": source.ontology_id,
            "entity_id": source.entity_id,
        }

    return {
        "operation": result.operation,
        "mode": result.mode,
        "hierarchy_relationship_type_id": result.hierarchy_relationship_type_id,
        "hierarchy_relationship_type_name": result.hierarchy_relationship_type_name,
        "vertices": [
            {
                "id": vertex.id,
                "name": vertex.name,
                "label": vertex.label,
                "vertex_type_id": vertex.vertex_type_id,
                "vertex_type_name": vertex.vertex_type_name,
                "similarity": vertex.similarity,
                "sources": [source_dict(source) for source in vertex.sources],
            }
            for vertex in result.vertices
        ],
        "edges": [
            {
                "id": edge.id,
                "source_id": edge.source_id,
                "target_id": edge.target_id,
                "relationship_type_id": edge.relationship_type_id,
                "relationship_type_name": edge.relationship_type_name,
                "name": edge.name,
                "label": edge.label,
                "sources": [source_dict(source) for source in edge.sources],
            }
            for edge in result.edges
        ],
        "matches": [
            {
                "vertex_a_id": match.vertex_a_id,
                "vertex_b_id": match.vertex_b_id,
                "vertex_a_label": match.vertex_a_label,
                "vertex_b_label": match.vertex_b_label,
                "score": match.score,
                "initial_score": match.initial_score,
                "kind": match.kind,
            }
            for match in result.matches
        ],
        "tree": result.tree,
        "stats": result.stats,
        "warnings": result.warnings,
    }
