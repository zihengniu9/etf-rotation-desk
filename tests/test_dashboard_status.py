import json
import io
import re
import tempfile
import unittest
from datetime import datetime
from pathlib import Path
from unittest import mock

import scripts.build_dashboard_status as status_builder
from scripts.build_dashboard_status import (
    MARKET_HOLIDAYS,
    RUN_TZ,
    build_latest_industry_snapshot,
    collection_day_status,
    file_state,
    latest_completed_trading_day,
    review_is_complete,
    news_file_state,
)

ROOT = Path(__file__).resolve().parents[1]


def at(text: str) -> datetime:
    return datetime.fromisoformat(text).replace(tzinfo=RUN_TZ)


class TradingCalendarTests(unittest.TestCase):
    def test_collection_skips_exchange_holidays_and_weekends(self):
        from datetime import date

        for day in ("2026-10-01", "2026-10-02", "2026-10-03", "2026-10-07"):
            self.assertEqual(collection_day_status(date.fromisoformat(day)), "closed")
        self.assertEqual(collection_day_status(date.fromisoformat("2026-10-08")), "trading")
        self.assertEqual(collection_day_status(date.fromisoformat("2027-01-04")), "trading")
        self.assertEqual(collection_day_status(date.fromisoformat("2027-02-12")), "closed")
        self.assertEqual(collection_day_status(date.fromisoformat("2027-02-14")), "closed")
        self.assertIn("待交易所", status_builder.calendar_notice(date(2026, 12, 15)))
        self.assertIn("补齐次年", status_builder.calendar_notice(date(2027, 12, 15)))
        with self.assertRaises(ValueError):
            collection_day_status(date.fromisoformat("2028-01-04"))

    def test_calendar_cli_does_not_write_snapshots(self):
        with mock.patch.object(status_builder, "main") as build, mock.patch("sys.stdout", new_callable=io.StringIO) as out:
            self.assertEqual(status_builder.cli(["--check-trading-day", "2026-10-01"]), 0)
            self.assertEqual(out.getvalue().strip(), "closed")
            build.assert_not_called()

    def test_close_data_counts_only_after_close(self):
        self.assertEqual(latest_completed_trading_day(at("2026-09-30T16:20")).isoformat(), "2026-09-30")
        self.assertEqual(latest_completed_trading_day(at("2026-09-30T10:00")).isoformat(), "2026-09-29")

    def test_cutoff_uses_exchange_timezone(self):
        self.assertEqual(latest_completed_trading_day(datetime.fromisoformat("2026-09-30T08:00:00+00:00")).isoformat(), "2026-09-30")
        self.assertEqual(latest_completed_trading_day(datetime.fromisoformat("2026-09-30T07:29:00+00:00")).isoformat(), "2026-09-29")

    def test_holidays_and_weekends_roll_back_to_last_session(self):
        # 国庆休市 10/1-10/7：节中任何时刻的最新完成交易日都是 9/30。
        self.assertEqual(latest_completed_trading_day(at("2026-10-01T12:00")).isoformat(), "2026-09-30")
        self.assertEqual(latest_completed_trading_day(at("2026-10-08T09:00")).isoformat(), "2026-09-30")
        self.assertEqual(latest_completed_trading_day(at("2026-10-08T16:00")).isoformat(), "2026-10-08")
        self.assertEqual(latest_completed_trading_day(at("2026-09-27T12:00")).isoformat(), "2026-09-24")

    def test_frontend_calendar_matches_backend(self):
        script = (ROOT / "web" / "trading_calendar.js").read_text(encoding="utf-8")
        frontend = set(re.findall(r'"(\d{4}-\d{2}-\d{2})"', script))
        self.assertEqual(frontend, set(MARKET_HOLIDAYS))


