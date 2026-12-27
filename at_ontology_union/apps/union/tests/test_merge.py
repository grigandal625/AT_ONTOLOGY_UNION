from django.test import SimpleTestCase

from at_ontology_union.apps.union.graph_loader import LoadedOntology
from at_ontology_union.apps.union.graph_loader import RelationshipRecord
from at_ontology_union.apps.union.graph_loader import VertexRecord
from at_ontology_union.apps.union.merge import build_tree
from at_ontology_union.apps.union.merge import find_exact_matches
from at_ontology_union.apps.union.merge import run_union
from at_ontology_union.apps.union.service import EffectiveModelSettings
from at_ontology_similarity import GraphEdge
from at_ontology_similarity import GraphVertex
from at_ontology_similarity import OntologyGraph


def _loaded(ontology_id, vertices, relationships=None, *, hierarchy_type_id=None):
    records = {}
    graph_vertices = {}
    for item in vertices:
        record = VertexRecord(
            id=item["id"],
            name=item["name"],
            label=item.get("label", item["name"]),
            type_id=item.get("type_id", "type-1"),
            type_name=item.get("type_name", "Type"),
            metadata=item.get("metadata"),
        )
        records[record.id] = record
        graph_vertices[record.id] = GraphVertex(
            id=record.id,
            label=record.label,
            name=record.name,
            vertex_type=record.type_id,
            profile_text=item.get("profile_text"),
        )
    relationship_records = {}
    graph_edges = []
    for item in relationships or []:
        record = RelationshipRecord(
            id=item["id"],
            source_id=item["source"],
            target_id=item["target"],
            type_id=item.get("type_id", "rel-1"),
            type_name=item.get("type_name", "Rel"),
            name=item.get("name", item["id"]),
            label=item.get("label"),
        )
        relationship_records[record.id] = record
        graph_edges.append(
            GraphEdge(
                id=record.id,
                source_id=record.source_id,
                target_id=record.target_id,
                relationship_type=record.type_id,
                label=record.label,
            )
        )
    return LoadedOntology(
        ontology_id=ontology_id,
        ontology_name=ontology_id,
        graph=OntologyGraph(
            vertices=graph_vertices,
            edges=graph_edges,
            hierarchy_relationship_type=hierarchy_type_id,
        ),
        vertices=records,
        relationships=relationship_records,
        imports_ids=[],
    )


def _settings(hierarchy_id=None, hierarchy_name=None):
    return EffectiveModelSettings(
        ontology_model_name="test-model",
        vertex_type_ids=["type-1"],
        relationship_type_ids=["rel-1"],
        hierarchy_relationship_type_id=hierarchy_id,
        hierarchy_relationship_type_name=hierarchy_name,
        effective_relationship_type_ids=[
            value for value in ["rel-1", hierarchy_id] if value
        ],
        mode="hierarchy" if hierarchy_id else "flat",
    )


def _union_pair():
    loaded_a = _loaded(
        "ontology-a",
        [
            {
                "id": "a1",
                "name": "a1",
                "label": "Common node",
                "metadata": {"legacy_db_id": 5},
            },
            {"id": "a2", "name": "a2", "label": "Neural network"},
            {"id": "a3", "name": "Alpha exclusive", "label": "Alpha exclusive"},
        ],
        [{"id": "ae1", "source": "a1", "target": "a2", "name": "ae1"}],
    )
    loaded_b = _loaded(
        "ontology-b",
        [
            {
                "id": "b1",
                "name": "b1",
                "label": "Common node",
                "metadata": {"legacy_db_id": 5},
            },
            {"id": "b2", "name": "b2", "label": "Neural networks"},
            {"id": "b3", "name": "Alpha exclusive", "label": "Omega separate"},
        ],
        [
            {"id": "be1", "source": "b1", "target": "b2", "name": "be1"},
            {"id": "be2", "source": "b3", "target": "b1", "name": "be2"},
        ],
    )
    return loaded_a, loaded_b


