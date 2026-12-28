"""Competitor Content Analyzer.

Crawls competitor domains, maps their content against the project's topic ontology,
and produces content-level competitive comparison.
"""

import hashlib
import logging
import re
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from agents.tools.content_parser import parse_html
from agents.tools.sitemap_parser import (
    SitemapEntry,
    discover_sitemap,
    fetch_sitemap_entries,
)
from agents.tools.web_scrape import fetch_page
from config import settings
from models.competitor import CompetitorDomain, CompetitorPage
from models.domain import Project
from models.ontology import TopicNode
from rag.embeddings import embed_texts, embed_texts_batched, get_embedder
from storage.vector_store import add_documents, query_documents
from utils.content_storage import retained_text_preview
from utils.time import parse_content_datetime, utc_now
from utils.url import configured_fetch_url_error, url_matches_domain

logger = logging.getLogger(__name__)

_SAFE_COLLECTION_ID_RE = re.compile(r"^[A-Za-z0-9_-]{1,96}$")
_COLLECTION_TOKEN_RE = re.compile(r"[^A-Za-z0-9_-]+")


def competitor_collection_name(competitor_id: str) -> str:
    """Return a deterministic, bounded pgvector collection name."""
    raw_id = str(competitor_id or "").strip()
    if _SAFE_COLLECTION_ID_RE.fullmatch(raw_id):
        return f"competitor_{raw_id}"

    digest = hashlib.sha256(raw_id.encode("utf-8")).hexdigest()[:12]
    slug = _COLLECTION_TOKEN_RE.sub("_", raw_id).strip("_")[:48] or "id"
    return f"competitor_{slug}_{digest}"


def _page_error(exc: Exception) -> str:
    return f"{type(exc).__name__}: {str(exc)[:500]}"


def _configured_competitor_sitemap_error(sitemap_url: str, competitor_url: str) -> str | None:
    if error := configured_fetch_url_error(sitemap_url):
        return f"configured competitor sitemap URL {error}"
    if not url_matches_domain(sitemap_url, competitor_url):
        return "configured competitor sitemap URL must use the competitor domain"
    return None


