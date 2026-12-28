"""Coverage Scorer.

Instead of scoring RAG response quality, this scores content coverage depth
per topic across four dimensions: depth, freshness, authority, completeness.
"""

import logging
import re
import threading
import uuid
from datetime import datetime
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from config import settings
from models.domain import Project
from models.gap import ContentGap
from models.ontology import TopicNode
from rag.service import get_rag_service
from utils.time import utc_now

logger = logging.getLogger(__name__)

ASPECT_KEYWORDS = {
    "what": ["definition", "explanation", "overview", "introduction", "what is"],
    "how": ["guide", "tutorial", "steps", "process", "how to", "implementation"],
    "why": ["reason", "benefit", "advantage", "purpose", "importance"],
    "when": ["timeline", "schedule", "date", "deadline", "when to"],
    "who": ["audience", "team", "stakeholder", "user", "role"],
    "comparison": ["vs", "versus", "compare", "alternative", "difference"],
}

CITATION_PATTERNS = [
    r"according to", r"source:", r"reference:", r"\[\d+\]",
    r"study shows", r"research", r"data from", r"report by",
    r"https?://\S+",
]

# --- Scoring constants ---
COVERAGE_WEIGHTS = {"depth": 0.30, "freshness": 0.20, "authority": 0.20, "completeness": 0.30}

# (min_word_count, score) — evaluated top-down, first match wins
DEPTH_THRESHOLDS = [(3000, 1.0), (1500, 0.8), (500, 0.6), (200, 0.4)]
DEPTH_FLOOR = 0.2

DEPTH_EXAMPLE_BONUS = 0.1
DEPTH_CODE_BONUS = 0.05
DEPTH_LIST_BONUS = 0.05

FRESHNESS_RECENT_YEAR_SCORE = 0.9
FRESHNESS_THRESHOLDS_DAYS = [(90, 0.95), (365, 0.7), (730, 0.4)]
FRESHNESS_OLD_SCORE = 0.2
FRESHNESS_KEYWORD_SCORE = 0.5
FRESHNESS_DEFAULT_SCORE = 0.3

# (min_citations, score) — evaluated top-down, first match wins
AUTHORITY_THRESHOLDS = [(5, 1.0), (2, 0.7), (1, 0.5)]
AUTHORITY_FLOOR = 0.2
AUTHORITY_DATA_BONUS = 0.1
AUTHORITY_STATS_BONUS = 0.1


class CoverageScorer:
    """Score content coverage for a topic across four dimensions."""

    def score_topic(
        self,
        topic_name: str,
        content_chunks: list[dict[str, Any]],
    ) -> dict[str, Any]:
        """Score how well the content covers a given topic.

        Returns:
            {
                "overall": float 0-1,
                "depth": float 0-1,
                "freshness": float 0-1,
                "authority": float 0-1,
                "completeness": float 0-1,
                "aspects_covered": list,
                "aspects_missing": list,
                "gap_type": str,
            }
        """
        if not content_chunks:
            return {
                "overall": 0.0, "depth": 0.0, "freshness": 0.0,
                "authority": 0.0, "completeness": 0.0,
                "aspects_covered": [], "aspects_missing": list(ASPECT_KEYWORDS.keys()),
                "gap_type": "missing",
            }

        all_content = " ".join(c.get("content", "") for c in content_chunks).lower()

        depth = self._score_depth(all_content)
        freshness = self._score_freshness(all_content, content_chunks)
        authority = self._score_authority(all_content)
        completeness, covered, missing = self._score_completeness(all_content)

        overall = (
            depth * COVERAGE_WEIGHTS["depth"]
            + freshness * COVERAGE_WEIGHTS["freshness"]
            + authority * COVERAGE_WEIGHTS["authority"]
            + completeness * COVERAGE_WEIGHTS["completeness"]
        )

        gap_type = "none"
        if overall < settings.coverage_missing_threshold:
            gap_type = "missing"
        elif overall < settings.coverage_shallow_threshold:
            gap_type = "shallow"
        elif freshness < settings.coverage_stale_freshness_threshold:
            gap_type = "stale"

        return {
            "overall": round(overall, 2),
            "depth": round(depth, 2),
            "freshness": round(freshness, 2),
            "authority": round(authority, 2),
            "completeness": round(completeness, 2),
            "aspects_covered": covered,
            "aspects_missing": missing,
            "gap_type": gap_type,
        }

    def _score_depth(self, content: str) -> float:
        """Score content depth by word count and structural signals."""
        word_count = len(content.split())
        wc_score = DEPTH_FLOOR
        for threshold, score in DEPTH_THRESHOLDS:
            if word_count > threshold:
                wc_score = score
                break

        has_examples = bool(re.search(r"(example|e\.g\.|for instance|such as|sample)", content))
        has_code = bool(re.search(r"(```|<code|<pre|def |function |class )", content))
        has_lists = bool(re.search(r"(\n[-*]\s|\n\d+\.\s)", content))

        structural_bonus = sum([
            has_examples * DEPTH_EXAMPLE_BONUS,
            has_code * DEPTH_CODE_BONUS,
            has_lists * DEPTH_LIST_BONUS,
        ])
        return min(1.0, wc_score + structural_bonus)

    def _score_freshness(self, content: str, chunks: list[dict[str, Any]]) -> float:
        """Score content freshness by date references and metadata."""
        now = utc_now()
        current_year = now.year

        for year in [current_year, current_year - 1]:
            if str(year) in content:
                return FRESHNESS_RECENT_YEAR_SCORE

        for meta_chunks in chunks:
            meta = meta_chunks.get("metadata", {})
            date_str = meta.get("published_at") or meta.get("crawled_at", "")
            if date_str:
                try:
                    dt = datetime.fromisoformat(str(date_str))
                    age_days = (now - dt.replace(tzinfo=None)).days
                    for max_days, score in FRESHNESS_THRESHOLDS_DAYS:
                        if age_days < max_days:
                            return score
                    return FRESHNESS_OLD_SCORE
                except (ValueError, TypeError, OverflowError):
                    logger.debug("Ignoring invalid publication date")

        if any(w in content for w in ["latest", "recent", "updated", "new"]):
            return FRESHNESS_KEYWORD_SCORE

        return FRESHNESS_DEFAULT_SCORE

    def _score_authority(self, content: str) -> float:
        """Score authority by citation presence and data richness."""
        citation_count = 0
        for pattern in CITATION_PATTERNS:
            citation_count += len(re.findall(pattern, content, re.IGNORECASE))

        has_data = bool(re.search(r"\d+%|\d+\.\d+|\$\d+|€\d+", content))
        has_stats = bool(re.search(r"(statistics|survey|benchmark|metric)", content, re.IGNORECASE))

        cite_score = AUTHORITY_FLOOR
        for threshold, score in AUTHORITY_THRESHOLDS:
            if citation_count >= threshold:
                cite_score = score
                break

        bonus = (has_data * AUTHORITY_DATA_BONUS) + (has_stats * AUTHORITY_STATS_BONUS)
        return min(1.0, cite_score + bonus)

    def _score_completeness(self, content: str):
        """Score how many informational aspects are covered."""
        covered = []
        missing = []

        for aspect, keywords in ASPECT_KEYWORDS.items():
            found = any(kw in content for kw in keywords)
            if found:
                covered.append(aspect)
            else:
                missing.append(aspect)

        score = len(covered) / len(ASPECT_KEYWORDS) if ASPECT_KEYWORDS else 0.5
        return score, covered, missing


