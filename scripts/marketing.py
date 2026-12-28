"""Read GA4 organic landing pages and public WordPress metadata for Search review."""
import argparse
import json
import os
import sys
from datetime import date
from pathlib import Path

import httpx

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "backend"))
from services.marketing_data import MAX_BYTES, analytics, origin, wordpress


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--site", required=True)
    parser.add_argument("--ga4-property")
    parser.add_argument("--start", type=date.fromisoformat)
    parser.add_argument("--end", type=date.fromisoformat)
    parser.add_argument("--wordpress", action="store_true")
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    if not (args.ga4_property or args.wordpress) or args.output.suffix.lower() != ".json" or args.output.exists():
        parser.error("Choose --ga4-property and/or --wordpress and a new private .json path.")
    try:
        site = origin(args.site)
        export = {"format": "csip.pages.v1", "site": site}
        if args.ga4_property:
            with httpx.Client(timeout=30, trust_env=False) as client:
                export["ga4"] = analytics(client, site, args.ga4_property,
                                          os.getenv("CSIP_GA4_ACCESS_TOKEN", "").strip(), args.start, args.end)
        if args.wordpress:
            with httpx.Client(timeout=30, trust_env=False) as client:
                export["wordpress"] = wordpress(client, site)
        data = json.dumps(export, allow_nan=False, ensure_ascii=False).encode()
        if len(data) > MAX_BYTES:
            parser.error("Export exceeds 2 MB. Request a smaller period or one source.")
        fd = os.open(args.output, os.O_CREAT | os.O_EXCL | os.O_WRONLY | getattr(os, "O_BINARY", 0), 0o600)
        with os.fdopen(fd, "wb") as file:
            file.write(data)
    except httpx.HTTPStatusError as exc:
        parser.exit(1, f"Source returned HTTP {exc.response.status_code}. Check permissions and reporting inputs.\n")
    except (httpx.HTTPError, OSError, ValueError, TypeError, KeyError, AttributeError, OverflowError, RecursionError):
        parser.exit(1, "Could not export. Check HTTPS origin, dates, read access, source coverage and output path.\n")
    print("Private page context saved. Import the JSON alongside the Search Console CSV.")


if __name__ == "__main__":
    main()
