from agents.tools.content_parser import parse_html
from rag import chunker
from rag.chunker import chunk_by_headings


def test_parse_html_records_main_heading_order():
    parsed = parse_html(
        """
        <html>
          <body>
            <header><h1>Navigation Title</h1></header>
            <main>
              <h2>Overview</h2>
              <p>First section copy.</p>
              <h3>Details</h3>
              <p>Nested section copy.</p>
              <h2>Overview</h2>
              <p>Second section copy.</p>
            </main>
          </body>
        </html>
        """,
        "https://example.com/guide",
    )

    assert parsed.headings == [
        {"level": 2, "text": "Overview", "position": 0},
        {"level": 3, "text": "Details", "position": 1},
        {"level": 2, "text": "Overview", "position": 2},
    ]
    assert "Navigation Title" not in parsed.content


def test_chunk_by_headings_preserves_duplicate_heading_order_and_level_stack():
    content = "Overview\nFirst section copy.\nDetails\nNested section copy.\nOverview\nSecond section copy."
    headings = [
        {"level": 2, "text": "Overview", "position": 0},
        {"level": 3, "text": "Details", "position": 1},
        {"level": 2, "text": "Overview", "position": 2},
    ]

    chunks = chunk_by_headings(content, headings, "https://example.com/guide")

    assert [
        (chunk["heading_path"], chunk["content"])
        for chunk in chunks
    ] == [
        ("Overview", "First section copy."),
        ("Overview > Details", "Nested section copy."),
        ("Overview", "Second section copy."),
    ]


def test_chunk_by_headings_accepts_legacy_string_heading_levels():
    chunks = chunk_by_headings(
        "New guide\nBody copy.",
        [{"level": "h1", "text": "New guide"}],
        "https://example.com/guide",
    )

    assert chunks[0]["heading_path"] == "New guide"


def test_chunk_by_headings_uses_configured_default_sizes(monkeypatch):
    monkeypatch.setattr(chunker.settings, "rag_chunk_max_chars", 12, raising=False)
    monkeypatch.setattr(chunker.settings, "rag_chunk_overlap_chars", 0, raising=False)

    chunks = chunker.chunk_by_headings(
        "Overview\nFirst part.\n\nSecond part.",
        [{"level": 1, "text": "Overview"}],
        "https://example.com/guide",
    )

    assert [chunk["content"] for chunk in chunks] == ["First part.", "Second part."]