async def analyze_competitor(
    competitor_id: str,
    project_id: str,
    db: AsyncSession,
    initiated_by_user_id: str | None = None,
) -> dict[str, Any]:
    """Crawl a competitor domain and map content against project ontology."""
    comp = await db.execute(
        select(CompetitorDomain).where(CompetitorDomain.id == competitor_id)
    )
    competitor = comp.scalar_one_or_none()
    if not competitor:
        return {"error": "Competitor not found"}

    project_result = await db.execute(select(Project).where(Project.id == project_id))
    project = project_result.scalar_one_or_none()
    org_id = project.org_id if project else None

    configured_sitemap_url = (getattr(competitor, "sitemap_url", None) or "").strip()
    if configured_sitemap_url and (sitemap_error := _configured_competitor_sitemap_error(configured_sitemap_url, competitor.url)):
        logger.warning(
            "Rejecting stored sitemap URL for competitor %s: %s",
            competitor_id,
            sitemap_error,
        )
        return {
            "error": sitemap_error,
            "competitor_id": competitor_id,
            "sitemap_url": configured_sitemap_url,
        }

    sitemap_url = configured_sitemap_url or await discover_sitemap(competitor.url)
    if sitemap_url and not configured_sitemap_url:
        competitor.sitemap_url = sitemap_url
    sitemap_entries = []
    if sitemap_url:
        sitemap_entries = await fetch_sitemap_entries(sitemap_url, settings.max_pages_per_crawl)
    if not sitemap_entries:
        sitemap_entries = [SitemapEntry(url=competitor.url)]

    # Pre-fetch all existing competitor pages to avoid N+1 queries
    existing_result = await db.execute(
        select(CompetitorPage).where(CompetitorPage.competitor_domain_id == competitor_id)
    )
    existing_pages = {p.url: p for p in existing_result.scalars().all()}

    pages_crawled = 0
    pages_errored = 0
    failed_pages: list[dict[str, str]] = []
    flush_counter = 0
    for sitemap_entry in sitemap_entries[: settings.max_pages_per_crawl]:
        url = sitemap_entry.url
        if not url_matches_domain(url, competitor.url):
            logger.debug("Skipping off-domain competitor URL: %s", url)
            continue
        try:
            html = await fetch_page(url, allowed_domain_url=competitor.url)
            if not html:
                continue

            parsed = parse_html(html, url)
            if parsed.word_count < 50:
                continue

            retained_content = retained_text_preview(
                parsed.content,
                settings.max_competitor_content_chars,
            )
            page = existing_pages.get(url)
            if page:
                page.title = parsed.title
                page.content = retained_content
                page.word_count = parsed.word_count
                page.crawled_at = utc_now()
                if initiated_by_user_id:
                    page.updated_by_user_id = initiated_by_user_id
            else:
                page = CompetitorPage(
                    competitor_domain_id=competitor_id,
                    url=url,
                    title=parsed.title,
                    content=retained_content,
                    word_count=parsed.word_count,
                    created_by_user_id=initiated_by_user_id,
                    updated_by_user_id=initiated_by_user_id,
                )
                db.add(page)
            page.sitemap_url = sitemap_entry.sitemap_url
            page.sitemap_lastmod = parse_content_datetime(sitemap_entry.lastmod, sitemap=True)
            page.sitemap_changefreq = sitemap_entry.changefreq
            page.sitemap_priority = sitemap_entry.priority
            effective_updated_by_user_id = initiated_by_user_id or getattr(page, "updated_by_user_id", None)
            flush_counter += 1
            if page.id is None or flush_counter % 20 == 0:
                await db.flush()

            embedder = get_embedder()
            preview = parsed.content[:2000]
            embedding = (await embed_texts([preview], embedder=embedder))[0]
            coll_name = competitor_collection_name(competitor_id)
            await add_documents(
                coll_name,
                ids=[page.id],
                documents=[preview],
                embeddings=[embedding],
                metadatas=[{
                    "url": url,
                    "title": parsed.title or "",
                    "competitor_domain_id": competitor_id,
                    "org_id": org_id,
                    "source_type": "competitor",
                    "source_trust_label": "competitor",
                    "retention_policy": "standard",
                    "legal_hold": False,
                    "created_by_user_id": getattr(page, "created_by_user_id", None),
                    "updated_by_user_id": effective_updated_by_user_id,
                    "sitemap_url": page.sitemap_url,
                    "sitemap_lastmod": page.sitemap_lastmod.isoformat() if page.sitemap_lastmod else None,
                    "sitemap_changefreq": page.sitemap_changefreq,
                    "sitemap_priority": page.sitemap_priority,
                }],
                project_id=project_id,
                org_id=org_id,
                session=db,
            )

            pages_crawled += 1
            competitor.page_count = pages_crawled
            competitor.last_analyzed = utc_now()
            await db.commit()
        except Exception as e:
            await db.rollback()
            pages_errored += 1
            failed_pages.append({"url": url, "error": _page_error(e)})
            logger.exception("Error crawling competitor page %s", url)

            comp = await db.execute(
                select(CompetitorDomain).where(CompetitorDomain.id == competitor_id)
            )
            competitor = comp.scalar_one_or_none()
            if not competitor:
                return {"error": "Competitor not found during analysis"}
            existing_result = await db.execute(
                select(CompetitorPage).where(CompetitorPage.competitor_domain_id == competitor_id)
            )
            existing_pages = {p.url: p for p in existing_result.scalars().all()}

    # Flush any remaining pages not yet flushed
    if flush_counter % 20 != 0:
        await db.flush()

    competitor.page_count = pages_crawled
    competitor.last_analyzed = utc_now()
    await db.commit()

    comparison = await _compare_against_ontology(competitor_id, project_id, db, org_id=org_id)
    sitemap_summary = await _competitor_sitemap_summary(competitor_id, db)

    return {
        "competitor_id": competitor_id,
        "pages_crawled": pages_crawled,
        "pages_errored": pages_errored,
        "failed_pages": failed_pages[:20],
        "sitemap_url": sitemap_url,
        "sitemap_summary": sitemap_summary,
        "comparison": comparison,
    }


