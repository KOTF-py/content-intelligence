"""pgvector-backed vector store."""

import json
import math
import re
from typing import Any

from sqlalchemy import bindparam, text
from sqlalchemy.ext.asyncio import AsyncSession

from config import settings
from storage.postgres import AsyncSessionLocal


def _embedding_literal(embedding: list[float]) -> str:
    if len(embedding) != settings.embedding_dimension:
        raise ValueError(
            f"Embedding dimension mismatch: got {len(embedding)}, "
            f"expected {settings.embedding_dimension}"
        )

    values = []
    for value in embedding:
        f = float(value)
        if not math.isfinite(f):
            raise ValueError("Embedding contains non-finite value")
        values.append(f)
    return json.dumps(values, separators=(",", ":"))


def _with_metadata_filter(
    where: dict[str, Any] | None,
    params: dict[str, Any],
    prefix: str = "w",
) -> str:
    if not where:
        return ""

    if "$and" in where:
        if len(where) != 1:
            raise ValueError("$and metadata filter cannot be combined with sibling filters")
        clauses = where["$and"]
        if not isinstance(clauses, list) or not clauses:
            raise ValueError("$and metadata filter must be a non-empty list")
        parts = []
        for idx, item in enumerate(clauses):
            if not isinstance(item, dict) or not item:
                raise ValueError("$and metadata filter clauses must be non-empty objects")
            sql = _with_metadata_filter(item, params, f"{prefix}_{idx}")
            if sql:
                parts.append(f"({sql})")
        return " AND ".join(parts)

    parts = []
    for idx, (key, value) in enumerate(where.items()):
        param_name = f"{prefix}_{idx}"
        params[param_name] = json.dumps({key: value}, separators=(",", ":"))
        parts.append(f"metadata @> CAST(:{param_name} AS jsonb)")
    return " AND ".join(parts)


def _merge_filters(
    where: dict[str, Any] | None,
    project_id: str | None = None,
    org_id: str | None = None,
) -> dict[str, Any] | None:
    parts = []
    if where:
        parts.append(where)
    if project_id:
        parts.append({"project_id": project_id})
    if org_id:
        parts.append({"org_id": org_id})
    if len(parts) > 1:
        return {"$and": parts}
    return parts[0] if parts else None


async def get_or_create_collection(name: str = "csip_content") -> str:
    return name


async def add_documents(
    collection_name: str,
    ids: list[str],
    documents: list[str],
    embeddings: list[list[float]],
    metadatas: list[dict[str, Any]] | None = None,
    project_id: str | None = None,
    org_id: str | None = None,
    session: AsyncSession | None = None,
):
    """Upsert documents. Tenant identifiers are stamped into every metadata row."""
    if not (len(ids) == len(documents) == len(embeddings)):
        raise ValueError("ids, documents, and embeddings must have the same length")

    if metadatas is not None and len(metadatas) != len(ids):
        raise ValueError("metadatas must be the same length as ids")

    prepared_metadata = [dict(m) for m in (metadatas or [{} for _ in ids])]
    if project_id:
        for m in prepared_metadata:
            m["project_id"] = project_id
    if org_id:
        for m in prepared_metadata:
            m["org_id"] = org_id

    rows = [
        {
            "collection_name": collection_name,
            "id": ids[i],
            "document": documents[i],
            "embedding": _embedding_literal(embeddings[i]),
            "metadata": json.dumps(prepared_metadata[i], separators=(",", ":")),
        }
        for i in range(len(ids))
    ]

    if not rows:
        return

    sql = text("""
        INSERT INTO vector_chunks
            (collection_name, id, document, embedding, metadata, updated_at)
        VALUES
            (:collection_name, :id, :document, CAST(:embedding AS vector),
             CAST(:metadata AS jsonb), NOW())
        ON CONFLICT (collection_name, id)
        DO UPDATE SET
            document = EXCLUDED.document,
            embedding = EXCLUDED.embedding,
            metadata = EXCLUDED.metadata,
            updated_at = NOW()
    """)

    if session is not None:
        await session.execute(sql, rows)
        return

    async with AsyncSessionLocal() as db:
        await db.execute(sql, rows)
        await db.commit()


