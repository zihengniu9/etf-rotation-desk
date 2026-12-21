from datetime import date, datetime
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from scripts import build_dashboard_status as health
from scripts import verify_dashboard_pages as verify


DAY = "2026-12-14"
CLOSE = "2026-12-14T16:40:00+08:00"


class RecoveryTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.directory = Path(temp.name)
        output = patch.object(health, "OUTPUTS", self.directory)
        output.start()
        self.addCleanup(output.stop)
        watch = {k: {"date": DAY, "rows": []} for k in ("flows", "valuation", "buybacks", "fed", "lpr", "vix")}
        watch["holding_values"] = {k: {"date": "2026-09-30"} for k in ("social", "huijin", "gold")}
        watch["holding_values"]["gold"]["date"] = "2026-12-11"
        watch["valuation"]["rows"] = [{"industry": "sector"}]
        self.save("market_watch", dict(watch, generated_at=CLOSE))
        self.save("news_signal", dict(status="ok", generated_at=CLOSE))
        self.save("industry_flow", dict(data_as_of=DAY, updated_at=CLOSE, rows=[{"date": DAY}]))
        self.save("industry_flow_latest", health.load_json("industry_flow.json"))
        self.save("industry_update_status", dict(data_as_of=DAY, status="success"))
        self.save("industry_stock_roles_status", dict(data_as_of=DAY, status="success", hot_rows=100))
        self.save("industry_stock_roles", dict(data_as_of=DAY, updated_at=CLOSE, industries={"sector": {}},
                  hot_industries=["sector"]))
        self.save("shortterm_factor_preview", dict(data_as_of=DAY, factor_as_of=DAY, phase="close", status="ok",
                  pool={"trend_scanned": 2200}, market={"score": 56}, generated_at=CLOSE))
        self.save("latest_market_review", dict(data_as_of=DAY, updated_at=CLOSE, review={"label": "review"},
                  market_evidence={"complete": True}, market={"limit_up": 20}))
        self.save("leader_dip", dict(data_as_of=DAY, generated_at=CLOSE, status="ok",
                  coverage=dict(data_as_of=DAY, valid_history=3000, updated_today=2900, hot_ranked_on_last_day=100),
                  strategies={"main": {"signal": {"data_as_of": DAY}}}))
        self.etf(CLOSE)

    def etf(self, stamp):
        (self.directory / "etf_update_status.csv").write_text(
            f"data_date,updated_at,ranked_count\n{DAY},{stamp},65\n", encoding="utf-8")

    def save(self, key, data):
        (self.directory / (key + ".json")).write_text(json.dumps(data), encoding="utf-8")

    def due(self):
        return set(health.close_plan(date.fromisoformat(DAY)))

    def test_healthy_close_does_not_repeat_collection(self):
        self.assertEqual(self.due(), set())
        self.assertEqual(verify.audit(datetime.fromisoformat(CLOSE), self.directory), [])

    def test_weekend_refresh_keeps_friday_quotes_and_actual_collection_times(self):
        friday = "2026-12-18"
        saturday = "2026-12-19T09:10:00+08:00"
        now = datetime.fromisoformat(saturday)
        watch = health.load_json("market_watch.json")
        for key in ("flows", "valuation", "buybacks", "fed", "lpr", "vix"):
            watch[key]["date"] = friday
        watch["holding_values"]["gold"]["date"] = friday
        self.save("market_watch", dict(watch, generated_at=saturday))
        self.save("news_signal", dict(status="ok", generated_at=saturday))
        for key in ("industry_update_status", "industry_stock_roles_status", "industry_stock_roles"):
            self.save(key, dict(health.load_json(key + ".json"), data_as_of=friday, updated_at=saturday))
        flow = dict(data_as_of=friday, rows=[{"date": friday}], updated_at=saturday)
        (self.directory / "etf_update_status.csv").write_text(
            f"data_date,updated_at,ranked_count\n{friday},{saturday},65\n", encoding="utf-8")
        views = {m["key"]: m for m in health.build_health(now, flow)["modules"]}
        for key in ("home", "etf", "industry"):
            self.assertEqual(views[key]["state"], "current")
            self.assertEqual(views[key]["data_as_of"], friday)
            self.assertEqual(views[key]["updated_at"], "2026-12-19 09:10:00")

        self.save("news_signal", dict(status="ok", generated_at=friday + "T08:00:00+08:00"))
        flow["updated_at"] = "2026-12-20T12:00:00+08:00"
        views = {m["key"]: m for m in health.build_health(now, flow)["modules"]}
        self.assertEqual(views["home"]["state"], "error")
        self.assertEqual(views["industry"]["state"], "error")

    def test_repair_only_missing_sources_and_their_dependents(self):
        self.etf(DAY + " 14:36:00")
        self.assertEqual(self.due(), {"etf"})
        self.etf(CLOSE)
        self.save("latest_market_review", dict(data_as_of=DAY, market_evidence={"complete": False}))
        self.assertEqual(self.due(), {"review", "short"})
        self.save("industry_stock_roles", {})
        self.assertEqual(self.due(), {"review", "short", "industry"})

    def test_auction_cannot_stand_in_for_close(self):
        factor = health.load_json("shortterm_factor_preview.json")
        self.save("shortterm_factor_preview", dict(factor, phase="open"))
        self.assertEqual(self.due(), {"short"})

    def test_incomplete_cloud_feed_is_reported_separately(self):
        leader = health.load_json("leader_dip.json")
        leader["coverage"]["updated_today"] = 12
        self.save("leader_dip", leader)
        self.assertEqual(verify.audit(datetime.fromisoformat(CLOSE), self.directory), ["leader"])
        self.assertEqual(self.due(), set())

    def test_market_error_does_not_recollect_every_view(self):
        watch = health.load_json("market_watch.json")
        watch["buybacks"]["error"] = "Timeout"
        self.save("market_watch", watch)
        self.assertEqual(self.due(), {"watch"})

    def test_watch_retries_missing_quotes_but_not_confirmed_halts(self):
        watch = health.load_json("market_watch.json")
        missing = {"halted": True, "code": "600001"}
        watch["holding_values"]["social"]["daily"] = {"date": DAY, "unpriced": [missing]}
        self.assertEqual(health.watch_gaps(watch, DAY), [])
        missing["halted"] = False
        self.assertEqual(health.watch_gaps(watch, DAY), ["社保日估值"])
        self.save("market_watch", watch)
        self.assertEqual(self.due(), {"watch"})

    def test_disclosure_windows_do_not_require_daily_quarterly_data(self):
        watch = health.load_json("market_watch.json")
        watch["vix"]["date"] = "2026-12-09"
        watch["holding_values"]["gold"]["date"] = "2026-12-06"
        self.assertEqual(health.watch_gaps(watch, DAY), ["黄金", "VIX"])
        self.save("market_watch", watch)
        self.assertEqual(self.due(), {"watch"})

    def test_late_repair_does_not_reject_its_own_news_snapshot(self):
        self.save("news_signal", dict(status="ok", generated_at=DAY + "T22:15:00+08:00"))
        self.assertEqual(self.due(), set())

    def test_announcements_can_arrive_before_the_close_but_quotes_cannot(self):
        watch = health.load_json("market_watch.json")
        trade_date = date(2026, 12, 15)
        watch["buybacks"]["date"] = trade_date.isoformat()
        self.assertEqual(health.watch_gaps(watch, DAY, as_of=trade_date), [])
        watch["valuation"]["date"] = trade_date.isoformat()
        self.assertEqual(health.watch_gaps(watch, DAY, as_of=trade_date), ["行业估值"])
        watch["buybacks"]["date"] = "2026-12-16"
        self.assertIn("公司回购", health.watch_gaps(watch, DAY, as_of=trade_date))

    def test_release_detects_stale_content_even_if_http_succeeds(self):
        filename = "news_signal.json"
        with patch.object(verify, "urlopen") as fetch:
            received = fetch.return_value.__enter__.return_value.read
            received.return_value = b"{}"
            self.assertEqual(verify.different_files(self.directory, "https://example.org", [filename], 1), [filename])
            received.return_value = (self.directory / filename).read_bytes()
            self.assertEqual(verify.different_files(self.directory, "https://example.org", [filename], 1), [])
