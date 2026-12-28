"""Report generation routes — export strategy data to JSON/CSV/GDPR."""

import csv
import io
import json
import re

from fastapi import APIRouter, Depends
from fastapi.responses import StreamingResponse
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from api.deps import get_current_actor
from api.project_access import require_project_access
from api.schemas import FullReportResponse
from models.competitor import CompetitorDomain
from models.domain import Domain, Page
from models.gap import ContentGap, SEOData
from models.ontology import TopicNode
from models.strategy import StrategyRecommendation
from storage.postgres import get_db
from utils.time import utc_now

router = APIRouter(prefix="/reports", tags=["reports"])
_SAFE_FILENAME_PART = re.compile(r"[^A-Za-z0-9_.-]+")


def _safe_project_filename_part(project_id: str, max_length: int = 80) -> str:
    safe = _SAFE_FILENAME_PART.sub("_", project_id).strip("._-")[:max_length].rstrip("._-")
    return safe or "project"


def _attachment_header(prefix: str, project_id: str, extension: str) -> str:
    filename = f"{prefix}_{_safe_project_filename_part(project_id)}.{extension}"
    return f'attachment; filename="{filename}"'


@router.get("/{project_id}/full", response_model=FullReportResponse)
async def full_report(
    project_id: str,
    actor: dict = Depends(get_current_actor),
    db: AsyncSession = Depends(get_db),
):
    """Generate a full strategy report as JSON."""
    access = await require_project_access(project_id, actor, db, minimum_role="viewer")
    project = access.project

    gaps_r = await db.execute(
        select(ContentGap).where(ContentGap.project_id == project_id).order_by(ContentGap.priority_score.desc())
    )
    gaps = gaps_r.scalars().all()

    recs_r = await db.execute(
        select(StrategyRecommendation).where(StrategyRecommendation.project_id == project_id)
        .order_by(StrategyRecommendation.priority.desc())
    )
    recs = recs_r.scalars().all()

    topics_r = await db.execute(
        select(TopicNode).where(TopicNode.project_id == project_id).order_by(TopicNode.coverage_score)
    )
    topics = topics_r.scalars().all()

    return {
        "report": {
            "project": {"id": project.id, "name": project.name},
            "generated_at": utc_now().isoformat(),
            "summary": {
                "total_gaps": len(gaps),
                "open_gaps": sum(1 for g in gaps if g.status == "open"),
                "topics_analyzed": len(topics),
                "recommendations": len(recs),
            },
            "top_priorities": [
                {
                    "topic": g.topic, "gap_type": g.gap_type,
                    "severity": g.severity, "priority_score": g.priority_score,
                    "seo_opportunity": g.seo_opportunity,
                }
                for g in gaps[:10]
            ],
            "recommendations": [
                {
                    "title": r.title, "description": r.description,
                    "priority": r.priority, "category": r.category,
                    "effort": r.effort_estimate, "impact": r.impact_estimate,
                    "evidence_items": r.evidence_items or [],
                    "evidence_quality": r.evidence_quality or {},
                }
                for r in recs
            ],
            "coverage_overview": [
                {"topic": t.name, "score": t.coverage_score, "depth": t.depth}
                for t in topics[:30]
            ],
        }
    }


@router.get("/{project_id}/csv")
async def export_gaps_csv(
    project_id: str,
    actor: dict = Depends(get_current_actor),
    db: AsyncSession = Depends(get_db),
):
    """Export gaps as CSV."""
    await require_project_access(project_id, actor, db, minimum_role="viewer")

    result = await db.execute(
        select(ContentGap, SEOData)
        .outerjoin(SEOData, SEOData.gap_id == ContentGap.id)
        .where(ContentGap.project_id == project_id)
        .order_by(ContentGap.priority_score.desc())
    )
    rows = result.all()

    output = io.StringIO()
    writer = csv.writer(output)
    writer.writerow([
        "Topic", "Gap Type", "Severity", "Priority Score",
        "SEO Opportunity", "Monthly Volume", "Difficulty", "CPC",
        "Search Intent", "Intent Confidence", "Status",
    ])
    for gap, seo in rows:
        writer.writerow([
            gap.topic, gap.gap_type, f"{gap.severity:.2f}", f"{gap.priority_score:.2f}",
            f"{gap.seo_opportunity:.2f}",
            seo.monthly_volume if seo else 0,
            f"{seo.difficulty:.1f}" if seo and seo.difficulty is not None else "N/A",
            f"{seo.cpc:.2f}" if seo else "0.00",
            seo.search_intent if seo and seo.search_intent else "",
            f"{seo.intent_confidence:.2f}" if seo and seo.intent_confidence is not None else "",
            gap.status,
        ])

    output.seek(0)
    return StreamingResponse(
        output,
        media_type="text/csv",
        headers={"Content-Disposition": _attachment_header("content-intelligence_gaps", project_id, "csv")},
    )


