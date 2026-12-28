#!/usr/bin/env python3
"""Environment preflight checks for Content Intelligence deployment profiles."""

from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path


REPO_ROOT = Path(__file__).resolve().parents[1]
BACKEND_DIR = REPO_ROOT / "backend"
MIN_BACKEND_PYTHON = (3, 11)


def unsupported_python_runtime_message(version_info=None):
    """Return a preflight import-safe Python version error, if any."""
    version_info = version_info or sys.version_info
    current = tuple(version_info[:3])
    if current >= MIN_BACKEND_PYTHON:
        return None
    required = ".".join(str(part) for part in MIN_BACKEND_PYTHON)
    actual = ".".join(str(part) for part in current)
    return (
        f"Content Intelligence backend tooling requires Python {required}+; current interpreter is "
        f"Python {actual}. Use the Docker image or a Python {required}+ virtualenv."
    )


runtime_error = unsupported_python_runtime_message()
if runtime_error:
    print(f"preflight failed: {runtime_error}", file=sys.stderr)
    raise SystemExit(2)


sys.path.insert(0, str(BACKEND_DIR))

from services.deployment_preflight import PROFILES, run_deployment_preflight  # noqa: E402


def load_env_file(path: Path) -> dict[str, str]:
    values: dict[str, str] = {}
    if not path.exists():
        raise FileNotFoundError(f"env file not found: {path}")
    for raw_line in path.read_text().splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        key = key.strip()
        value = value.strip().strip('"').strip("'")
        if key:
            values[key] = value
    return values


def build_env(args: argparse.Namespace) -> dict[str, str]:
    env: dict[str, str] = {}
    for env_file in args.env_file or ():
        env.update(load_env_file(Path(env_file).expanduser()))
    env.update({key: value for key, value in os.environ.items() if value is not None})
    return env


def print_text_report(report: dict, *, strict_warnings: bool) -> None:
    summary = report["summary"]
    print(
        f"profile={report['profile']} ok={report['ok']} "
        f"fail={summary['fail']} warn={summary['warn']}"
    )
    if not report["findings"]:
        print("No findings.")
        return
    for finding in report["findings"]:
        detail = f" ({finding['detail']})" if finding.get("detail") else ""
        print(f"{finding['level'].upper()} {finding['code']}: {finding['message']}{detail}")
    if strict_warnings and summary["warn"] and not summary["fail"]:
        print("Warnings treated as failures because --strict-warnings is set.", file=sys.stderr)


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Preflight Content Intelligence deployment environment variables.")
    parser.add_argument(
        "--profile",
        required=True,
        choices=sorted(PROFILES),
        help="Deployment profile to validate.",
    )
    parser.add_argument(
        "--env-file",
        action="append",
        default=None,
        help="Repeatable .env file to read before process env overrides. Later files override earlier files.",
    )
    parser.add_argument("--json", action="store_true", help="Print machine-readable JSON.")
    parser.add_argument(
        "--allow-anthropic-only",
        action="store_true",
        help="Permit Anthropic-only LLM drills; production runtime should also set CSIP_ALLOW_ANTHROPIC_ONLY_LLM=true.",
    )
    parser.add_argument(
        "--require-gpt-first",
        action="store_true",
        help="Reject Anthropic-only LLM overrides; used by the default GPT-first production gate path.",
    )
    parser.add_argument("--strict-warnings", action="store_true", help="Exit nonzero when warnings are present.")
    return parser.parse_args()


def main() -> int:
    args = parse_args()
    try:
        report = run_deployment_preflight(
            build_env(args),
            profile=args.profile,
            allow_anthropic_only=args.allow_anthropic_only,
            require_gpt_first=args.require_gpt_first,
        )
    except Exception as exc:
        print(f"preflight failed: {exc}", file=sys.stderr)
        return 2

    if args.json:
        print(json.dumps(report, indent=2, sort_keys=True))
    else:
        print_text_report(report, strict_warnings=args.strict_warnings)

    if not report["ok"]:
        return 1
    if args.strict_warnings and report["summary"]["warn"]:
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
