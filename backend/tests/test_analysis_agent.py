import pytest

from agents import analysis_agent
from config import Settings


class FakeOntologyDB:
    def __init__(self):
        self.added = []
        self.flush_count = 0
        self.committed = False

    def add(self, node):
        self.added.append(node)

    async def flush(self):
        self.flush_count += 1

    async def commit(self):
        self.committed = True


def test_normalize_ontology_topics_bounds_depth_breadth_nodes_and_names():
    long_name = "x" * 600
    topics = [
        {
            "name": f"  {long_name}  ",
            "children": [
                {"name": "Child 1", "children": [{"name": "Grandchild"}]},
                {"name": "Child 2"},
                {"name": "Child 3"},
            ],
        },
        {"name": "Second root"},
        {"name": "Third root"},
    ]

    normalized = analysis_agent._normalize_ontology_topics(
        topics,
        max_depth=2,
        max_nodes=3,
        max_children_per_node=2,
    )

    assert [topic["name"] for topic in normalized] == ["x" * 500]
    assert [child["name"] for child in normalized[0]["children"]] == ["Child 1", "Child 2"]
    assert normalized[0]["children"][0]["children"] == []


def test_normalize_ontology_topics_skips_malformed_topics():
    normalized = analysis_agent._normalize_ontology_topics(
        [
            {"name": "Valid", "children": "not-a-list"},
            {"name": "   "},
            {"name": 42},
            "bad",
        ],
        max_depth=3,
        max_nodes=10,
        max_children_per_node=10,
    )

    assert normalized == [{"name": "Valid", "children": []}]


@pytest.mark.asyncio
async def test_store_ontology_bounds_depth_and_skips_bad_nodes():
    db = FakeOntologyDB()
    topics = [
        {
            "name": " Root ",
            "children": [
                {"name": "Child", "children": [{"name": "Grandchild"}]},
                {"name": "   "},
            ],
        },
        "bad",
    ]

    await analysis_agent._store_ontology(
        "project-1",
        topics,
        db,
        max_depth=2,
        max_nodes=10,
        max_children_per_node=10,
    )

    assert [(node.name, node.depth) for node in db.added] == [("Root", 0), ("Child", 1)]
    assert db.added[1].parent_id == db.added[0].id
    assert db.flush_count == 2
    assert db.committed is True


@pytest.mark.asyncio
async def test_store_ontology_stops_at_total_node_limit():
    db = FakeOntologyDB()
    topics = [
        {
            "name": "Root",
            "children": [
                {"name": "Child 1"},
                {"name": "Child 2"},
                {"name": "Child 3"},
            ],
        },
        {"name": "Second root"},
    ]

    await analysis_agent._store_ontology(
        "project-1",
        topics,
        db,
        max_depth=5,
        max_nodes=3,
        max_children_per_node=2,
    )

    assert [node.name for node in db.added] == ["Root", "Child 1", "Child 2"]
    assert db.committed is True


def test_settings_reject_invalid_ontology_storage_limits():
    with pytest.raises(ValueError, match="CSIP_ONTOLOGY_MAX_DEPTH"):
        Settings(debug=True, ontology_max_depth=0)
    with pytest.raises(ValueError, match="CSIP_ONTOLOGY_MAX_NODES"):
        Settings(debug=True, ontology_max_nodes=0)
    with pytest.raises(ValueError, match="CSIP_ONTOLOGY_MAX_CHILDREN_PER_NODE"):
        Settings(debug=True, ontology_max_children_per_node=0)