async def query_documents(
    collection_name: str,
    query_embedding: list[float],
    n_results: int = 10,
    where: dict[str, Any] | None = None,
    project_id: str | None = None,
    org_id: str | None = None,
) -> dict[str, Any]:
    if n_results <= 0:
        raise ValueError("n_results must be greater than zero")

    effective_where = _merge_filters(where, project_id=project_id, org_id=org_id)
    params: dict[str, Any] = {
        "collection_name": collection_name,
        "query_embedding": _embedding_literal(query_embedding),
        "limit": n_results,
    }
    where_sql = _with_metadata_filter(effective_where, params)
    if where_sql:
        where_sql = f"AND {where_sql}"

    sql = text(f"""
        SELECT id, document, metadata,
               embedding <=> CAST(:query_embedding AS vector) AS distance
        FROM vector_chunks
        WHERE collection_name = :collection_name
        {where_sql}
        ORDER BY embedding <=> CAST(:query_embedding AS vector)
        LIMIT :limit
    """)

    async with AsyncSessionLocal() as session:
        result = await session.execute(sql, params)
        rows = result.mappings().all()

    return {
        "ids": [[row["id"] for row in rows]],
        "documents": [[row["document"] for row in rows]],
        "metadatas": [[row["metadata"] or {} for row in rows]],
        "distances": [[float(row["distance"]) for row in rows]],
    }


async def get_collection_documents(
    collection_name: str,
    where: dict[str, Any] | None = None,
    project_id: str | None = None,
    org_id: str | None = None,
) -> dict[str, Any]:
    params: dict[str, Any] = {"collection_name": collection_name}
    effective_where = _merge_filters(where, project_id=project_id, org_id=org_id)
    where_sql = _with_metadata_filter(effective_where, params)
    if where_sql:
        where_sql = f"AND {where_sql}"

    async with AsyncSessionLocal() as session:
        result = await session.execute(
            text(f"""
                SELECT id, document, metadata
                FROM vector_chunks
                WHERE collection_name = :collection_name
                {where_sql}
            """),
            params,
        )
        rows = result.mappings().all()

    return {
        "ids": [row["id"] for row in rows],
        "documents": [row["document"] for row in rows],
        "metadatas": [row["metadata"] or {} for row in rows],
    }


async def collection_fingerprint(
    collection_name: str,
    where: dict[str, Any] | None = None,
    project_id: str | None = None,
    org_id: str | None = None,
) -> dict[str, Any]:
    """Return a cheap change fingerprint for a filtered vector collection."""
    params: dict[str, Any] = {"collection_name": collection_name}
    effective_where = _merge_filters(where, project_id=project_id, org_id=org_id)
    where_sql = _with_metadata_filter(effective_where, params)
    if where_sql:
        where_sql = f"AND {where_sql}"

    async with AsyncSessionLocal() as session:
        result = await session.execute(
            text(f"""
                SELECT COUNT(*) AS chunk_count, MAX(updated_at) AS last_indexed_at
                FROM vector_chunks
                WHERE collection_name = :collection_name
                {where_sql}
            """),
            params,
        )
        row = result.mappings().one()

    last_indexed_at = row["last_indexed_at"]
    return {
        "chunk_count": int(row["chunk_count"] or 0),
        "last_indexed_at": last_indexed_at.isoformat() if last_indexed_at else None,
    }


async def delete_by_metadata(
    collection_name: str,
    where: dict[str, Any],
    session: AsyncSession | None = None,
) -> int:
    params: dict[str, Any] = {"collection_name": collection_name}
    where_sql = _with_metadata_filter(where, params)
    if not where_sql:
        raise ValueError("delete_by_metadata requires a non-empty metadata filter")

    sql = text(f"""
        DELETE FROM vector_chunks
        WHERE collection_name = :collection_name
        AND {where_sql}
    """)

    if session is not None:
        result = await session.execute(sql, params)
        return max(int(result.rowcount or 0), 0)

    async with AsyncSessionLocal() as db:
        result = await db.execute(sql, params)
        await db.commit()
        return max(int(result.rowcount or 0), 0)


async def delete_by_metadata_all_collections(
    where: dict[str, Any],
    session: AsyncSession | None = None,
) -> int:
    """Delete vector rows matching metadata across every collection."""
    params: dict[str, Any] = {}
    where_sql = _with_metadata_filter(where, params)
    if not where_sql:
        raise ValueError("delete_by_metadata_all_collections requires a non-empty metadata filter")

    sql = text(f"""
        DELETE FROM vector_chunks
        WHERE {where_sql}
    """)

    if session is not None:
        result = await session.execute(sql, params)
        return max(int(result.rowcount or 0), 0)

    async with AsyncSessionLocal() as db:
        result = await db.execute(sql, params)
        await db.commit()
        return max(int(result.rowcount or 0), 0)


