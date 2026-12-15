"""Refresh only the same-day main-board inputs used by the short-term leader pool."""
from __future__ import annotations

import argparse
from datetime import date
from pathlib import Path

from run_wencai_trend_analysis import fetch_mainboard_snapshot, load_query_function


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--as-of", required=True, type=date.fromisoformat)
    args = parser.parse_args()
    day = args.as_of.isoformat()
    raw = fetch_mainboard_snapshot(load_query_function(), day, 4000, 60)
    # Keep the existing leader universe; no trend scoring or backtests.
    required = ["close", "ma20", "ma60", "ma120", "r20", "r60", "r120", "volume_ratio"]
    valid = raw.dropna(subset=required)
    print(f"source=hithink-astock-selector pool=沪深主板非ST day={day} scanned={len(raw)} valid={len(valid)}")
    if len(valid) < max(1000, len(raw) / 2) or not valid["date"].eq(day).all():
        raise RuntimeError("Incomplete or mixed-date main-board data")
    target = Path("outputs/shortterm_market.csv.gz")
    temp = target.with_suffix(".tmp")
    cols = ["date", "code", "name", "theme", "r60", "amount", "turnover", "volume_ratio"]
    valid[cols].to_csv(temp, index=False, compression="gzip")
    temp.replace(target)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
