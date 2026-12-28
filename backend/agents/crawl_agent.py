"""Crawl agent — orchestrates sitemap discovery, page fetching, parsing, chunking, and embedding."""

import asyncio
import logging
import uuid
from datetime import datetime

from fastapi import HTTPException
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from agents.tools.content_parser import parse_html
from agents.tools.sitemap_parser import (
    SitemapEntry,
    discover_sitemap,
    fetch_sitemap_entries,
)
from agents.tools.web_scrape import fetch_page, fetch_robots_parser, robots_allows
from billing.deps import check_quota, get_effective_plan
from billing.usage import increment_usage
from config import settings
from models.domain import CrawlRun, CrawlRunUrl, DocumentEvent, Domain, Page, Project
from rag.chunker import chunk_by_headings
from rag.embeddings import EmbeddingModelUnavailable, embed_texts, get_embedder
from storage.vector_store import add_documents, delete_stale_documents
from utils.content_storage import retained_text_preview
from utils.time import parse_content_datetime, utc_now
from utils.url import configured_fetch_url_error, url_matches_domain

logger = logging.getLogger(__name__)

RETRYABLE_URL_STATUSES = {"pending", "running", "failed"}
ROBOTS_POLICIES = {"respect", "ignore", "block_all"}


def _event_metadata_value(value):
    if isinstance(value, datetime):
        return value.isoformat()
    if isinstance(value, dict):
        return {key: _event_metadata_value(item) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [_event_metadata_value(item) for item in value]
    return value


def _record_crawl_document_event(
    db: AsyncSession,
    *,
    project_id: str,
    actor_user_id: str | None,
    page: Page,
    action: str,
    crawl_run: CrawlRun,
    url_record: CrawlRunUrl,
    chunks_created: int,
    stale_chunks_deleted: int = 0,
) -> DocumentEvent:
    event = DocumentEvent(
        id=str(uuid.uuid4()),
        project_id=project_id,
        page_id=page.id,
        actor_user_id=actor_user_id,
        event_type="crawl_ingest",
        event_metadata=_event_metadata_value(
            {
                "action": action,
                "url": page.url,
                "title": page.title,
                "content_hash": page.content_hash,
                "word_count": page.word_count,
                "chunks_created": chunks_created,
                "stale_chunks_deleted": stale_chunks_deleted,
                "domain_id": page.domain_id,
                "crawl_run_id": crawl_run.id,
                "crawl_run_url_id": url_record.id,
                "ingest_job_id": page.ingest_job_id,
                "source_type": page.source_type,
                "source_label": page.source_label,
                "source_trust_label": page.source_trust_label,
                "sitemap_url": page.sitemap_url,
                "sitemap_lastmod": page.sitemap_lastmod,
                "sitemap_changefreq": page.sitemap_changefreq,
                "sitemap_priority": page.sitemap_priority,
            }
        ),
    )
    db.add(event)
    return event


def _domain_crawl_delay(domain: Domain) -> float:
    value = domain.crawl_delay_seconds
    if value is None:
        value = settings.crawl_delay_seconds
    return max(float(value or 0), 0.0)


def _domain_crawl_concurrency(domain: Domain) -> int:
    value = domain.crawl_max_concurrency or 1
    return min(max(int(value), 1), 10)


def _domain_robots_policy(domain: Domain) -> str:
    policy = (domain.crawl_robots_policy or "respect").strip().lower()
    return policy if policy in ROBOTS_POLICIES else "respect"


def _batched(items: list, size: int):
    for index in range(0, len(items), max(size, 1)):
        yield items[index:index + max(size, 1)]


def _configured_domain_sitemap_error(sitemap_url: str, domain_url: str) -> str | None:
    if error := configured_fetch_url_error(sitemap_url):
        return f"configured domain sitemap URL {error}"
    if not url_matches_domain(sitemap_url, domain_url):
        return "configured domain sitemap URL must use the domain host"
    return None


def _entry_from_url_record(record: CrawlRunUrl) -> SitemapEntry:
    return SitemapEntry(
        url=record.url,
        lastmod=record.sitemap_lastmod.isoformat() if record.sitemap_lastmod else None,
        changefreq=record.sitemap_changefreq,
        priority=record.sitemap_priority,
        sitemap_url=record.sitemap_url,
    )


async def _retry_entries_from_source_run(
    crawl_run: CrawlRun,
    db: AsyncSession,
) -> list[SitemapEntry]:
    if not crawl_run.retry_of_run_id:
        return []

    result = await db.execute(
        select(CrawlRunUrl)
        .where(
            CrawlRunUrl.crawl_run_id == crawl_run.retry_of_run_id,
            CrawlRunUrl.status.in_(RETRYABLE_URL_STATUSES),
        )
        .order_by(CrawlRunUrl.position, CrawlRunUrl.url)
    )
    return [_entry_from_url_record(record) for record in result.scalars().all()]


async def _ensure_url_records(
    crawl_run: CrawlRun,
    entries: list[SitemapEntry],
    db: AsyncSession,
) -> None:
    existing_result = await db.execute(
        select(CrawlRunUrl).where(CrawlRunUrl.crawl_run_id == crawl_run.id)
    )
    existing = {record.url: record for record in existing_result.scalars().all()}

    for position, entry in enumerate(entries):
        record = existing.get(entry.url)
        if not record:
            record = CrawlRunUrl(
                crawl_run_id=crawl_run.id,
                url=entry.url,
                status="pending",
            )
            db.add(record)
        elif record.status == "running":
            record.status = "pending"

        record.position = position
        record.sitemap_url = entry.sitemap_url
        record.sitemap_lastmod = parse_content_datetime(entry.lastmod, sitemap=True)
        record.sitemap_changefreq = entry.changefreq
        record.sitemap_priority = entry.priority
        record.updated_at = utc_now()

    await db.flush()


async def _url_records_to_process(crawl_run_id: str, db: AsyncSession) -> list[CrawlRunUrl]:
    result = await db.execute(
        select(CrawlRunUrl)
        .where(
            CrawlRunUrl.crawl_run_id == crawl_run_id,
            CrawlRunUrl.status.in_(RETRYABLE_URL_STATUSES),
        )
        .order_by(CrawlRunUrl.position, CrawlRunUrl.url)
    )
    return result.scalars().all()


async def _existing_pages_by_url(
    domain_id: str,
    urls: list[str],
    db: AsyncSession,
) -> dict[str, Page]:
    unique_urls = list(dict.fromkeys(urls))
    if not unique_urls:
        return {}

    result = await db.execute(
        select(Page).where(
            Page.domain_id == domain_id,
            Page.url.in_(unique_urls),
        )
    )
    return {page.url: page for page in result.scalars().all()}


async def _refresh_run_counters(crawl_run: CrawlRun, db: AsyncSession) -> None:
    result = await db.execute(
        select(
            CrawlRunUrl.status,
            func.count(CrawlRunUrl.id),
            func.coalesce(func.sum(CrawlRunUrl.chunks_created), 0),
        )
        .where(CrawlRunUrl.crawl_run_id == crawl_run.id)
        .group_by(CrawlRunUrl.status)
    )
    status_counts = {row[0]: int(row[1] or 0) for row in result.all()}
    chunks_result = await db.execute(
        select(func.coalesce(func.sum(CrawlRunUrl.chunks_created), 0))
        .where(CrawlRunUrl.crawl_run_id == crawl_run.id)
    )
    crawl_run.scheduled_url_count = sum(status_counts.values())
    crawl_run.processed_url_count = sum(
        status_counts.get(status, 0) for status in ("completed", "skipped", "failed")
    )
    crawl_run.skipped_url_count = status_counts.get("skipped", 0)
    crawl_run.failed_url_count = status_counts.get("failed", 0)
    crawl_run.pages_crawled = status_counts.get("completed", 0)
    crawl_run.chunks_created = int(chunks_result.scalar() or 0)
    crawl_run.updated_at = utc_now()


async def _fetch_crawl_batch(
    url_records: list[CrawlRunUrl],
    domain: Domain,
    *,
    robots_policy: str,
    robots_parser,
    delay_seconds: float,
    concurrency: int,
) -> dict[str, dict]:
    semaphore = asyncio.Semaphore(max(concurrency, 1))
    results: dict[str, dict] = {}

    async def _fetch(record: CrawlRunUrl):
        url = record.url
        async with semaphore:
            if not url_matches_domain(url, domain.url):
                results[record.id] = {"status": "skipped", "reason": "Off-domain URL"}
                return
            if robots_policy == "block_all":
                results[record.id] = {"status": "skipped", "reason": "Domain crawl robots policy blocks fetching"}
                return
            if robots_policy == "respect" and not robots_allows(robots_parser, url):
                results[record.id] = {"status": "skipped", "reason": "Disallowed by robots.txt"}
                return

            html = await fetch_page(url, allowed_domain_url=domain.url)
            if delay_seconds > 0:
                await asyncio.sleep(delay_seconds)
            results[record.id] = {"status": "fetched" if html else "skipped", "html": html}

    await asyncio.gather(*[_fetch(record) for record in url_records])
    return results


async def crawl_domain(
    domain_id: str,
    db: AsyncSession,
    initiated_by_user_id: str | None = None,
    ingest_job_id: str | None = None,
) -> dict:
    """Full crawl pipeline for a domain: discover sitemap -> fetch pages -> parse -> embed.

    Returns summary stats.
    """
    result = await db.execute(select(Domain).where(Domain.id == domain_id))
    domain = result.scalar_one_or_none()
    if not domain:
        return {"error": "Domain not found"}

    project_result = await db.execute(select(Project).where(Project.id == domain.project_id))
    project = project_result.scalar_one_or_none()
    org_id = project.org_id if project else None
    usage_plan = await get_effective_plan(db, org_id, project_id=domain.project_id) if org_id else None
    meter_pages = bool(usage_plan and usage_plan["billing_mode"] != "disabled")
    enforce_page_limit = bool(meter_pages and usage_plan["limits"].get("pages_per_month") is not None)

    run_id = ingest_job_id or str(uuid.uuid4())
    ingest_job_id = run_id
    now = utc_now()
    run_result = await db.execute(select(CrawlRun).where(CrawlRun.id == run_id))
    crawl_run = run_result.scalar_one_or_none()
    if not crawl_run:
        crawl_run = CrawlRun(
            id=run_id,
            project_id=domain.project_id,
            domain_id=domain_id,
            ingest_job_id=run_id,
            status="running",
            initiated_by_user_id=initiated_by_user_id,
            started_at=now,
        )
        db.add(crawl_run)
    else:
        crawl_run.status = "running"
        crawl_run.started_at = crawl_run.started_at or now
        crawl_run.updated_at = now

    domain.crawl_status = "crawling"
    await db.commit()

    pages_crawled = 0
    pages_errored = 0
    chunks_created = 0
    sitemap_url = domain.sitemap_url

    try:
        if sitemap_url and (sitemap_error := _configured_domain_sitemap_error(sitemap_url, domain.url)):
            logger.warning(
                "Rejecting stored sitemap URL for domain %s: %s",
                domain_id,
                sitemap_error,
            )
            raise ValueError(sitemap_error)

        if not sitemap_url:
            sitemap_url = await discover_sitemap(domain.url)
            if sitemap_url:
                domain.sitemap_url = sitemap_url
                await db.commit()

        sitemap_entries = await _retry_entries_from_source_run(crawl_run, db)
        if not sitemap_entries and sitemap_url:
            sitemap_entries = await fetch_sitemap_entries(sitemap_url, settings.max_pages_per_crawl)

        if not sitemap_entries:
            sitemap_entries = [SitemapEntry(url=domain.url)]

        await _ensure_url_records(crawl_run, sitemap_entries, db)
        await _refresh_run_counters(crawl_run, db)
        await db.commit()

        embedder = get_embedder()
        crawl_delay_seconds = _domain_crawl_delay(domain)
        crawl_concurrency = _domain_crawl_concurrency(domain)
        robots_policy = _domain_robots_policy(domain)
        robots_parser = await fetch_robots_parser(domain.url) if robots_policy == "respect" else None

        url_records = await _url_records_to_process(crawl_run.id, db)
        for batch in _batched(url_records, crawl_concurrency):
            for url_record in batch:
                url_record.status = "running"
                url_record.attempts = (url_record.attempts or 0) + 1
                url_record.started_at = utc_now()
                url_record.completed_at = None
                url_record.last_error = None
                url_record.updated_at = utc_now()
                crawl_run.last_url = url_record.url
                crawl_run.updated_at = utc_now()
            await db.commit()

            fetch_results = await _fetch_crawl_batch(
                batch,
                domain,
                robots_policy=robots_policy,
                robots_parser=robots_parser,
                delay_seconds=crawl_delay_seconds,
                concurrency=crawl_concurrency,
            )
            fetched_urls = [
                record.url
                for record in batch
                if (fetch_results.get(record.id) or {}).get("status") == "fetched"
            ]
            existing_pages = await _existing_pages_by_url(domain_id, fetched_urls, db)

            for url_record in batch:
                url_record_id = url_record.id
                url = url_record.url
                fetch_result = fetch_results.get(url_record.id) or {}
                if fetch_result.get("status") != "fetched":
                    if fetch_result.get("reason"):
                        logger.debug("Skipping %s: %s", url, fetch_result["reason"])
                    url_record.status = "skipped"
                    url_record.last_error = fetch_result.get("reason")
                    url_record.completed_at = utc_now()
                    url_record.updated_at = utc_now()
                    crawl_run.last_url = url
                    await _refresh_run_counters(crawl_run, db)
                    await db.commit()
                    continue

                try:
                    if enforce_page_limit and org_id:
                        try:
                            await check_quota(
                                db,
                                org_id,
                                "pages_per_month",
                                project_id=domain.project_id,
                            )
                        except HTTPException as exc:
                            url_record.status = "skipped"
                            url_record.last_error = str(getattr(exc, "detail", exc))
                            url_record.completed_at = utc_now()
                            url_record.updated_at = utc_now()
                            crawl_run.last_url = url
                            await _refresh_run_counters(crawl_run, db)
                            await db.commit()
                            continue

                    html = fetch_result.get("html")
                    parsed = parse_html(html, url)
                    if parsed.word_count < 50:
                        url_record.status = "skipped"
                        url_record.word_count = parsed.word_count
                        url_record.completed_at = utc_now()
                        url_record.updated_at = utc_now()
                        crawl_run.last_url = url
                        await _refresh_run_counters(crawl_run, db)
                        await db.commit()
                        continue

                    page = existing_pages.get(url)
                    page_changed = not page or page.content_hash != parsed.content_hash
                    crawl_event_action = "created" if not page else "updated" if page_changed else None
                    retained_content = retained_text_preview(
                        parsed.content,
                        settings.max_crawl_content_chars,
                    )

                    pub_dt = parse_content_datetime(parsed.published_at) or (page.published_at if page else None)
                    if page and page_changed:
                        page.title = parsed.title
                        page.content = retained_content
                        page.content_hash = parsed.content_hash
                        page.word_count = parsed.word_count
                        page.headings_json = parsed.headings
                        page.crawled_at = utc_now()
                        page.published_at = pub_dt
                        page.updated_by_user_id = initiated_by_user_id
                        page.ingest_job_id = ingest_job_id
                    elif not page:
                        page = Page(
                            domain_id=domain_id,
                            url=url,
                            title=parsed.title,
                            content=retained_content,
                            content_hash=parsed.content_hash,
                            word_count=parsed.word_count,
                            headings_json=parsed.headings,
                            published_at=pub_dt,
                            source_type="crawl",
                            source_label=url_record.sitemap_url or domain.url,
                            source_trust_label="owned_site",
                            retention_policy="standard",
                            legal_hold=False,
                            created_by_user_id=initiated_by_user_id,
                            updated_by_user_id=initiated_by_user_id,
                            ingest_job_id=ingest_job_id,
                        )
                        db.add(page)
                        existing_pages[url] = page
                    elif page:
                        page.updated_by_user_id = initiated_by_user_id
                        page.ingest_job_id = ingest_job_id
                    page.sitemap_url = url_record.sitemap_url
                    page.sitemap_lastmod = url_record.sitemap_lastmod
                    page.sitemap_changefreq = url_record.sitemap_changefreq
                    page.sitemap_priority = url_record.sitemap_priority
                    await db.flush()

                    chunks = chunk_by_headings(parsed.content, parsed.headings, url)
                    ids = [f"{page.id}:{idx}" for idx, _ in enumerate(chunks)]
                    if chunks:
                        docs = [c["content"] for c in chunks]
                        embeddings = await embed_texts(docs, embedder=embedder)
                        metadatas = [
                            {
                                "domain_id": domain_id,
                                "page_id": page.id,
                                "url": c["url"],
                                "heading_path": c["heading_path"],
                                "position": c["position"],
                                "org_id": org_id,
                                "source_type": "crawl",
                                "source_label": url_record.sitemap_url or domain.url,
                                "source_trust_label": page.source_trust_label or "owned_site",
                                "retention_policy": page.retention_policy or "standard",
                                "retention_expires_at": page.retention_expires_at.isoformat()
                                if page.retention_expires_at else None,
                                "legal_hold": bool(page.legal_hold),
                                "created_by_user_id": page.created_by_user_id,
                                "updated_by_user_id": initiated_by_user_id,
                                "ingest_job_id": ingest_job_id,
                                "sitemap_url": page.sitemap_url,
                                "sitemap_lastmod": page.sitemap_lastmod.isoformat() if page.sitemap_lastmod else None,
                                "sitemap_changefreq": page.sitemap_changefreq,
                                "sitemap_priority": page.sitemap_priority,
                            }
                            for c in chunks
                        ]
                        await add_documents(
                            "csip_content",
                            ids,
                            docs,
                            embeddings,
                            metadatas,
                            project_id=domain.project_id,
                            org_id=org_id,
                            session=db,
                        )
                        chunks_created += len(chunks)
                    stale_chunks_deleted = await delete_stale_documents(
                        "csip_content",
                        {"page_id": page.id},
                        ids,
                        session=db,
                        project_id=domain.project_id,
                        org_id=org_id,
                    )
                    if crawl_event_action:
                        _record_crawl_document_event(
                            db,
                            project_id=domain.project_id,
                            actor_user_id=initiated_by_user_id,
                            page=page,
                            action=crawl_event_action,
                            crawl_run=crawl_run,
                            url_record=url_record,
                            chunks_created=len(chunks),
                            stale_chunks_deleted=stale_chunks_deleted,
                        )

                    url_record.status = "completed"
                    url_record.page_id = page.id
                    url_record.word_count = parsed.word_count
                    url_record.chunks_created = len(chunks)
                    url_record.completed_at = utc_now()
                    url_record.updated_at = utc_now()
                    pages_crawled += 1
                    if meter_pages and org_id:
                        await increment_usage(
                            db,
                            org_id,
                            "pages_per_month",
                            project_id=domain.project_id,
                        )
                    crawl_run.last_url = url
                    crawl_run.last_error = None
                    await _refresh_run_counters(crawl_run, db)
                    await db.commit()
                except Exception as e:
                    await db.rollback()
                    pages_errored += 1
                    if isinstance(e, EmbeddingModelUnavailable):
                        logger.error("Crawl stopped because the local embedding model could not load")
                    else:
                        logger.exception("Error processing %s", url)

                    domain_result = await db.execute(select(Domain).where(Domain.id == domain_id))
                    domain = domain_result.scalar_one_or_none()
                    run_result = await db.execute(select(CrawlRun).where(CrawlRun.id == run_id))
                    crawl_run = run_result.scalar_one_or_none()
                    record_result = await db.execute(select(CrawlRunUrl).where(CrawlRunUrl.id == url_record_id))
                    url_record = record_result.scalar_one_or_none()
                    if url_record:
                        url_record.status = "failed"
                        url_record.last_error = f"{type(e).__name__}: {str(e)[:1800]}"
                        url_record.completed_at = utc_now()
                        url_record.updated_at = utc_now()
                    if crawl_run:
                        crawl_run.last_url = url
                        crawl_run.last_error = f"{type(e).__name__}: {str(e)[:1800]}"
                        await _refresh_run_counters(crawl_run, db)
                    await db.commit()
                    if isinstance(e, EmbeddingModelUnavailable):
                        # All remaining URLs need the same model. Keep them retryable.
                        raise

        total_attempted = pages_crawled + pages_errored
        if total_attempted > 0 and pages_errored / total_attempted > 0.5:
            domain.crawl_status = "failed"
            failure_message = (
                f"Crawl failed: {pages_errored}/{total_attempted} pages errored "
                f"({pages_errored / total_attempted:.0%} failure rate exceeds 50% threshold)"
            )
            if crawl_run:
                crawl_run.status = "failed"
                crawl_run.completed_at = utc_now()
                crawl_run.last_error = failure_message
            await db.commit()
            raise RuntimeError(failure_message)

        page_count_result = await db.execute(select(func.count(Page.id)).where(Page.domain_id == domain_id))
        domain.page_count = int(page_count_result.scalar() or 0)
        domain.last_crawl = utc_now()
        domain.crawl_status = "completed"
        if crawl_run:
            crawl_run.status = "completed"
            await _refresh_run_counters(crawl_run, db)
            crawl_run.completed_at = utc_now()
            crawl_run.updated_at = utc_now()
        await db.commit()

        return {
            "pages_crawled": pages_crawled,
            "pages_errored": pages_errored,
            "pages_skipped": (crawl_run.skipped_url_count if crawl_run else 0) or 0,
            "chunks_created": chunks_created,
            "domain_id": domain_id,
            "crawl_run_id": crawl_run.id if crawl_run else run_id,
            "ingest_job_id": ingest_job_id,
        }
    except Exception as e:
        await db.rollback()
        domain_result = await db.execute(select(Domain).where(Domain.id == domain_id))
        domain = domain_result.scalar_one_or_none()
        run_result = await db.execute(select(CrawlRun).where(CrawlRun.id == run_id))
        crawl_run = run_result.scalar_one_or_none()
        if domain:
            domain.crawl_status = "failed"
        if crawl_run:
            crawl_run.status = "failed"
            await _refresh_run_counters(crawl_run, db)
            crawl_run.completed_at = utc_now()
            crawl_run.updated_at = utc_now()
            crawl_run.last_error = crawl_run.last_error or f"{type(e).__name__}: {str(e)[:1800]}"
        await db.commit()
        raise