class DashboardStatusTests(unittest.TestCase):
    def test_local_industry_preserves_history_and_last_good_snapshot(self):
        with tempfile.TemporaryDirectory() as tmp, mock.patch.object(status_builder, "OUTPUTS", Path(tmp)):
            flow = {"data_as_of": "2026-10-09", "rows": [{"date": "2026-10-08"}, {"date": "2026-10-09"}]}
            roles = {"data_as_of": "2026-10-09", "industries": {"医药": {}}}
            status = {"status": "success"}
            (Path(tmp) / "industry_stock_roles.json").write_text(json.dumps(roles), encoding="utf-8")
            target = Path(tmp) / "industry_local_data.js"
            status_builder.write_local_industry(flow, status)
            original = target.read_text(encoding="utf-8")
            self.assertTrue(original.startswith("window.INDUSTRY_LOCAL = "))
            snapshot = json.loads(original.split(" = ", 1)[1].rstrip(";\n"))
            self.assertEqual(snapshot, {"flow": flow, "status": status, "roles": roles})
            status_builder.write_local_industry({}, {})
            with mock.patch.object(Path, "write_text", side_effect=OSError("disk full")):
                with self.assertRaises(OSError):
                    status_builder.write_local_industry(flow, {})
            self.assertEqual(target.read_text(encoding="utf-8"), original)
            self.assertFalse(target.with_suffix(".tmp").exists())

    def test_news_freshness_uses_elapsed_hours_not_calendar_dates(self):
        now = at("2026-10-19T09:00")
        self.assertEqual(news_file_state({"status": "ok", "generated_at": "2026-10-18T16:00:00+08:00"}, now), "current")
        self.assertEqual(news_file_state({"status": "ok", "generated_at": "2026-10-18T08:59:00+08:00"}, now), "stale")
        self.assertEqual(news_file_state({"status": "ok", "generated_at": "2026-10-20T09:00:00+08:00"}, now), "error")
        self.assertEqual(news_file_state({"status": "ok", "generated_at": "invalid"}, now), "error")

    def test_incomplete_review_is_not_complete(self):
        self.assertFalse(review_is_complete({"market_evidence": {"complete": False}}))
        self.assertTrue(review_is_complete({"market_evidence": {"complete": True}}))
        self.assertTrue(review_is_complete({"data_as_of": "2026-09-30"}), "Older reviews without the flag stay valid")

    def test_newer_data_is_never_stale(self):
        self.assertEqual(file_state("2026-09-30", "2026-09-29", exists=True), "current")
        self.assertEqual(file_state("2026-09-29", "2026-09-30", exists=True), "stale")
        self.assertEqual(file_state("2026-09-30", "2026-09-30", exists=True, source_status="incomplete"), "error")

    def test_failed_review_does_not_anchor_or_pass_as_current(self):
        with tempfile.TemporaryDirectory() as tmp:
            outputs = Path(tmp)
            day = "2026-09-30"
            files = {
                "latest_market_review.json": {"data_as_of": "2026-09-29", "market_evidence": {"complete": False}},
                "shortterm_signal.json": {"date": day, "status": "ok"},
                "shortterm_factor_preview.json": {"data_as_of": day, "status": "ok", "phase": "close"},
                "industry_update_status.json": {"data_as_of": day, "status": "success"},
                "trend_engine.json": {"data_as_of": day},
                "growth_factor_snapshot.json": {"data_as_of": day},
                "dividend_factor_snapshot.json": {"data_as_of": day},
                "news_signal.json": {"generated_at": day + "T16:00:00+08:00", "status": "ok", "gate": {"state": "clear", "reasons": []}},
            }
            for name, payload in files.items():
                (outputs / name).write_text(json.dumps(payload), encoding="utf-8")
            (outputs / "etf_update_status.csv").write_text(f"data_date\n{day}\n", encoding="utf-8")
            with mock.patch.object(status_builder, "OUTPUTS", outputs):
                status_builder.main(now=at("2026-09-30T16:32"))
            payload = json.loads((outputs / "dashboard_status.json").read_text(encoding="utf-8"))
        states = {item["key"]: item["state"] for item in payload["modules"]}
        self.assertEqual(payload["reference_date"], day)
        self.assertEqual(states.pop("review"), "error")
        self.assertEqual(set(states), {"home", "etf", "industry", "leader", "short"})
        self.assertEqual(states["leader"], "missing", "Auction signals cannot replace the independent leader feed")
        self.assertNotEqual(states["short"], "current", "A date alone is not evidence of a valid closing factor")

    def test_news_module_reports_failed_collection(self):
        with tempfile.TemporaryDirectory() as tmp:
            outputs = Path(tmp)
            (outputs / "news_signal.json").write_text(json.dumps({"generated_at": "2026-09-30T16:00:00+08:00", "status": "error", "gate": {"reasons": ["所有消息源采集失败"]}}), encoding="utf-8")
            with mock.patch.object(status_builder, "OUTPUTS", outputs):
                status_builder.main(now=at("2026-09-30T16:32"))
            payload = json.loads((outputs / "dashboard_status.json").read_text(encoding="utf-8"))
        news = next(item for item in payload["modules"] if item["key"] == "home")
        self.assertEqual(news["state"], "error")
        self.assertIn("采集失败", news["note"])

    def test_latest_industry_snapshot_drops_historical_rows(self):
        payload = {
            "updated_at": "2026-08-28T16:20:00+08:00",
            "data_as_of": "2026-08-28",
            "history_days": 2,
            "rows": [
                {"date": "2026-08-27", "industry": "医药"},
                {"date": "2026-08-28", "industry": "半导体"},
                {"date": "2026-08-28", "industry": "汽车"},
            ],
        }
        result = build_latest_industry_snapshot(payload)
        self.assertEqual(result["data_as_of"], "2026-08-28")
        self.assertEqual([row["industry"] for row in result["rows"]], ["半导体", "汽车"])

    def test_weekly_factor_can_have_bounded_lag(self):
        self.assertEqual(file_state("2026-08-27", "2026-08-28", exists=True, max_lag_days=5), "current")
        self.assertEqual(file_state("2026-08-20", "2026-08-28", exists=True, max_lag_days=5), "stale")


if __name__ == "__main__":
    unittest.main()
