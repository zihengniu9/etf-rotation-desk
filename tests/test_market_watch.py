import sys
import unittest
from datetime import date, datetime, timedelta
from pathlib import Path
from unittest.mock import Mock, patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import update_market_watch as watch
from low_buy_selector.market_watch import (buybacks, daily_basket, etf_flows, holder_observations, holdings, industry_valuations,
                                          price_basket, report_periods)
from low_buy_selector.news_signal import NewsItem, macro_alerts

DAY = date(2026, 12, 14)


class MarketWatchTests(unittest.TestCase):
    def test_stock_trails_do_not_change_deltas_or_use_later_notices(self):
        day = date(2026, 12, 19)
        anchor = date(2026, 9, 30)
        base = dict(SECURITY_CODE="600001", SECURITY_NAME_ABBR="甲", END_DATE=anchor.isoformat(),
                    NOTICE_DATE="2026-10-27", SHARES_TYPE="A股", HOLDER_NAME="组合一", HOLD_NUM=100)
        latest = dict(base, END_DATE="2026-12-08", NOTICE_DATE="2026-12-10", HOLD_NUM=130)
        report = holder_observations([base, latest], anchor, day)
        older = dict(base, END_DATE="2016-12-31", NOTICE_DATE="2017-04-19", HOLD_NUM=50)
        delayed = dict(base, END_DATE="2026-08-31", NOTICE_DATE="2026-12-17")
        with patch.object(watch, "shareholder_rows", return_value=[
                older, dict(older, SHARES_TYPE="H股"), dict(older, HOLDER_NAME="组合二"),
                delayed, base, latest]) as fetch:
            watch.register_trails(report, True, day)
        self.assertEqual(fetch.call_args.args[0], "2016-12-19")
        self.assertEqual(report["rows"][0]["trail"], [["2016-12-31", 50]])
        self.assertEqual(report["rows"][0]["change"], 30)

    def test_registers_compare_the_same_portfolio_and_use_notice_cutoff(self):
        anchor = date(2026, 9, 30)
        base = dict(SECURITY_CODE="600001", SECURITY_NAME_ABBR="甲", END_DATE=anchor.isoformat(),
                    NOTICE_DATE="2026-10-25", SHARES_TYPE="A股", HOLDER_NAME="组合一", HOLD_NUM=100)
        latest = dict(base, END_DATE="2026-12-08", NOTICE_DATE="2026-12-10", HOLD_NUM=130)
        records = [latest, base, dict(latest, HOLDER_NAME="组合二", HOLD_NUM=45),
                   dict(latest, END_DATE="2026-12-10", NOTICE_DATE="2026-12-12", HOLD_NUM=120),
                   dict(latest, END_DATE="2026-12-13", NOTICE_DATE="2026-12-15", HOLD_NUM=80)]
        result = holder_observations(records, anchor, DAY)
        self.assertEqual(len(result["rows"]), 3)
        self.assertEqual(result["rows"][0]["change"], -10)
        self.assertEqual(result["rows"][0]["previous"], "2026-12-08")
        self.assertIsNone(result["rows"][1]["change"])
        self.assertEqual(result["rows"][2]["change"], 30)
        self.assertEqual(holder_observations([base], anchor, DAY)["rows"], [])
        with self.assertRaises(ValueError):
            holder_observations([base, latest, latest], anchor, DAY)

    def test_register_delays_and_share_classes_do_not_invent_transactions(self):
        anchor = date(2026, 9, 30)
        base = dict(SECURITY_CODE="600001", SECURITY_NAME_ABBR="甲", END_DATE=anchor.isoformat(),
                    NOTICE_DATE="2026-10-25", SHARES_TYPE="A股", HOLDER_NAME="甲机构", HOLD_NUM=100)
        records = [base, dict(base, END_DATE="2026-11-28", NOTICE_DATE="2026-12-10", HOLD_NUM=15),
                   dict(base, END_DATE="2026-12-02", NOTICE_DATE="2026-12-06", HOLD_NUM=100),
                   dict(base, END_DATE="2026-12-11", NOTICE_DATE="2026-12-13", SHARES_TYPE="A股,H股")]
        rows = holder_observations(records, anchor, DAY)["rows"]
        self.assertEqual([r["change"] for r in rows], [None, None, 0])
        with patch.object(watch, "positions", return_value=records):
            with self.assertRaisesRegex(ValueError, "incomplete"):
                watch.update_register({"date": anchor.isoformat(), "rows": [{"code": "600002"}]}, True, DAY)

    def test_estimates_split_identified_a_shares_and_never_apply_a_price_to_h_shares(self):
        quarter = date(2026, 9, 30)
        row = dict(END_DATE=quarter.isoformat(), SECURITY_CODE="601939", HOLD_NUM=142857887595,
                   NOTICE_DATE="2026-10-31", HOLDER_NAME="中央汇金投资有限责任公司", SHARES_TYPE="A股,H股")
        other = dict(row, HOLD_NUM=100, SHARES_TYPE="A股", HOLDER_NAME="另一机构")
        basket = daily_basket([row, other], quarter, {"601939"})
        self.assertEqual(basket["shares"], {"601939": 267392944 + 100})
        self.assertEqual(basket["excluded"], 0)
        unknown = daily_basket([dict(row, HOLD_NUM=200), other], quarter, {"601939"})
        self.assertEqual((unknown["shares"], unknown["excluded"]), ({"601939": 100}, 1))
        with self.assertRaises(ValueError):
            daily_basket([row], quarter, {"601939", "601328"})

    def test_daily_estimates_require_all_closes_and_previously_disclosed_positions(self):
        row = dict(END_DATE="2026-09-30", SECURITY_CODE="600001", HOLD_NUM=20,
                   NOTICE_DATE="2026-11-03", HOLDER_NAME="甲", SHARES_TYPE="A股")
        basket = daily_basket([row, dict(row, SECURITY_CODE="600002", HOLD_NUM=10)],
                              date(2026, 9, 30), {"600001", "600002"})
        for day in (date(2026, 10, 30), date(2026, 11, 3), date(2027, 5, 6)):
            with self.assertRaises(ValueError):
                price_basket(basket, day, {})
        self.assertEqual(price_basket(basket, DAY, {"600001": 3.21, "600002": 1.02}),
                         ["2026-12-14", 74.4, 2, "2026-09-30"])
        self.assertEqual(price_basket(basket, DAY, {"600001": 3.21})[1:3], [None, 1])

    def test_wrong_date_or_adjustment_is_never_used_as_the_requested_price(self):
        rows = [{"股票代码": str(i), "收盘价_不复权[20261102]": 2, "收盘价_不复权[20261130]": 30,
                 "收盘价_前复权[20261103]": 33} for i in range(4500)]
        fixed = [{**r, "收盘价_不复权[20261103]": 3} for r in rows]
        days = [date(2026, 11, 2), date(2026, 11, 3)]
        with patch.object(watch, "query", side_effect=[rows, fixed]) as query:
            result = dict(watch.daily_closes(days))
        self.assertEqual(query.call_count, 2)
        self.assertEqual([result[d]["1"] for d in days], [2, 3])
        with patch.object(watch, "query", return_value=rows), self.assertRaises(ValueError):
            list(watch.daily_closes(days[-1:]))

    def test_new_day_shares_one_quote_query_and_preserves_quarterly_history(self):
        original = [["2026-09-30", 500, 1]]
        def filing(qty):
            return {"date": "2026-09-30", "history": original, "rows": [{"code": "600001"}],
                    "daily": {"basis": "2026-09-30", "available_after": "2026-12-11",
                              "shares": {"600001": qty}, "excluded": 0, "history": []}}
        snapshot = {"social": filing(100), "huijin": filing(200)}
        with patch.object(watch, "daily_closes", return_value=[(DAY, {"600001": 5})]) as quotes:
            watch.update_daily(snapshot, DAY)
            watch.update_daily(snapshot, DAY)
        quotes.assert_called_once_with([DAY])
        for key, total in [("social", 500), ("huijin", 1000)]:
            self.assertEqual(snapshot[key]["history"], [["2026-09-30", 500, 1]])
            self.assertEqual(snapshot[key]["daily"]["history"], [["2026-12-14", total, 1, "2026-09-30"]])

    def test_vix_rechecks_after_morning_collection_without_redating_other_data(self):
        previous = {"generated_at": "2026-12-15T09:30:55+08:00", "flows": {"date": "2026-12-14"},
                    "vix": {"date": "2026-12-11", "value": 23.25, "change": -2.98}}
        latest = {"date": "2026-12-14", "value": 24.61, "change": 1.36, "history": [["2026-12-14", 24.61]]}
        with patch.object(watch, "write_snapshot") as save, patch.object(watch, "vix", return_value=latest):
            self.assertTrue(watch.refresh_vix(previous, DAY))
            save.assert_called_once_with({**previous, "vix": latest})
            self.assertFalse(watch.refresh_vix({**previous, "vix": latest}, DAY))
            self.assertEqual(save.call_count, 1)
            self.assertTrue(watch.refresh_vix({**previous, "vix": {**latest, "history": []}}, DAY))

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

    def test_valuation_fallback_joins_same_day_by_code_not_position(self):
        pool = [{"股票代码": str(i), "所属同花顺行业": ["一级", str(i % 2)]} for i in range(4500)]
        pe = [{**row, "市盈率(pe,ttm)[20261214]": 15} for row in pool]
        pb = [{**row, "市净率(pb)[20261214]": 2 + i % 2} for i, row in enumerate(pool)]
        with patch.object(watch, "query", side_effect=[pe, TimeoutError(), pb[::-1]]):
            result = watch.valuations(DAY)
        self.assertEqual([s["pb"] for s in result["rows"]], [2, 3])
        self.assertEqual(result["valid"], 4500)
        with patch.object(watch, "query", side_effect=[pe, pool, pb[:-1] + [dict(pb[-1], 股票代码="other")]]):
            with self.assertRaises(ValueError):
                watch.valuations(DAY)

    def test_valuation_rejects_undated_stale_and_filtered_universes(self):
        rows = [{"股票代码": str(i), "所属同花顺行业": ["一级", "银行"],
                 "最新市盈率ttm": 42, "市净率[20261211]": 88} for i in range(4500)]
        valid = [{**r, "市盈率(pe,ttm)[20261214]": 20, "市净率[20261214]": 3} for r in rows]
        with patch.object(watch, "query", side_effect=[rows, valid]) as fetch:
            self.assertEqual(watch.valuations(DAY)["rows"][0]["pe"], 20)
            self.assertEqual(fetch.call_count, 2)
        with patch.object(watch, "query", side_effect=[rows, valid[:3561], []]):
            with self.assertRaises(ValueError):
                watch.valuations(DAY)

    def test_halted_holding_is_a_gap_not_a_sale_and_other_basket_stays_current(self):
        def filing(code):
            return {"date": "2026-09-30", "rows": [{"code": code, "name": "甲"}],
                    "daily": {"basis": "2026-09-30", "available_after": "2026-12-11",
                              "shares": {code: 100}, "excluded": 0}}
        snapshot = {"social": filing("600001"), "huijin": filing("600002")}
        detail = {"股票代码": "600001.SH", "交易状态[20261214]": "连续停牌", "成交量[20261214]": "0"}
        with patch.object(watch, "daily_closes", return_value=[(DAY, {"600002": 3})]), \
             patch.object(watch, "query", return_value=[detail]):
            watch.update_daily(snapshot, DAY)
        self.assertTrue(snapshot["social"]["daily"]["unpriced"][0]["halted"])
        self.assertIsNone(snapshot["social"]["daily"]["history"][-1][1])
        self.assertEqual(snapshot["huijin"]["daily"]["history"][-1][1], 300)
        detail.pop("成交量[20261214]")
        with patch.object(watch, "query", return_value=[detail]):
            gaps = watch.unpriced_positions(DAY, snapshot["social"]["daily"], {}, [])
        self.assertFalse(gaps[0]["halted"])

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

    def test_buyback_retry_and_page_integrity(self):
        lost = watch.requests.exceptions.ChunkedEncodingError("interrupted")
        page = Mock()
        page.json.return_value = {"result": {"pages": 1, "count": 1, "data": [
            {"UPDATEDATE": DAY.isoformat(), "REPURAMOUNT": 50, "REPURCODE": "a",
             "DIM_SCODE": "000001", "SECURITYSHORTNAME": "甲", "REPURPROGRESS": "004"}]}}
        with patch.object(watch.requests, "get", side_effect=[lost, page]) as fetch, patch.object(watch.time, "sleep"):
            self.assertEqual(watch.repurchases(DAY)["companies"], 1)
            self.assertEqual(fetch.call_count, 2)
        with patch.object(watch, "get") as fetch:
            fetch.return_value.json.side_effect = [
                {"result": {"pages": 2, "count": 2, "data": [{"REPURCODE": "a"}]}},
                {"result": {"pages": 2, "count": 3, "data": [{"REPURCODE": "b"}]}}]
            with self.assertRaisesRegex(ValueError, "total changed"):
                watch.repurchases(DAY)

    def test_curves_use_forty_reports_and_repair_gaps_without_mixing_shares(self):
        periods = report_periods(DAY)
        self.assertEqual(len(periods), 40)
        self.assertEqual(periods[0][0], date(2016, 12, 31))
        self.assertEqual(len(report_periods(date(2026, 1, 1))), 40)
        last = periods[-1][0].isoformat()
        old = {"date": last, "rows": [{"code": "1","shares": 999}], "history_source": "东方财富",
               "history": [[last, 999, 1]]}
        records = {("1", "A"): ("甲", 100), ("1", "B"): ("甲", 50)}
        with patch.object(watch, "disclosures", side_effect=[records, records, TimeoutError()] + [records]*37):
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

    def test_history_covers_ten_years(self):
        history = [(DAY - timedelta(days=i), 20 + i) for i in range(4000)]
        snap = watch.series(history, DAY)
        self.assertIn(["2016-12-14", 3672], snap["history"])
        self.assertLess(len(snap["history"]), 3700)
        self.assertEqual(snap["history"][-1], [DAY.isoformat(), 20])
        self.assertEqual(snap["change"], -1)

    def test_gold_backfill_stops_at_cached_overlap(self):
        def page(*days):
            response = unittest.mock.Mock()
            rows = [[(DAY - timedelta(days=i)).isoformat(), 1000 + i, 0, 1e11 + i] for i in days]
            response.json.return_value = {"data":{"keys":[{}, {"unit":"吨"}, {}, {"name":"总价值","unit":"美元"}], "values":rows}}
            return response
        legacy = {"history":[[DAY.isoformat(), 990], ["2021-11-01", 980]]}
        with patch.object(watch, "get", side_effect=[page(0, 1), page(2, 3660)]) as fetch:
            result = watch.gold(DAY, legacy)
            self.assertEqual(result["currency"], "USD")
            self.assertEqual(result["value"], 1e11)
            self.assertEqual(fetch.call_args.kwargs["params"]["max_date"], "2026-12-12")
            self.assertEqual(len(result["history"]), 4)
        with patch.object(watch, "get", return_value=page(0, 1)) as fetch:
            self.assertEqual(watch.gold(DAY, result), result)
            fetch.assert_called_once()
        five_years = {**result, "history": [[(DAY - timedelta(days=1840)).isoformat(), 1e11], *result["history"][1:]]}
        with patch.object(watch, "get", side_effect=[page(0, 1), page(1841, 3660)]) as fetch:
            extended = watch.gold(DAY, five_years)
            self.assertEqual(extended["history"][0], result["history"][0])
            self.assertEqual(fetch.call_args.kwargs["params"]["max_date"], (DAY-timedelta(days=1841)).isoformat())
            self.assertEqual(fetch.call_count, 2)

    def test_partial_failure_keeps_real_dates_and_does_not_refresh_domestic_data(self):
        old = {"vix": {"date": "2026-12-11", "value": 22}, "flows": {"date": "2026-12-11"}}
        with patch.object(watch, "vix", side_effect=TimeoutError("private")), \
             patch.object(watch, "fed_calendar", return_value={"date": DAY.isoformat()}), \
             patch.object(watch, "gold", return_value={"date": DAY.isoformat(), "value": 10}):
            result = watch.update(datetime(2026, 12, 14, 9, tzinfo=watch.RUN_TZ), old, True)
        self.assertEqual(result["vix"], {**old["vix"], "error": "TimeoutError"})
        self.assertEqual(result["flows"], old["flows"])
        self.assertEqual(result["gold"]["value"], 10)
