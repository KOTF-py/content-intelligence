"""Content-aware chunker — splits content by heading hierarchy."""

import re
import uuid
from typing import Any

from config import settings


def _normalize_heading_text(value: Any) -> str:
    return re.sub(r"\s+", " ", str(value or "")).strip()


def _heading_level(value: Any) -> int:
    if isinstance(value, int):
        return value if 1 <= value <= 6 else 1
    match = re.search(r"([1-6])", str(value or ""))
    return int(match.group(1)) if match else 1


def _ordered_headings(headings: list[dict[str, Any]]) -> list[dict[str, Any]]:
    ordered = [
        {
            "level": _heading_level(heading.get("level")),
            "text": _normalize_heading_text(heading.get("text")),
            "position": heading.get("position"),
        }
        for heading in headings or []
        if _normalize_heading_text(heading.get("text"))
    ]
    if ordered and all(isinstance(heading.get("position"), int) for heading in ordered):
        ordered.sort(key=lambda heading: heading["position"])
    return ordered


def chunk_by_headings(
    content: str,
    headings: list[dict[str, Any]],
    url: str = "",
    max_chunk_size: int | None = None,
    overlap: int | None = None,
) -> list[dict[str, Any]]:
    """Split content into chunks aligned with heading boundaries.

    Each chunk carries metadata: heading_path (H1 > H2 > H3), url, position.
    Falls back to paragraph chunking when headings are sparse.
    """
    if not content.strip():
        return []

    max_chunk_size = max_chunk_size if max_chunk_size is not None else settings.rag_chunk_max_chars
    overlap = overlap if overlap is not None else settings.rag_chunk_overlap_chars
    if max_chunk_size <= 0:
        raise ValueError("max_chunk_size must be greater than zero")
    if overlap < 0 or overlap >= max_chunk_size:
        raise ValueError("overlap must be non-negative and smaller than max_chunk_size")

    lines = content.split("\n")
    ordered_headings = _ordered_headings(headings)

    sections: list[dict[str, Any]] = []
    heading_stack: dict[int, str] = {}
    current_heading_path = "Introduction"
    current_lines: list[str] = []
    heading_index = 0

    def _flush():
        text = "\n".join(current_lines).strip()
        if text:
            sections.append({
                "text": text,
                "heading_path": current_heading_path,
            })

    for line in lines:
        stripped = line.strip()
        matched_heading = None
        if heading_index < len(ordered_headings):
            next_heading = ordered_headings[heading_index]
            if _normalize_heading_text(stripped).lower() == next_heading["text"].lower():
                matched_heading = next_heading
                heading_index += 1

        if matched_heading:
            _flush()
            current_lines = []
            level = matched_heading["level"]
            for existing_level in list(heading_stack):
                if existing_level >= level:
                    del heading_stack[existing_level]
            heading_stack[level] = matched_heading["text"]
            current_heading_path = " > ".join(
                heading_stack[level] for level in sorted(heading_stack)
            )
        else:
            current_lines.append(line)

    _flush()

    if not sections:
        sections = [{"text": content.strip(), "heading_path": "Full Page"}]

    chunks: list[dict[str, Any]] = []
    for idx, section in enumerate(sections):
        text = section["text"]
        if len(text) <= max_chunk_size:
            chunks.append({
                "id": str(uuid.uuid4()),
                "content": text,
                "heading_path": section["heading_path"],
                "url": url,
                "position": idx,
            })
        else:
            paragraphs = re.split(r"\n\n+", text)
            sub_chunk = ""
            for para in paragraphs:
                if len(sub_chunk) + len(para) + 2 > max_chunk_size and sub_chunk:
                    chunks.append({
                        "id": str(uuid.uuid4()),
                        "content": sub_chunk.strip(),
                        "heading_path": section["heading_path"],
                        "url": url,
                        "position": idx,
                    })
                    if overlap > 0:
                        sub_chunk = sub_chunk[-overlap:] + "\n\n" + para
                    else:
                        sub_chunk = para
                else:
                    sub_chunk = sub_chunk + "\n\n" + para if sub_chunk else para
            if sub_chunk.strip():
                chunks.append({
                    "id": str(uuid.uuid4()),
                    "content": sub_chunk.strip(),
                    "heading_path": section["heading_path"],
                    "url": url,
                    "position": idx,
                })

    return chunks
