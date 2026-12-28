"""Gap Detection Agent.

Tracks failed/weak queries and proactively identifies content coverage gaps
by comparing ingested content against expected topic coverage.

State is persisted in Redis (ZSET per project) so it survives Celery worker
restarts.
"""

import json
import logging
import threading
import time
import uuid
from collections import defaultdict
from datetime import datetime, timedelta
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from cache.redis_client import get_redis
from models.gap import ContentGap
from utils.time import utc_now

logger = logging.getLogger(__name__)


_QUERIES_KEY_PREFIX = "csip:gap_tracker:queries:"
_LAST_ANALYSIS_KEY = "csip:gap_tracker:last_analysis"
_ANALYSIS_LOCK_KEY_PREFIX = "csip:gap_tracker:analysis_lock:"
_ANALYSIS_LOCK_TTL_SECONDS = 300
_BUFFER_TTL_SECONDS = 7200  # 2h safety net beyond the 1h pruning window


def _queries_key(project_id: str) -> str:
    return f"{_QUERIES_KEY_PREFIX}{project_id}"


def _analysis_lock_key(project_id: str) -> str:
    return f"{_ANALYSIS_LOCK_KEY_PREFIX}{project_id}"


class GapTracker:
    """Tracks weak search results and clusters them into content gaps.

    Flow:
    1. Every weak/no-result search calls log_weak_query()
    2. Failed queries are buffered in Redis (per project) as a sorted set
       scored by timestamp.
    3. When a project's buffer reaches threshold, we cluster by topic
       and persist clusters as ContentGap rows.
    """

    def __init__(self, threshold: int = 5, analysis_interval_minutes: int = 10):
        self._analysis_interval = timedelta(minutes=analysis_interval_minutes)
        self._threshold = threshold

    async def log_weak_query(
        self,
        query: str,
        project_id: str,
        db: AsyncSession,
        result_count: int = 0,
        avg_score: float = 0.0,
    ):
        """Log a query that returned weak or no results."""
        redis = get_redis()
        key = _queries_key(project_id)
        now = time.time()
        payload = json.dumps({
            "query": query.strip(),
            "ts": now,
            "result_count": result_count,
            "avg_score": avg_score,
        })

        async with redis.pipeline(transaction=True) as pipe:
            pipe.zadd(key, {payload: now})
            pipe.zcard(key)
            pipe.expire(key, _BUFFER_TTL_SECONDS)
            results = await pipe.execute()
        count = results[1]

        last_iso = await redis.get(_LAST_ANALYSIS_KEY)
        last = datetime.fromisoformat(last_iso) if last_iso else datetime.min
        should_analyze = (
            count >= self._threshold
            or utc_now() - last > self._analysis_interval
        )
        if should_analyze:
            await self._analyze_with_project_lock(project_id, db)

    async def _analyze_with_project_lock(self, project_id: str, db: AsyncSession):
        redis = get_redis()
        lock_key = _analysis_lock_key(project_id)
        token = str(uuid.uuid4())
        acquired = await redis.set(
            lock_key,
            token,
            nx=True,
            ex=_ANALYSIS_LOCK_TTL_SECONDS,
        )
        if not acquired:
            logger.debug("Gap analysis already running for project %s", project_id)
            return

        try:
            await self._analyze_and_create_gaps(project_id, db)
        finally:
            current_token = await redis.get(lock_key)
            if current_token == token:
                await redis.delete(lock_key)

    async def _analyze_and_create_gaps(self, project_id: str, db: AsyncSession):
        redis = get_redis()
        key = _queries_key(project_id)

        # Prune entries older than 1 hour before considering the buffer.
        cutoff = time.time() - 3600
        await redis.zremrangebyscore(key, 0, cutoff)

        members = await redis.zrange(key, 0, -1)
        buffer = [json.loads(m) for m in members]
        if len(buffer) < self._threshold:
            return

        try:
            clusters: dict[str, list[str]] = defaultdict(list)
            for item in buffer:
                q = item["query"].lower().strip()
                words = [w for w in q.split() if len(w) > 2][:5]
                topic_key = " ".join(sorted(words))
                clusters[topic_key].append(item["query"])

            for topic_key, queries in clusters.items():
                if len(queries) >= self._threshold:
                    await self._upsert_gap(project_id, topic_key, queries, db)

            # A failed batch must not delay the next attempt.
            await redis.set(_LAST_ANALYSIS_KEY, utc_now().isoformat())
        except Exception:
            await db.rollback()
            logger.exception(
                "Gap analysis failed for project %s with %d buffered queries",
                project_id,
                len(buffer),
            )
            raise

    async def _upsert_gap(
        self, project_id: str, topic: str, sample_queries: list[str], db: AsyncSession
    ):
        result = await db.execute(
            select(ContentGap).where(
                ContentGap.project_id == project_id,
                ContentGap.topic == topic,
                ContentGap.status == "open",
            )
        )
        existing = result.scalar_one_or_none()

        if existing:
            existing.frequency += len(sample_queries)
            existing_samples = existing.sample_queries or []
            for q in sample_queries:
                if q not in existing_samples:
                    existing_samples.append(q)
            existing.sample_queries = existing_samples[:20]
            existing.updated_at = utc_now()
        else:
            gap = ContentGap(
                id=str(uuid.uuid4()),
                project_id=project_id,
                topic=topic,
                gap_type="missing",
                severity=0.5,
                sample_queries=sample_queries[:10],
                frequency=len(sample_queries),
                status="open",
                suggested_doc_title=f"Documentation: {topic.title()}",
            )
            db.add(gap)
            logger.info("New content gap: '%s' (%d failures)", topic, len(sample_queries))

        await db.commit()

    async def get_gaps(
        self, project_id: str, db: AsyncSession,
        status: str | None = None, skip: int = 0, limit: int = 50,
        assigned_to_user_id: str | None = None,
        unassigned: bool = False,
        gap_id: str | None = None,
    ) -> list[dict[str, Any]]:
        stmt = (
            select(ContentGap)
            .where(ContentGap.project_id == project_id)
            .order_by(ContentGap.priority_score.desc(), ContentGap.frequency.desc())
            .offset(skip)
            .limit(limit)
        )
        if gap_id:
            stmt = stmt.where(ContentGap.id == gap_id)
        if status:
            stmt = stmt.where(ContentGap.status == status)
        if assigned_to_user_id:
            stmt = stmt.where(ContentGap.assigned_to_user_id == assigned_to_user_id)
        elif unassigned:
            stmt = stmt.where(ContentGap.assigned_to_user_id.is_(None))

        result = await db.execute(stmt)
        gaps = result.scalars().all()
        return [
            {
                "id": g.id, "topic": g.topic, "gap_type": g.gap_type,
                "severity": g.severity, "seo_opportunity": g.seo_opportunity,
                "priority_score": g.priority_score, "status": g.status,
                "assigned_to_user_id": g.assigned_to_user_id,
                "last_activity_at": g.last_activity_at.isoformat() if g.last_activity_at else None,
                "evidence": g.evidence, "sample_queries": g.sample_queries,
                "frequency": g.frequency, "suggested_doc_title": g.suggested_doc_title,
                "created_at": g.created_at.isoformat() if g.created_at else None,
                "updated_at": g.updated_at.isoformat() if g.updated_at else None,
            }
            for g in gaps
        ]

    async def stats(self) -> dict[str, Any]:
        redis = get_redis()
        keys = await redis.keys(f"{_QUERIES_KEY_PREFIX}*")
        total = 0
        for k in keys:
            total += await redis.zcard(k)
        last = await redis.get(_LAST_ANALYSIS_KEY)
        return {
            "buffered_queries": total,
            "projects_tracked": len(keys),
            "threshold": self._threshold,
            "last_analysis": last,
        }


_lock = threading.Lock()
_gap_tracker: GapTracker | None = None


def get_gap_tracker() -> GapTracker:
    global _gap_tracker
    if _gap_tracker is None:
        with _lock:
            if _gap_tracker is None:
                _gap_tracker = GapTracker()
    return _gap_tracker
