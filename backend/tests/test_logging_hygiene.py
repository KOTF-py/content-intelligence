import ast
from pathlib import Path

BACKEND_ROOT = Path(__file__).resolve().parent.parent
LOGGER_METHODS = {"debug", "info", "warning", "error", "exception", "critical"}
RAW_EXCEPTION_NAMES = {"e", "exc", "error", "exception"}


def _application_python_files():
    for path in BACKEND_ROOT.rglob("*.py"):
        relative = path.relative_to(BACKEND_ROOT)
        if relative.parts[0] in {"tests", "alembic"}:
            continue
        if "__pycache__" in relative.parts:
            continue
        yield path


def _logger_method_name(call: ast.Call) -> str | None:
    func = call.func
    if not isinstance(func, ast.Attribute):
        return None
    if func.attr not in LOGGER_METHODS:
        return None
    if isinstance(func.value, ast.Name) and func.value.id in {"logger", "logging"}:
        return func.attr
    return None


def test_backend_logger_calls_do_not_use_f_strings_or_raw_exceptions():
    violations = []
    for path in _application_python_files():
        tree = ast.parse(path.read_text(), filename=str(path))
        for node in ast.walk(tree):
            if not isinstance(node, ast.Call) or _logger_method_name(node) is None:
                continue
            if node.args and isinstance(node.args[0], ast.JoinedStr):
                violations.append(f"{path.relative_to(BACKEND_ROOT)}:{node.lineno}: f-string logger message")
            for arg in node.args[1:]:
                if isinstance(arg, ast.Name) and arg.id in RAW_EXCEPTION_NAMES:
                    violations.append(
                        f"{path.relative_to(BACKEND_ROOT)}:{node.lineno}: raw exception object logged"
                    )

    assert violations == []
