import sys
import unittest
from datetime import date, datetime, timedelta
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import update_market_watch as watch
from low_buy_selector.market_watch import buybacks, etf_flows, holdings, industry_valuations, report_periods
from low_buy_selector.news_signal import NewsItem, macro_alerts

DAY = date(2026, 12, 14)


class MarketWatchTests(unittest.TestCase):
    def test_vix_rechecks_after_morning_collection_without_redating_other_data(self):
        previous = {"generated_at": "2026-12-15T09:30:55+08:00", "flows": {"date": "2026-12-14"},
                    "vix": {"date": "2026-12-11", "value": 23.25, "change": -2.98}}
        latest = {"date": "2026-12-14", "value": 24.61, "change": 1.36}
        with patch.object(watch, "write_snapshot") as save, patch.object(watch, "vix", return_value=latest):
            self.assertTrue(watch.refresh_vix(previous, DAY))
            save.assert_called_once_with({**previous, "vix": latest})
            self.assertFalse(watch.refresh_vix({**previous, "vix": latest}, DAY))
            self.assertEqual(save.call_count, 1)

    def test_vix_regression_preserves_newer_close(self):
        previous = {"generated_at": "2026-12-15T09:30:55+08:00", "vix": {"date": "2026-12-14"}}
        with patch.object(watch, "write_snapshot") as save, patch.object(watch, "vix", return_value={"date": "2026-12-11"}):
            with self.assertRaisesRegex(ValueError, "older close"):
                watch.refresh_vix(previous, DAY)
            save.assert_not_called()

    def test_value_payload_never_exposes_amounts_to_cached_quantity_pages(self):
        values = {"social": {"currency": "CNY"}, "huijin": {"currency": "CNY"},
                  "gold": {"currency": "USD"}}
        payload = watch.web_snapshot({**values, "vix": {"value": 20}})
        self.assertEqual(payload, {"holding_values": values, "vix": {"value": 20}})
        self.assertEqual(watch.web_snapshot({"gold": {"currency": "CNY"}, "social": {"shares": 5}}),
                         {"holding_values": {}})

    def test_etfs_sum_negative_flows_before_selecting_and_never_double_count(self):
        def fund(code, net, tag):
            return {"基金代码": code, "基金简称": code, "基金类型": ["主题ETF-" + tag, "行业ETF-其他"],
                    "主力资金流向[20261214]": net}
        data = etf_flows([fund("1", 45, "甲"), fund("2", -30, "甲"), fund("3", 0, "乙"),
                          fund("4", -5, "丙"), fund("5", 23, "丁")], DAY)
        self.assertEqual([(r["theme"], r["net"]) for r in data["rows"]], [("丁", 23), ("甲", 15)])
        self.assertEqual(data["valid"], 5)
        with self.assertRaises(ValueError):
            etf_flows([fund("1", 100, "甲")], DAY - timedelta(days=1))

    def test_pe_pb_have_separate_positive_denominators_and_exact_dates(self):
        values = [("10", -1), (-3, 2), ("20", 3), (None, 4)]
        rows = [{"所属同花顺行业": ["一级", "银行"], "市盈率(pe,ttm)[20261214]": pe,
                 "市净率[20261214]": pb, "市净率[20261211]": 999} for pe, pb in values]
        result = industry_valuations(rows, DAY)["rows"][0]
        self.assertEqual((result["pe"], result["pe_n"], result["pb"], result["pb_n"]), (15, 2, 3, 3))
        with self.assertRaises(ValueError):
            industry_valuations(rows, DAY - timedelta(days=1))

    def test_only_comparable_disclosures_get_changes(self):
        periods = report_periods(DAY)[-2:]
        self.assertEqual(periods[1][0], date(2026, 9, 30))
        self.assertEqual(report_periods(date(2026, 10, 30))[-1][0], date(2026, 6, 30))
        self.assertEqual(report_periods(date(2026, 5, 1))[-2][0], date(2025, 12, 31))
        old = {("1", "A"): ("甲", 100), ("2", "A"): ("乙", 80)}
        new = {("1", "A"): ("甲", 50), ("2", "B"): ("乙", 100)}
        result = holdings(old, new, periods)
        self.assertEqual([r["change"] for r in result["rows"]], [-50, None])
        self.assertEqual(result["currency"], "CNY")
        self.assertEqual(result["rows"][0]["amount"], 50)
        self.assertNotIn("shares", result["rows"][0])
        self.assertEqual(result["missing"], 1)

    def test_buybacks_exclude_unpaid_and_future_and_deduplicate_plan(self):
        row = {"UPDATEDATE": "2026-12-11", "REPURAMOUNT": 50, "REPURCODE": "a",
               "DIM_SCODE": "000001", "SECURITYSHORTNAME": "甲", "REPURPROGRESS": "004"}
        result = buybacks([row, dict(row, REPURAMOUNT=60, UPDATEDATE="2026-12-14"),
                           dict(row, REPURCODE="b", UPDATEDATE="2026-12-15"),
                           dict(row, REPURCODE="c", REPURAMOUNT=None),
                           dict(row, REPURCODE="d", UPDATEDATE="2026-11-14")], DAY)
        self.assertEqual([r["amount"] for r in result["rows"]], [60])

    def test_curves_use_twenty_reports_and_repair_gaps_without_mixing_shares(self):
        periods = report_periods(DAY)
        self.assertEqual(len(periods), 20)
        self.assertEqual(periods[0][0], date(2021, 12, 31))
        self.assertEqual(len(report_periods(date(2026, 1, 1))), 20)
        last = periods[-1][0].isoformat()
        old = {"date": last, "rows": [{"code": "1","shares": 999}], "history_source": "东方财富",
               "history": [[last, 999, 1]]}
        records = {("1", "A"): ("甲", 100), ("1", "B"): ("甲", 50)}
        with patch.object(watch, "disclosures", side_effect=[records, records, TimeoutError()] + [records]*17):
            partial = watch.institution(periods, False, old)
        self.assertEqual(partial["currency"], "CNY")
        self.assertEqual(partial["rows"][0]["amount"], 100)
        self.assertEqual(partial["history"][0][1:], [None, None])
        self.assertEqual(partial["history"][-1], [last, 150, 1])
        with patch.object(watch, "disclosures", return_value=records) as fetch:
            complete = watch.institution(periods, False, partial)
        fetch.assert_called_once_with(periods[0][0].isoformat(), False)
        self.assertEqual(complete["history_source"], "东方财富")
        self.assertEqual(complete["history"][0][1:], [150, 1])

    def test_huijin_requires_both_entities_and_complete_disclosures(self):
        records = [{"SECUCODE": "601988.SH", "SECURITY_CODE": "601988", "END_DATE": "2025-03-31",
                    "HOLDER_NAME": name, "HOLD_NUM": 50, "HOLDER_MARKET_CAP": 310.10,
                    "HOLDER_RANK": 1, "SECURITY_NAME_ABBR": "甲"}
                   for name in watch.HOLDERS.values()]
        with patch.object(watch, "get") as get:
            result = {"count": 2, "pages": 1, "data": records}
            get.return_value.json.return_value = {"result": result}
            result_rows = watch.disclosures("2025-03-31", False)
            self.assertEqual(len(result_rows), 2)
            self.assertEqual(result_rows[("601988", "汇金投资")][1], 310.10)
            self.assertIn("(HOLDER_RANK<=10)", get.call_args.kwargs["params"]["filter"])
            records.pop()
            with self.assertRaises(ValueError):
                watch.disclosures("2025-03-31", False)
            result["count"] = 1
            with self.assertRaises(ValueError):
                watch.disclosures("2025-03-31", False)

    def test_social_combines_council_and_portfolios_across_pages(self):
        row = {"SECUCODE": "601988.SH", "SECURITY_CODE": "601988", "END_DATE": "2025-03-31",
               "HOLDER_NAME": watch.COUNCIL, "HOLDER_MARKET_CAP": 123.45, "HOLDER_RANK": 1,
               "SECURITY_NAME_ABBR": "甲", "HOLDER_NEWTYPE": "其他"}
        def page(record, n):
            return {"result": {"count": n, "pages": n, "data": [record]}}
        a = dict(row, HOLDER_NEWTYPE="社保", HOLDER_NAME="甲组合", HOLDER_RANK=3)
        b = dict(a, HOLDER_NAME="乙组合", HOLDER_RANK=4)
        with patch.object(watch, "get") as get:
            get.return_value.json.side_effect = [page(row, 1), page(a, 2), page(b, 2)]
            self.assertEqual(watch.disclosures("2025-03-31", True), {("601988", "社保"): ("甲", 370.35)})
            for invalid in [dict(b, HOLDER_MARKET_CAP=None), dict(b, HOLDER_RANK=13), a]:
                get.return_value.json.side_effect = [page(row, 1), page(a, 2), page(invalid, 2)]
                with self.assertRaises(ValueError):
                    watch.disclosures("2025-03-31", True)

    def test_alerts_do_not_include_future_or_old_headlines(self):
        now = datetime(2026, 12, 14, 18, tzinfo=watch.RUN_TZ)
        items = [NewsItem("媒体", now - timedelta(hours=h), "美联储议息") for h in (25, 3, -1)]
        self.assertEqual([r["topic"] for r in macro_alerts(items, now)], ["货币政策"])

    def test_overseas_ministries_are_not_domestic_policy(self):
        now = datetime(2026, 12, 14, 18, tzinfo=watch.RUN_TZ)
        items = [NewsItem("媒体", now, name) for name in ("美国财政部", "美国国务院", "财政部", "国务院")]
        self.assertEqual([r["topic"] for r in macro_alerts(items, now)],
                         ["外围形势", "外围形势", "国内政策", "国内政策"])

    def test_lpr_weekend_and_series_cutoff(self):
        self.assertEqual(watch.lpr_calendar(date(2026, 12, 21))["scheduled"], "2026-12-21")
        self.assertEqual(watch.lpr_calendar(date(2026, 11, 25))["scheduled"], "2026-12-21")
        snap = watch.series([(DAY + timedelta(days=d), v) for d, v in ((1, 50), (-1, 10), (0, 9.5))], DAY)
        self.assertEqual((snap["value"], snap["change"]), (9.5, -0.5))

    def test_history_is_not_truncated_to_twenty_points(self):
        history = [(DAY - timedelta(days=i), 20 + i) for i in range(800)]
        snap = watch.series(history, DAY)
        self.assertGreater(len(snap["history"]), 730)
        self.assertEqual(snap["history"][-1], [DAY.isoformat(), 20])
        self.assertEqual(snap["change"], -1)

    def test_gold_backfill_stops_at_cached_overlap(self):
        def page(*days):
            response = unittest.mock.Mock()
            rows = [[(DAY - timedelta(days=i)).isoformat(), 1000 + i, 0, 1e11 + i] for i in days]
            response.json.return_value = {"data":{"keys":[{}, {"unit":"吨"}, {}, {"name":"总价值","unit":"美元"}], "values":rows}}
            return response
        legacy = {"history":[[DAY.isoformat(), 990], ["2021-11-01", 980]]}
        with patch.object(watch, "get", side_effect=[page(0, 1), page(2, 1840)]) as fetch:
            result = watch.gold(DAY, legacy)
            self.assertEqual(result["currency"], "USD")
            self.assertEqual(result["value"], 1e11)
            self.assertEqual(fetch.call_args.kwargs["params"]["max_date"], "2026-12-12")
            self.assertEqual(len(result["history"]), 4)
        with patch.object(watch, "get", return_value=page(0, 1)) as fetch:
            self.assertEqual(watch.gold(DAY, result), result)
            fetch.assert_called_once()

    def test_partial_failure_keeps_real_dates_and_does_not_refresh_domestic_data(self):
        old = {"vix": {"date": "2026-12-11", "value": 22}, "flows": {"date": "2026-12-11"}}
        with patch.object(watch, "vix", side_effect=TimeoutError("private")), \
             patch.object(watch, "fed_calendar", return_value={"date": DAY.isoformat()}), \
             patch.object(watch, "gold", return_value={"date": DAY.isoformat(), "value": 10}):
            result = watch.update(datetime(2026, 12, 14, 9, tzinfo=watch.RUN_TZ), old, True)
        self.assertEqual(result["vix"], {**old["vix"], "error": "TimeoutError"})
        self.assertEqual(result["flows"], old["flows"])
        self.assertEqual(result["gold"]["value"], 10)