class ExactMatchTests(SimpleTestCase):
    def test_legacy_match_requires_same_type(self):
        loaded_a = _loaded(
            "a",
            [
                {
                    "id": "a1",
                    "name": "a1",
                    "label": "Alpha",
                    "type_id": "type-1",
                    "metadata": {"legacy_db_id": 7},
                }
            ],
        )
        loaded_b = _loaded(
            "b",
            [
                {
                    "id": "b1",
                    "name": "b1",
                    "label": "Omega",
                    "type_id": "type-2",
                    "metadata": {"legacy_db_id": 7},
                }
            ],
        )
        assert find_exact_matches(loaded_a, loaded_b) == []

    def test_legacy_and_label_matches(self):
        loaded_a, loaded_b = _union_pair()
        matches = find_exact_matches(loaded_a, loaded_b)
        pairs = {(m.vertex_a_id, m.vertex_b_id) for m in matches}
        assert ("a1", "b1") in pairs
        assert ("a3", "b3") not in pairs
        assert all(m.kind == "exact" and m.score == 1.0 for m in matches)


class UnionOperationTests(SimpleTestCase):
    def test_union_two_ontologies_merges_edges_and_names(self):
        loaded_a, loaded_b = _union_pair()
        result = run_union([loaded_a, loaded_b], _settings(), min_score=0.5)
        assert result.operation == "union"
        assert result.mode == "flat"
        assert result.tree is None
        assert result.hierarchy_relationship_type_id is None
        by_source = {}
        for vertex in result.vertices:
            for source in vertex.sources:
                by_source[(source.ontology_id, source.entity_id)] = vertex
        assert (
            by_source[("ontology-a", "a1")].id
            == by_source[("ontology-b", "b1")].id
        )
        assert by_source[("ontology-a", "a1")].name == "a1"
        assert by_source[("ontology-a", "a2")].id == by_source[("ontology-b", "b2")].id
        unique_b = by_source[("ontology-b", "b3")]
        assert unique_b.name.startswith("Alpha exclusive")
        assert unique_b.name != "Alpha exclusive"
        names = [vertex.name for vertex in result.vertices]
        assert len(names) == len(set(names))
        assert len(result.vertices) == 4

        merged_edges = [
            edge
            for edge in result.edges
            if {edge.source_id, edge.target_id}
            == {by_source[("ontology-a", "a2")].id, by_source[("ontology-a", "a1")].id}
        ]
        assert len(merged_edges) == 1
        assert {
            (source.ontology_id, source.entity_id)
            for source in merged_edges[0].sources
        } == {("ontology-a", "ae1"), ("ontology-b", "be1")}
        assert len(result.edges) == 2
        assert result.stats["vertices"] == 4
        assert result.stats["edges"] == 2
        assert result.stats["exact_matches"] >= 1
        assert result.stats["similar_matches"] >= 1
        assert any(match.kind == "similar" for match in result.matches)
        assert set(result.vertex_sources) == {v.id for v in result.vertices}
        assert set(result.edge_sources) == {e.id for e in result.edges}

    def test_union_three_ontologies_provenance_primary_first(self):
        loaded_a, loaded_b = _union_pair()
        loaded_c = _loaded(
            "ontology-c",
            [
                {
                    "id": "c1",
                    "name": "c1",
                    "label": "Common node",
                    "metadata": {"legacy_db_id": 5},
                }
            ],
        )
        result = run_union([loaded_a, loaded_b, loaded_c], _settings(), min_score=0.5)
        common_vertex = next(
            vertex
            for vertex in result.vertices
            if ("ontology-a", "a1")
            in {(source.ontology_id, source.entity_id) for source in vertex.sources}
        )
        assert [
            (source.ontology_id, source.entity_id) for source in common_vertex.sources
        ] == [
            ("ontology-a", "a1"),
            ("ontology-b", "b1"),
            ("ontology-c", "c1"),
        ]
        assert common_vertex.name == "a1"

    def test_default_min_score_for_union(self):
        loaded_a = _loaded(
            "a", [{"id": "a1", "name": "a1", "label": "Neural network"}]
        )
        loaded_b = _loaded("b", [{"id": "b1", "name": "b1", "label": "Neural nets"}])
        result = run_union([loaded_a, loaded_b], _settings())
        assert len(result.vertices) == 2

    def test_exact_vertices_are_removed_before_sf(self):
        loaded_a = _loaded(
            "a",
            [
                {"id": "a_root", "name": "a_root", "label": "Root"},
                {"id": "a_child", "name": "a_child", "label": "Child alpha"},
            ],
            [
                {
                    "id": "ae",
                    "source": "a_root",
                    "target": "a_child",
                    "type_id": "Hierarchy",
                }
            ],
            hierarchy_type_id="Hierarchy",
        )
        loaded_b = _loaded(
            "b",
            [
                {"id": "b_root", "name": "b_root", "label": "Root"},
                {"id": "b_child", "name": "b_child", "label": "Child beta"},
            ],
            [
                {
                    "id": "be",
                    "source": "b_root",
                    "target": "b_child",
                    "type_id": "Hierarchy",
                }
            ],
            hierarchy_type_id="Hierarchy",
        )
        # If exact root were kept as parent context, child similarity would be
        # 0.5*0.636+0.3*1+0.2*0.5 = 0.718. With exact vertices removed it is
        # 0.5*0.636+0.3*0.5+0.2*0.5 = 0.568, below the 0.65 threshold.
        result = run_union(
            [loaded_a, loaded_b],
            _settings("Hierarchy", "Hierarchy"),
            min_score=0.65,
        )
        assert len(result.vertices) == 3
        assert any(match.kind == "exact" for match in result.matches)
        assert result.tree is not None

    def test_profile_text_influences_similarity(self):
        loaded_a = _loaded(
            "a",
            [
                {
                    "id": "a1",
                    "name": "a1",
                    "label": "Neural network",
                    "profile_text": "alpha",
                }
            ],
        )
        loaded_b = _loaded(
            "b",
            [
                {
                    "id": "b1",
                    "name": "b1",
                    "label": "Neural nets",
                    "profile_text": "omega",
                }
            ],
        )
        result = run_union([loaded_a, loaded_b], _settings(), min_score=0.8)
        assert len(result.vertices) == 2
        loaded_c = _loaded(
            "c",
            [
                {
                    "id": "c1",
                    "name": "c1",
                    "label": "Neural nets",
                    "profile_text": "alpha",
                }
            ],
        )
        result_match = run_union([loaded_a, loaded_c], _settings(), min_score=0.8)
        assert len(result_match.vertices) == 1

    def test_tree_flat_hierarchy_warnings(self):
        flat = run_union(
            [
                _loaded("a", [{"id": "a1", "name": "a1", "label": "A"}]),
                _loaded("b", [{"id": "b1", "name": "b1", "label": "B"}]),
            ],
            _settings(),
        )
        assert build_tree(flat) == (None, [])

        loaded_a = _loaded(
            "a",
            [
                {"id": "root", "name": "root", "label": "Root"},
                {"id": "child", "name": "child", "label": "Child"},
                {"id": "a", "name": "a", "label": "Cycle A"},
                {"id": "b", "name": "b", "label": "Cycle B"},
            ],
            [
                {"id": "e1", "source": "root", "target": "child", "type_id": "H"},
                {"id": "e2", "source": "root", "target": "child", "type_id": "H"},
                {"id": "e3", "source": "a", "target": "b", "type_id": "H"},
                {"id": "e4", "source": "b", "target": "a", "type_id": "H"},
            ],
            hierarchy_type_id="H",
        )
        result = run_union([loaded_a], _settings("H", "H"))
        tree, warnings = build_tree(result)
        assert tree is not None
        assert warnings
        seen = []

        def walk(nodes):
            for node in nodes:
                seen.append(node["id"])
                walk(node["children"])

        walk(tree)
        assert sorted(seen) == sorted(v.id for v in result.vertices)
