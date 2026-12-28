"""Unit tests for GapTracker Redis persistence.

Uses fakeredis to avoid needing a real Redis instance. Verifies that:
- Weak queries are persisted to a Redis ZSET per project.
- Threshold and time-window logic still trigger gap analysis.
- Buffered queries survive a tracker re-instantiation (worker restart).
- Old entries are pruned by the analysis pass.
- stats() aggregates correctly across multiple projects.
"""

import asyncio
import json
import time
from collections.abc import AsyncGenerator
from unittest.mock import AsyncMock, MagicMock, patch

import fakeredis.aioredis
import pytest
import pytest_asyncio
from sqlalchemy.ext.asyncio import AsyncSession

# Importing the agent does NOT pull in storage.postgres or the FastAPI app, so
# we don't need the monkey-patching dance that tests/test_routes.py does.
from agents.gap_detection_agent import (
    _LAST_ANALYSIS_KEY,
    _QUERIES_KEY_PREFIX,
    GapTracker,
    _analysis_lock_key,
)

# ---------------------------------------------------------------------------
# Fixtures
# ---------------------------------------------------------------------------


@pytest_asyncio.fixture
async def fake_redis() -> AsyncGenerator[fakeredis.aioredis.FakeRedis, None]:
    r = fakeredis.aioredis.FakeRedis(decode_responses=True)
    try:
        yield r
    finally:
        await r.aclose()


@pytest.fixture
def patched(fake_redis):
    """Patch get_redis() in the agents module to return our fakeredis."""
    with patch("agents.gap_detection_agent.get_redis", return_value=fake_redis):
        yield fake_redis


def _mock_db_with_no_existing_gap() -> AsyncMock:
    """AsyncSession mock where _upsert_gap finds no existing gap (creates a new one)."""
    db = AsyncMock(spec=AsyncSession)
    exec_result = MagicMock()
    exec_result.scalar_one_or_none = MagicMock(return_value=None)
    db.execute = AsyncMock(return_value=exec_result)
    db.add = MagicMock()
    db.commit = AsyncMock()
    return db


# ---------------------------------------------------------------------------
# Tests
# ---------------------------------------------------------------------------