async def _compare_against_ontology(
    competitor_id: str,
    project_id: str,
    db: AsyncSession,
    *,
    org_id: str | None = None,
) -> dict[str, Any]:
    """Compare competitor content against the project's topic ontology."""
    topics = await db.execute(
        select(TopicNode).where(TopicNode.project_id == project_id)
    )
    all_topics = topics.scalars().all()
    if not all_topics:
        return {"error": "No ontology found — generate one first"}

    embedder = get_embedder()
    coll_name = competitor_collection_name(competitor_id)
    topic_embeddings = await embed_texts_batched(
        [topic.name for topic in all_topics],
        embedder=embedder,
        batch_size=settings.embedding_batch_size,
    )

    coverage_matrix = []
    competitive_gaps = []
    competitive_advantages = []

    for topic, topic_embedding in zip(all_topics, topic_embeddings):
        our_results = await query_documents(
            "csip_content",
            topic_embedding,
            n_results=5,
            project_id=project_id,
            org_id=org_id,
        )
        our_score = 0.0
        if our_results.get("distances") and our_results["distances"][0]:
            our_score = 1 - min(our_results["distances"][0])

        try:
            comp_results = await query_documents(
                coll_name,
                topic_embedding,
                n_results=5,
                project_id=project_id,
                org_id=org_id,
            )
            comp_score = 0.0
            if comp_results.get("distances") and comp_results["distances"][0]:
                comp_score = 1 - min(comp_results["distances"][0])
        except Exception:  # noqa: BLE001  Isolate optional provider failures
            comp_score = 0.0

        entry = {
            "topic": topic.name,
            "topic_id": topic.id,
            "our_coverage": round(our_score, 2),
            "competitor_coverage": round(comp_score, 2),
            "delta": round(our_score - comp_score, 2),
        }
        coverage_matrix.append(entry)

        if comp_score > 0.5 and our_score < 0.3:
            competitive_gaps.append({
                "topic": topic.name,
                "competitor_coverage": round(comp_score, 2),
                "our_coverage": round(our_score, 2),
                "urgency": "high" if comp_score > 0.7 else "medium",
            })

        if our_score > 0.5 and comp_score < 0.3:
            competitive_advantages.append({
                "topic": topic.name,
                "our_coverage": round(our_score, 2),
                "competitor_coverage": round(comp_score, 2),
            })

    return {
        "coverage_matrix": coverage_matrix,
        "competitive_gaps": competitive_gaps,
        "competitive_advantages": competitive_advantages,
        "topics_analyzed": len(all_topics),
    }


async def get_comparison_summary(project_id: str, db: AsyncSession) -> dict[str, Any]:
    """Get a summary comparison across all competitors for a project."""
    competitors = await db.execute(
        select(CompetitorDomain).where(CompetitorDomain.project_id == project_id)
    )
    all_comps = competitors.scalars().all()

    summaries = []
    for comp in all_comps:
        comparison = await _compare_against_ontology(comp.id, project_id, db)
        sitemap_summary = await _competitor_sitemap_summary(comp.id, db)
        summaries.append({
            "competitor_id": comp.id,
            "competitor_name": comp.name or comp.url,
            "competitor_url": comp.url,
            "sitemap_url": getattr(comp, "sitemap_url", None),
            "pages_indexed": comp.page_count,
            "last_analyzed": comp.last_analyzed.isoformat() if comp.last_analyzed else None,
            "sitemap_summary": sitemap_summary,
            **comparison,
        })

    return {"competitors": summaries}


async def _competitor_sitemap_summary(competitor_id: str, db: AsyncSession) -> dict[str, Any]:
    page_result = await db.execute(
        select(CompetitorPage)
        .where(CompetitorPage.competitor_domain_id == competitor_id)
        .order_by(CompetitorPage.sitemap_lastmod.desc().nullslast())
        .limit(200)
    )
    pages = page_result.scalars().all()
    pages_with_lastmod = [page for page in pages if page.sitemap_lastmod]
    pages_with_sitemap_url = [page for page in pages if page.sitemap_url]
    pages_with_metadata = [
        page
        for page in pages
        if page.sitemap_url
        or page.sitemap_lastmod
        or page.sitemap_changefreq
        or page.sitemap_priority is not None
    ]
    sitemap_urls = sorted({page.sitemap_url for page in pages_with_sitemap_url if page.sitemap_url})
    return {
        "pages_with_sitemap_metadata": len(pages_with_metadata),
        "pages_with_sitemap_url": len(pages_with_sitemap_url),
        "pages_with_sitemap_lastmod": len(pages_with_lastmod),
        "latest_sitemap_lastmod": (
            max(page.sitemap_lastmod for page in pages_with_lastmod).isoformat()
            if pages_with_lastmod
            else None
        ),
        "sitemap_urls": sitemap_urls[:10],
        "recent_pages": [
            {
                "url": page.url,
                "title": page.title,
                "created_by_user_id": getattr(page, "created_by_user_id", None),
                "updated_by_user_id": getattr(page, "updated_by_user_id", None),
                "sitemap_url": page.sitemap_url,
                "sitemap_lastmod": page.sitemap_lastmod.isoformat() if page.sitemap_lastmod else None,
                "sitemap_changefreq": page.sitemap_changefreq,
                "sitemap_priority": page.sitemap_priority,
            }
            for page in pages_with_lastmod[:5]
        ],
    }
