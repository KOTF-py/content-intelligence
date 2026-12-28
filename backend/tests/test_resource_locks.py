from unittest.mock import AsyncMock

import pytest

from api.resource_locks import acquire_site_config_lock, site_config_lock_key


def test_site_config_lock_key_scopes_resource_project_and_url():
    assert (
        site_config_lock_key("owned_domain", "project-1", "https://example.com/")
        == "site-config:owned_domain:project-1:https://example.com/"
    )


@pytest.mark.asyncio
async def test_acquire_site_config_lock_uses_transaction_advisory_lock():
    db = AsyncMock()

    await acquire_site_config_lock(
        db,
        resource_type="competitor_domain",
        project_id="project-1",
        canonical_url="https://competitor.example/",
    )

    statement = str(db.execute.await_args.args[0])
    params = db.execute.await_args.args[1]
    assert "pg_advisory_xact_lock" in statement
    assert params == {
        "lock_key": "site-config:competitor_domain:project-1:https://competitor.example/",
    }
