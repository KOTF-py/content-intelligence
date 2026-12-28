import ast
import re
from pathlib import Path
from urllib.parse import unquote, urlsplit

REPO_ROOT = Path(__file__).resolve().parents[2]
AUDITED_UNUSED_IMPORT_FILES = (
    REPO_ROOT / "backend/agents/orchestrator.py",
    REPO_ROOT / "backend/agents/tools/seo_api.py",
    REPO_ROOT / "backend/api/routes_ingest.py",
)
AUDITED_DEFERRED_IMPORT_FILES = (
    REPO_ROOT / "backend/agents/analysis_agent.py",
    REPO_ROOT / "backend/agents/coverage_scorer.py",
)
RUNTIME_IMPORT_ROOT = REPO_ROOT / "backend"
REQUIREMENTS_FILES = (
    REPO_ROOT / "backend/requirements.txt",
    REPO_ROOT / "backend/requirements-dev.txt",
    REPO_ROOT / "backend/requirements-ocr.txt",
)
PUBLIC_GUIDES = (
    REPO_ROOT / "README.md",
    REPO_ROOT / "docs/SELF_HOST.md",
    REPO_ROOT / "docs/MARKETING_CONNECTORS.md",
)
ACTIVE_DOCS = (*PUBLIC_GUIDES, REPO_ROOT / ".env.example")
LEGACY_ACTIVE_GUIDANCE_PATTERNS = (
    "Anthropic-first",
    "OpenAI-fallback",
    "ChromaDB /",
    "FastAPI / ChromaDB",
    "ChromaDB Tenant Isolation",
    "`backend/storage/chroma_store.py`",
)


def _tree(path: Path) -> ast.AST:
    tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
    for parent in ast.walk(tree):
        for child in ast.iter_child_nodes(parent):
            child.parent = parent
    return tree


def _imported_names(tree: ast.AST) -> list[tuple[str, int, str]]:
    imported = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                imported.append((alias.asname or alias.name.split(".")[0], node.lineno, alias.name))
        elif isinstance(node, ast.ImportFrom):
            if node.module == "__future__":
                continue
            for alias in node.names:
                imported.append((alias.asname or alias.name, node.lineno, f"{node.module}.{alias.name}"))
    return imported


def _used_names(tree: ast.AST) -> set[str]:
    return {node.id for node in ast.walk(tree) if isinstance(node, ast.Name)}


def test_audited_files_do_not_regress_unused_imports():
    failures = []
    for path in AUDITED_UNUSED_IMPORT_FILES:
        tree = _tree(path)
        used = _used_names(tree)
        for name, lineno, source in _imported_names(tree):
            if name not in used:
                failures.append(f"{path.relative_to(REPO_ROOT)}:{lineno} {name} ({source})")

    assert failures == []


def test_analysis_and_coverage_scorer_do_not_use_deferred_imports():
    failures = []
    for path in AUDITED_DEFERRED_IMPORT_FILES:
        tree = _tree(path)
        for node in ast.walk(tree):
            if isinstance(node, (ast.Import, ast.ImportFrom)) and not isinstance(
                getattr(node, "parent", None),
                ast.Module,
            ):
                failures.append(f"{path.relative_to(REPO_ROOT)}:{node.lineno}")

    assert failures == []


def test_runtime_python_does_not_import_chromadb():
    failures = []
    for path in RUNTIME_IMPORT_ROOT.rglob("*.py"):
        if "tests" in path.relative_to(RUNTIME_IMPORT_ROOT).parts:
            continue
        tree = _tree(path)
        for _, lineno, source in _imported_names(tree):
            if source == "chromadb" or source.startswith("chromadb."):
                failures.append(f"{path.relative_to(REPO_ROOT)}:{lineno} {source}")
            if source == "storage.chroma_store" or source.startswith("storage.chroma_store."):
                failures.append(f"{path.relative_to(REPO_ROOT)}:{lineno} {source}")
            if source == "storage.chroma_store.*":
                failures.append(f"{path.relative_to(REPO_ROOT)}:{lineno} {source}")
            if source == "storage.chroma_store.chroma_store":
                failures.append(f"{path.relative_to(REPO_ROOT)}:{lineno} {source}")

    assert failures == []


def test_backend_requirements_do_not_reintroduce_chromadb():
    failures = []
    for path in REQUIREMENTS_FILES:
        for lineno, line in enumerate(path.read_text(encoding="utf-8").splitlines(), start=1):
            package = line.strip().split("#", 1)[0].strip().lower()
            if package.startswith("chromadb"):
                failures.append(f"{path.relative_to(REPO_ROOT)}:{lineno} {line.strip()}")

    assert failures == []


def test_active_docs_do_not_present_legacy_vector_or_llm_guidance_as_current():
    failures = []
    for path in ACTIVE_DOCS:
        text = path.read_text(encoding="utf-8")
        for pattern in LEGACY_ACTIVE_GUIDANCE_PATTERNS:
            if pattern in text:
                failures.append(f"{path.relative_to(REPO_ROOT)} contains {pattern!r}")

    assert failures == []


def test_public_guides_link_to_packaged_files():
    for guide in PUBLIC_GUIDES:
        for link in re.findall(r"\]\(([^ )]+)\)", guide.read_text(encoding="utf-8")):
            url = urlsplit(link)
            if url.scheme or url.netloc or not url.path:
                continue
            target = (guide.parent / unquote(url.path)).resolve()
            assert target.is_relative_to(REPO_ROOT) and target.is_file(), f"{guide.name}: {link}"