@router.get("/{project_id}/gdpr-export")
async def gdpr_data_export(
    project_id: str,
    actor: dict = Depends(get_current_actor),
    db: AsyncSession = Depends(get_db),
):
    """GDPR-compliant full data export — all project data as JSON."""
    access = await require_project_access(project_id, actor, db, minimum_role="viewer")
    project = access.project

    # Domains and pages
    domains_r = await db.execute(select(Domain).where(Domain.project_id == project_id))
    domains = domains_r.scalars().all()

    pages_data = []
    for domain in domains:
        pages_r = await db.execute(select(Page).where(Page.domain_id == domain.id))
        for page in pages_r.scalars().all():
            pages_data.append({
                "url": page.url, "title": page.title, "word_count": page.word_count,
                "content_hash": page.content_hash,
                "sitemap_url": page.sitemap_url,
                "sitemap_lastmod": page.sitemap_lastmod.isoformat() if page.sitemap_lastmod else None,
                "sitemap_changefreq": page.sitemap_changefreq,
                "sitemap_priority": page.sitemap_priority,
                "crawled_at": page.crawled_at.isoformat() if page.crawled_at else None,
            })

    # Gaps
    gaps_r = await db.execute(select(ContentGap).where(ContentGap.project_id == project_id))
    gaps_data = [
        {
            "topic": g.topic, "gap_type": g.gap_type, "severity": g.severity,
            "priority_score": g.priority_score, "seo_opportunity": g.seo_opportunity,
            "status": g.status, "evidence": g.evidence,
            "sample_queries": g.sample_queries, "suggested_doc_title": g.suggested_doc_title,
        }
        for g in gaps_r.scalars().all()
    ]

    # Topics
    topics_r = await db.execute(select(TopicNode).where(TopicNode.project_id == project_id))
    topics_data = [
        {"name": t.name, "depth": t.depth, "coverage_score": t.coverage_score, "content_count": t.content_count}
        for t in topics_r.scalars().all()
    ]

    # Recommendations
    recs_r = await db.execute(
        select(StrategyRecommendation).where(StrategyRecommendation.project_id == project_id)
    )
    recs_data = [
        {
            "title": r.title, "description": r.description, "priority": r.priority,
            "category": r.category, "effort_estimate": r.effort_estimate,
            "impact_estimate": r.impact_estimate, "reasoning": r.reasoning,
            "evidence_items": r.evidence_items or [],
            "evidence_quality": r.evidence_quality or {},
            "status": r.status,
        }
        for r in recs_r.scalars().all()
    ]

    # Competitors
    comps_r = await db.execute(
        select(CompetitorDomain).where(CompetitorDomain.project_id == project_id)
    )
    comps_data = [
        {"url": c.url, "name": c.name, "page_count": c.page_count,
         "last_analyzed": c.last_analyzed.isoformat() if c.last_analyzed else None}
        for c in comps_r.scalars().all()
    ]

    export = {
        "export_type": "gdpr_full_data_export",
        "exported_at": utc_now().isoformat(),
        "project": {
            "id": project.id, "name": project.name, "description": project.description,
            "created_at": project.created_at.isoformat() if project.created_at else None,
        },
        "domains": [{"url": d.url, "sitemap_url": d.sitemap_url, "page_count": d.page_count} for d in domains],
        "pages": pages_data,
        "content_gaps": gaps_data,
        "topic_ontology": topics_data,
        "strategy_recommendations": recs_data,
        "competitors": comps_data,
    }

    return StreamingResponse(
        io.StringIO(json.dumps(export, indent=2, default=str)),
        media_type="application/json",
        headers={"Content-Disposition": _attachment_header("content-intelligence_gdpr_export", project_id, "json")},
    )