class TestGapTrackerRedisPersistence:
    @pytest.mark.asyncio
    async def test_log_weak_query_writes_to_redis(self, patched):
        tracker = GapTracker(threshold=10, analysis_interval_minutes=999)
        db = _mock_db_with_no_existing_gap()

        await tracker.log_weak_query("how to install foo bar", "proj-1", db)

        count = await patched.zcard(f"{_QUERIES_KEY_PREFIX}proj-1")
        assert count == 1
        # No analysis triggered (count < threshold and interval not elapsed).
        assert not db.add.called

    @pytest.mark.asyncio
    async def test_threshold_triggers_analysis_and_creates_gap(self, patched):
        tracker = GapTracker(threshold=3, analysis_interval_minutes=999)
        db = _mock_db_with_no_existing_gap()

        upsert_calls = []

        async def fake_upsert(self, project_id, topic, queries, db_):
            upsert_calls.append((project_id, topic, list(queries)))

        with patch.object(GapTracker, "_upsert_gap", fake_upsert):
            # All three queries reduce to topic_key "foo install" because
            # words of <=2 chars ("a", "is", "be") are filtered out.
            await tracker.log_weak_query("install foo a", "proj-1", db)
            await tracker.log_weak_query("install foo is", "proj-1", db)
            await tracker.log_weak_query("install foo be", "proj-1", db)

        assert len(upsert_calls) == 1, "expected exactly one cluster to upsert"
        assert upsert_calls[0][0] == "proj-1"
        assert upsert_calls[0][1] == "foo install"
        assert len(upsert_calls[0][2]) == 3

    @pytest.mark.asyncio
    async def test_old_entries_pruned_during_analysis(self, patched):
        tracker = GapTracker(threshold=2, analysis_interval_minutes=0)
        db = _mock_db_with_no_existing_gap()

        # Pre-seed an entry 90 minutes old.
        old_ts = time.time() - 5400
        old_payload = json.dumps({
            "query": "ancient query about stuff",
            "ts": old_ts,
            "result_count": 0,
            "avg_score": 0.0,
        })
        key = f"{_QUERIES_KEY_PREFIX}proj-1"
        await patched.zadd(key, {old_payload: old_ts})

        # Logging a fresh query triggers analysis (interval=0), which prunes >1h entries.
        await tracker.log_weak_query("fresh query about stuff", "proj-1", db)

        members = await patched.zrange(key, 0, -1)
        assert len(members) == 1
        assert "fresh query about stuff" in members[0]

    @pytest.mark.asyncio
    async def test_state_survives_tracker_recreation(self, patched):
        """Simulates a Celery worker restart: a new GapTracker instance still
        sees buffered queries because state is in Redis."""
        tracker_a = GapTracker(threshold=10, analysis_interval_minutes=999)
        db = _mock_db_with_no_existing_gap()

        await tracker_a.log_weak_query("first query about caching", "proj-1", db)
        await tracker_a.log_weak_query("second query about caching", "proj-1", db)

        # Discard tracker_a — instantiate a fresh one.
        tracker_b = GapTracker(threshold=10, analysis_interval_minutes=999)
        stats = await tracker_b.stats()

        assert stats["buffered_queries"] == 2
        assert stats["projects_tracked"] == 1
        assert stats["threshold"] == 10

    @pytest.mark.asyncio
    async def test_stats_aggregates_across_projects(self, patched):
        tracker = GapTracker(threshold=10, analysis_interval_minutes=999)
        db = _mock_db_with_no_existing_gap()

        await tracker.log_weak_query("alpha query one", "proj-1", db)
        await tracker.log_weak_query("alpha query two", "proj-1", db)
        await tracker.log_weak_query("beta query", "proj-2", db)

        stats = await tracker.stats()
        assert stats["buffered_queries"] == 3
        assert stats["projects_tracked"] == 2

    @pytest.mark.asyncio
    async def test_get_gaps_applies_exact_gap_filter(self):
        tracker = GapTracker(threshold=10, analysis_interval_minutes=999)
        db = AsyncMock(spec=AsyncSession)
        result = MagicMock()
        result.scalars.return_value.all.return_value = []
        db.execute = AsyncMock(return_value=result)

        gaps = await tracker.get_gaps("proj-1", db, gap_id="gap-linked-1")

        assert gaps == []
        stmt = db.execute.await_args.args[0]
        assert "content_gaps.id" in str(stmt)
        assert "gaplinked1" in str(stmt.compile(compile_kwargs={"literal_binds": True}))

    @pytest.mark.asyncio
    async def test_buffer_key_has_safety_ttl(self, patched):
        tracker = GapTracker(threshold=10, analysis_interval_minutes=999)
        db = _mock_db_with_no_existing_gap()

        await tracker.log_weak_query("query needing ttl", "proj-1", db)

        ttl = await patched.ttl(f"{_QUERIES_KEY_PREFIX}proj-1")
        # TTL should be set to ~7200s; allow a small margin.
        assert 7100 < ttl <= 7200

    @pytest.mark.asyncio
    async def test_last_analysis_persisted_after_run(self, patched):
        tracker = GapTracker(threshold=2, analysis_interval_minutes=0)
        db = _mock_db_with_no_existing_gap()

        async def fake_upsert(self, project_id, topic, queries, db_):
            pass

        with patch.object(GapTracker, "_upsert_gap", fake_upsert):
            await tracker.log_weak_query("install foo a", "proj-1", db)
            await tracker.log_weak_query("install foo is", "proj-1", db)

        last = await patched.get(_LAST_ANALYSIS_KEY)
        assert last is not None

    @pytest.mark.asyncio
    async def test_analysis_failure_rolls_back_and_releases_project_lock(self, patched):
        tracker = GapTracker(threshold=2, analysis_interval_minutes=0)
        db = _mock_db_with_no_existing_gap()

        async def failing_upsert(self, project_id, topic, queries, db_):
            raise RuntimeError("gap insert failed")

        with patch.object(GapTracker, "_upsert_gap", failing_upsert):
            await tracker.log_weak_query("install foo a", "proj-1", db)
            with pytest.raises(RuntimeError, match="gap insert failed"):
                await tracker.log_weak_query("install foo is", "proj-1", db)

        db.rollback.assert_awaited_once()
        assert await patched.get(_LAST_ANALYSIS_KEY) is None
        assert await patched.get(_analysis_lock_key("proj-1")) is None

    @pytest.mark.asyncio
    async def test_project_analysis_lock_prevents_concurrent_duplicate_analysis(self, patched):
        tracker = GapTracker(threshold=1, analysis_interval_minutes=0)
        db = _mock_db_with_no_existing_gap()
        started = asyncio.Event()
        release = asyncio.Event()
        calls = []

        async def fake_analyze(self, project_id, db_):
            calls.append(project_id)
            started.set()
            await release.wait()

        with patch.object(GapTracker, "_analyze_and_create_gaps", fake_analyze):
            first = asyncio.create_task(tracker._analyze_with_project_lock("proj-1", db))
            await started.wait()
            second = asyncio.create_task(tracker._analyze_with_project_lock("proj-1", db))
            await second
            release.set()
            await first

        assert calls == ["proj-1"]
        assert await patched.get(_analysis_lock_key("proj-1")) is None

    @pytest.mark.asyncio
    async def test_project_analysis_lock_release_preserves_replacement_token(self, patched):
        tracker = GapTracker(threshold=1, analysis_interval_minutes=0)
        db = _mock_db_with_no_existing_gap()
        lock_key = _analysis_lock_key("proj-1")

        async def fake_analyze(self, project_id, db_):
            await patched.set(lock_key, "replacement-token")

        with patch.object(GapTracker, "_analyze_and_create_gaps", fake_analyze):
            await tracker._analyze_with_project_lock("proj-1", db)

        assert await patched.get(lock_key) == "replacement-token"

    @pytest.mark.asyncio
    async def test_get_gaps_filters_by_assignee(self):
        tracker = GapTracker()
        db = AsyncMock(spec=AsyncSession)
        result = MagicMock()
        result.scalars.return_value.all.return_value = []
        db.execute = AsyncMock(return_value=result)

        await tracker.get_gaps("proj-1", db, assigned_to_user_id="user-alice")

        statement = str(db.execute.await_args.args[0])
        assert "content_gaps.assigned_to_user_id = :assigned_to_user_id_1" in statement

    @pytest.mark.asyncio
    async def test_get_gaps_filters_unassigned(self):
        tracker = GapTracker()
        db = AsyncMock(spec=AsyncSession)
        result = MagicMock()
        result.scalars.return_value.all.return_value = []
        db.execute = AsyncMock(return_value=result)

        await tracker.get_gaps("proj-1", db, unassigned=True)

        statement = str(db.execute.await_args.args[0])
        assert "content_gaps.assigned_to_user_id IS NULL" in statement