def _supports_topic(topic: str, chunk: dict[str, Any]) -> bool:
    """Keep direct mentions or semantic matches, even in a one-page corpus."""
    content = (chunk.get("content") or "").strip()
    terms = re.findall(r"[^\W_]+", topic.casefold())
    if not content or not terms:
        return False
    # Hybrid retrieval also reports BM25 and rank fusion scores. Neither
    # has the same scale as cosine similarity.
    cosine = chunk.get("vector_score")
    if cosine is not None and cosine >= settings.coverage_min_vector_score:
        return True
    passage = " ".join(re.findall(r"[^\W_]+", content.casefold()))
    return f" {' '.join(terms)} " in f" {passage} "


async def score_project_coverage(project_id: str, db: AsyncSession) -> list[dict[str, Any]]:
    """Score coverage for all topics in a project's ontology."""
    project_result = await db.execute(select(Project).where(Project.id == project_id))
    project = project_result.scalar_one_or_none()
    org_id = project.org_id if project else None

    result = await db.execute(select(TopicNode).where(TopicNode.project_id == project_id))
    nodes = result.scalars().all()

    if not nodes:
        return []

    rag = get_rag_service()
    scorer = CoverageScorer()
    scored_topics = []

    for node in nodes:
        search_results = await rag.search(
            node.name,
            n_results=settings.coverage_search_results,
            hybrid=True,
            project_id=project_id,
            org_id=org_id,
        )
        supported = [result for result in search_results if _supports_topic(node.name, result)]
        score_data = scorer.score_topic(node.name, supported)

        node.coverage_score = score_data["overall"]
        node.content_count = len(supported)
        node.extra_data = {**(node.extra_data or {}), "coverage_scored": True}

        if score_data["gap_type"] != "none":
            existing_gap = await db.execute(
                select(ContentGap).where(
                    ContentGap.project_id == project_id,
                    ContentGap.topic == node.name,
                    ContentGap.status.in_(["open", "acknowledged"]),
                )
            )
            if not existing_gap.scalar_one_or_none():
                gap = ContentGap(
                    id=str(uuid.uuid4()),
                    project_id=project_id,
                    topic=node.name,
                    gap_type=score_data["gap_type"],
                    severity=1.0 - score_data["overall"],
                    evidence=score_data,
                    status="open",
                    suggested_doc_title=f"Improve: {node.name}",
                )
                db.add(gap)

        scored_topics.append({
            "topic_id": node.id,
            "topic_name": node.name,
            "depth": node.depth,
            **score_data,
        })

    await db.commit()
    return scored_topics


_lock = threading.Lock()
_scorer: CoverageScorer | None = None


def get_coverage_scorer() -> CoverageScorer:
    global _scorer
    if _scorer is None:
        with _lock:
            if _scorer is None:
                _scorer = CoverageScorer()
    return _scorer
