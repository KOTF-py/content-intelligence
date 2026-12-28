"""Read a bounded Search Console query/page export for the Content Intelligence review screen."""
import argparse
import os
import sys
from datetime import date
from pathlib import Path

import httpx

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "backend"))
from services.marketing_data import fetch_csv


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--site", required=True, help="Exact URL-prefix or sc-domain property")
    parser.add_argument("--start", type=date.fromisoformat, required=True)
    parser.add_argument("--end", type=date.fromisoformat, required=True)
    parser.add_argument("--limit", type=int, default=1000)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    token = os.environ.get("CSIP_GSC_ACCESS_TOKEN", "").strip()
    if not token:
        parser.error("Provide a short-lived read-only CSIP_GSC_ACCESS_TOKEN in the environment.")
    if args.output.suffix.lower() != ".csv" or args.output.exists():
        parser.error("Choose a new private .csv path.")
    try:
        with httpx.Client(headers={"Authorization": "Bearer " + token}, timeout=30,
                          follow_redirects=False, trust_env=False) as client:
            data = fetch_csv(client, args.site, args.start, args.end, args.limit)
        fd = os.open(args.output, os.O_CREAT | os.O_EXCL | os.O_WRONLY | getattr(os, "O_BINARY", 0), 0o600)
        with os.fdopen(fd, "wb") as file:
            file.write(data)
    except httpx.HTTPStatusError as exc:
        parser.exit(1, f"Google returned HTTP {exc.response.status_code}. Check access and quota.\n")
    except (httpx.HTTPError, OSError, ValueError, OverflowError):
        parser.exit(1, "Could not read or save the report. Check dates, permissions and row limit.\n")
    print("Saved a private query/page export. Google returns top rows. Coverage can be partial.")


if __name__ == "__main__":
    main()