async def metadata_group_stats(
    collection_name: str,
    group_key: str,
    where: dict[str, Any] | None = None,
    session: AsyncSession | None = None,
    group_values: list[str] | None = None,
    project_id: str | None = None,
    org_id: str | None = None,
) -> dict[str, dict[str, Any]]:
    """Return chunk count and latest index timestamp grouped by one metadata key."""
    if not re.fullmatch(r"[A-Za-z0-9_]+", group_key):
        raise ValueError("Invalid metadata group key")

    normalized_group_values: list[str] | None = None
    if group_values is not None:
        normalized_group_values = list(dict.fromkeys(str(value) for value in group_values if value))
        if not normalized_group_values:
            return {}

    params: dict[str, Any] = {
        "collection_name": collection_name,
        "group_key": group_key,
    }
    effective_where = _merge_filters(where, project_id=project_id, org_id=org_id)
    where_sql = _with_metadata_filter(effective_where, params)
    if where_sql:
        where_sql = f"AND {where_sql}"
    group_values_sql = ""
    if normalized_group_values is not None:
        params["group_values"] = normalized_group_values
        group_values_sql = f"AND metadata ->> '{group_key}' IN :group_values"

    sql = text(f"""
        SELECT
            metadata ->> '{group_key}' AS group_value,
            COUNT(*) AS chunk_count,
            MAX(updated_at) AS last_indexed_at
        FROM vector_chunks
        WHERE collection_name = :collection_name
        AND metadata ? :group_key
        {where_sql}
        {group_values_sql}
        GROUP BY metadata ->> '{group_key}'
    """)
    if normalized_group_values is not None:
        sql = sql.bindparams(bindparam("group_values", expanding=True))

    if session is not None:
        result = await session.execute(sql, params)
        rows = result.mappings().all()
    else:
        async with AsyncSessionLocal() as db:
            result = await db.execute(sql, params)
            rows = result.mappings().all()

    return {
        row["group_value"]: {
            "chunk_count": int(row["chunk_count"] or 0),
            "last_indexed_at": row["last_indexed_at"],
        }
        for row in rows
        if row["group_value"]
    }


async def delete_stale_documents(
    collection_name: str,
    where: dict[str, Any],
    keep_ids: list[str],
    session: AsyncSession | None = None,
    project_id: str | None = None,
    org_id: str | None = None,
) -> int:
    params: dict[str, Any] = {"collection_name": collection_name}
    effective_where = _merge_filters(where, project_id=project_id, org_id=org_id)
    where_sql = _with_metadata_filter(effective_where, params)
    if not where_sql:
        raise ValueError("delete_stale_documents requires a non-empty metadata filter")

    keep_sql = ""
    if keep_ids:
        placeholders = []
        for idx, doc_id in enumerate(keep_ids):
            param_name = f"keep_id_{idx}"
            params[param_name] = doc_id
            placeholders.append(f":{param_name}")
        keep_sql = f"AND id NOT IN ({', '.join(placeholders)})"

    sql = text(f"""
        DELETE FROM vector_chunks
        WHERE collection_name = :collection_name
        AND {where_sql}
        {keep_sql}
    """)

    if session is not None:
        result = await session.execute(sql, params)
        return max(int(result.rowcount or 0), 0)

    async with AsyncSessionLocal() as db:
        result = await db.execute(sql, params)
        await db.commit()
        return max(int(result.rowcount or 0), 0)


async def collection_count(
    collection_name: str,
    where: dict[str, Any] | None = None,
    project_id: str | None = None,
    org_id: str | None = None,
) -> int:
    params: dict[str, Any] = {"collection_name": collection_name}
    effective_where = _merge_filters(where, project_id=project_id, org_id=org_id)
    where_sql = _with_metadata_filter(effective_where, params)
    if where_sql:
        where_sql = f"AND {where_sql}"

    async with AsyncSessionLocal() as session:
        result = await session.execute(
            text(f"""
                SELECT COUNT(*)
                FROM vector_chunks
                WHERE collection_name = :collection_name
                {where_sql}
            """),
            params,
        )
        return int(result.scalar() or 0)
