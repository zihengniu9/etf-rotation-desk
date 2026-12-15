"""Check what Pages actually serves. Uses only public, non-authenticated requests."""
from __future__ import annotations

import argparse
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from pathlib import Path
import os
import sys
import time
from urllib.request import Request, urlopen

if __package__:
    from . import build_dashboard_status as status
else:
    import build_dashboard_status as status


DATA = (
    "market_watch.json", "news_signal.json", "shortterm_signal.json",
    "etf_update_status.csv", "etf_rotation_rank.csv", "etf_hot_rank.csv",
    "industry_flow_latest.json", "industry_update_status.json", "industry_stock_roles.json",
    "industry_stock_roles_status.json", "leader_dip.json", "shortterm_factor_preview.json",
    "latest_market_review.json",
)


def different_files(root: Path, url: str, names: list[str], attempts: int) -> list[str]:
    def check(name: str) -> bool:
        expected = (root / name).read_bytes()
        req = Request(url.rstrip("/") + "/" + name + "?check=" + str(time.time_ns()),
                      headers={"Cache-Control": "no-cache", "User-Agent": "dashboard-publication-check"})
        try:
            with urlopen(req, timeout=20) as response:
                received = response.read(len(expected) + 1024)
        except (OSError, TimeoutError) as exc:
            print(f"{name}: {type(exc).__name__}", flush=True)
            return False
        return bool(expected) and received.replace(b"\r\n", b"\n") == expected.replace(b"\r\n", b"\n")

    pending = names
    for attempt in range(attempts):
        if attempt:
            time.sleep(15)
        with ThreadPoolExecutor(max_workers=5) as pool:
            pending = [name for name, ok in zip(pending, pool.map(check, pending)) if not ok]
        if not pending:
            break
        print("Not in sync:", ", ".join(pending), flush=True)
    return pending


def audit(now: datetime, directory: Path) -> list[str]:
    health = status.build_health(now, status.load_json("industry_flow_latest.json", directory), directory)
    if health["calendar_notice"]:
        print("::warning::" + health["calendar_notice"])
    failures = []
    for item in health["modules"]:
        print(item["key"], item["data_as_of"], item["updated_at"], item["state"], item["note"])
        if item["state"] != "current":
            failures.append(item["key"])
    return failures


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--url", default="https://zihengniu9.github.io/etf-rotation-desk/")
    parser.add_argument("--dist", type=Path)
    parser.add_argument("--attempts", type=int, default=5)
    args = parser.parse_args()
    if args.attempts < 1:
        parser.error("at least one attempt is required")
    now = datetime.now(status.RUN_TZ)
    root = args.dist or Path(__file__).resolve().parents[1]
    names = ["outputs/" + name for name in DATA]
    issues = []
    if args.dist:
        names += ["outputs/dashboard_status.json", "web/dashboard_live.js", "web/market_mode.html"]
    else:
        status.collection_day_status(now.date())
        issues = audit(now, root / "outputs")
    pending = different_files(root, args.url, names, args.attempts)
    if os.environ.get("GITHUB_OUTPUT"):
        with open(os.environ["GITHUB_OUTPUT"], "a", encoding="utf-8") as handle:
            print("redeploy=" + str(bool(pending)).lower(), file=handle)
            print("leader=" + str("leader" in issues).lower(), file=handle)
    if issues or pending:
        print(f"::error::Unresolved dashboard issues: {issues}; publication mismatches: {pending}", file=sys.stderr)
        return 1
    print(f"Verified {len(names)} public files.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
