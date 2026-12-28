"""One self-hosted workspace. The API and workers read the same provider choice."""

import re

import httpx
from sqlalchemy import select

from config import settings
from models.local_auth import LocalAccount


def cloud_ready():
    if settings.default_llm.lower().startswith("claude"):
        return bool(settings.allow_anthropic_only_llm and settings.anthropic_api_key)
    return bool(
        settings.openai_api_key
        or (settings.allow_anthropic_fallback_llm and settings.anthropic_api_key)
    )


def resolve(choice):
    if choice is None or choice == "cloud":
        return "cloud" if cloud_ready() else "off"
    if choice.startswith("ollama:") and valid_model(choice[7:]) and local_embeddings():
        return choice
    return "off"


async def active_choice(db=None):
    if not settings.local_auth:
        return "cloud"
    if db is None:
        from storage.postgres import AsyncSessionLocal

        async with AsyncSessionLocal() as session:
            return await active_choice(session)
    row = (
        await db.execute(
            select(LocalAccount.generation).where(LocalAccount.id == "owner")
        )
    ).one_or_none()
    return resolve(row[0]) if row else "off"


def local_embeddings():
    return not settings.embedding_model.lower().startswith("text-embedding")


def valid_model(name):
    return (
        isinstance(name, str)
        and len(name) <= 100
        and not re.search(r"cloud|remote|@|\.\.", name, re.IGNORECASE)
        and bool(re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9._/-]*:[a-zA-Z0-9._-]+", name))
    )


def client():
    return httpx.AsyncClient(
        base_url=f"http://{settings.ollama_host}:11434",
        timeout=httpx.Timeout(settings.llm_request_timeout_seconds, connect=3),
        trust_env=False,
        follow_redirects=False,
    )


async def local_models():
    async with client() as api:
        response = await api.get("/api/tags", timeout=4)
        models = response.raise_for_status().json()["models"]
        return sorted(
            {
                item["name"]
                for item in models
                if valid_model(item.get("name"))
                and not item.get("remote_host")
                and not item.get("remote_model")
                and item.get("size", 0) > 0
            }
        )


async def local_chat(model, system, prompt, max_tokens):
    if not valid_model(model) or not local_embeddings():
        raise ValueError("Invalid local configuration")
    async with client() as api:
        # Even a locally named alias can point at an Ollama cloud model.
        info = (
            (await api.post("/api/show", json={"model": model}))
            .raise_for_status()
            .json()
        )
        if (
            info.get("remote_host")
            or info.get("remote_model")
            or not info.get("model_info")
            or "completion" not in info.get("capabilities", [])
        ):
            raise ValueError("Not a local completion model")
        response = await api.post(
            "/api/chat",
            json={
                "model": model,
                "stream": False,
                "think": False,
                "format": "json",
                "options": {
                    "temperature": 0,
                    "num_predict": max_tokens,
                    "num_ctx": 8192,
                },
                "messages": [
                    {"role": "system", "content": system},
                    {"role": "user", "content": prompt},
                ],
            },
        )
        result = response.raise_for_status().json()
        if result.get("done") is not True or result.get("done_reason") == "length":
            raise ValueError("Incomplete response")
        return result["message"]["content"]
