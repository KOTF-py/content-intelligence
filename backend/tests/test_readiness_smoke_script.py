import importlib.util
import sys
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[2]
SCRIPT_PATH = REPO_ROOT / "scripts" / "smoke-test-readiness.py"


def _load_module():
    spec = importlib.util.spec_from_file_location("readiness_smoke", SCRIPT_PATH)
    module = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


def _ready_payload(**overrides):
    module = _load_module()
    checks = {
        check_name: {"ok": True, "status": "ok", "critical": True}
        for check_name in module.REQUIRED_READY_CHECKS
    }
    checks.update(overrides)
    return {"status": "ok", "service": "csip", "checks": checks}


class FakeResponse:
    def __init__(self, *, status_code=200, payload=None, text=""):
        self.status_code = status_code
        self._payload = payload
        self.text = text

    def raise_for_status(self):
        if self.status_code >= 400:
            raise RuntimeError(f"HTTP {self.status_code}")

    def json(self):
        if isinstance(self._payload, Exception):
            raise self._payload
        return self._payload


class FakeClient:
    def __init__(self, responses):
        self.responses = list(responses)
        self.urls = []

    async def get(self, url):
        self.urls.append(url)
        return self.responses.pop(0)


def test_readiness_failures_accepts_complete_payload():
    module = _load_module()

    assert module.readiness_failures(_ready_payload()) == []


def test_readiness_failures_reports_missing_enterprise_check():
    module = _load_module()
    payload = _ready_payload()
    del payload["checks"]["vector_chunks_table"]

    assert module.readiness_failures(payload) == ["vector_chunks_table: missing"]


def test_readiness_failures_reports_pgvector_detail():
    module = _load_module()
    payload = _ready_payload(
        pgvector={
            "ok": False,
            "status": "missing",
            "critical": True,
            "detail": "PostgreSQL vector extension is not installed",
        }
    )

    assert module.readiness_failures(payload) == [
        "pgvector: missing (PostgreSQL vector extension is not installed)"
    ]


@pytest.mark.asyncio
async def test_check_ready_calls_health_and_ready_endpoints():
    module = _load_module()
    client = FakeClient([
        FakeResponse(payload={"status": "ok"}),
        FakeResponse(payload=_ready_payload()),
    ])

    payload = await module.check_ready(client, "https://csip.example")

    assert payload["status"] == "ok"
    assert client.urls == [
        "https://csip.example/health",
        "https://csip.example/health/ready",
    ]


@pytest.mark.asyncio
async def test_check_ready_rejects_unready_payload():
    module = _load_module()
    payload = _ready_payload(
        pgvector={
            "ok": False,
            "status": "missing",
            "critical": True,
            "detail": "PostgreSQL vector extension is not installed",
        }
    )
    payload["status"] = "unready"
    client = FakeClient([
        FakeResponse(payload={"status": "ok"}),
        FakeResponse(status_code=503, payload=payload),
    ])

    with pytest.raises(RuntimeError) as exc:
        await module.check_ready(client, "https://csip.example")

    message = str(exc.value)
    assert "Content Intelligence readiness check failed" in message
    assert "pgvector: missing" in message


def test_readiness_parse_args_rejects_invalid_timeout(monkeypatch):
    module = _load_module()
    monkeypatch.setattr(sys, "argv", ["smoke-test-readiness.py", "--timeout-seconds", "0"])

    with pytest.raises(SystemExit):
        module.parse_args()
