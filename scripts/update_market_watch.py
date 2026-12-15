"""Collect independent, dated observations for the home page."""
from __future__ import annotations

import argparse
import calendar
import csv
import json
import re
import sys
import time
from datetime import date, datetime, timedelta
from pathlib import Path

import requests
from lxml import html

from build_dashboard_status import RUN_TZ, collection_day_status, latest_completed_trading_day
from financial_data import fetch_all
from update_latest_review import load_query_function

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
from low_buy_selector.market_watch import buybacks, etf_flows, holdings, industry_valuations, number, report_periods

OUTPUT = ROOT / "outputs" / "market_watch.json"
HOLDERS = {"汇金投资": "中央汇金投资有限责任公司", "汇金资管": "中央汇金资产管理有限责任公司"}


def get(url, **kwargs):
    for attempt in range(3):
        try:
            response = requests.get(url, timeout=(8, 25), **kwargs)
            break
        except (requests.ConnectionError, requests.Timeout):
            if attempt == 2:
                raise
            time.sleep(1 + attempt)
    response.raise_for_status()
    return response


def query(text, code="股票代码"):
    data = fetch_all(load_query_function(), text, page_size=6000, timeout=55, code_field=code)
    return data["datas"]


def flows(day):
    rows = query(f"场内ETF基金，{day:%Y年%m月%d日}主力净流入额，基金类型，跟踪指数", "基金代码")
    if len(rows) < 1000:
        raise ValueError("Incomplete ETF universe")
    return etf_flows(rows, day)


def valuations(day):
    label = day.strftime("%Y年%m月%d日")
    rows = query(f"沪深A股，所属同花顺行业，{label}市盈率TTM，{label}市净率")
    if len(rows) < 4500:
        raise ValueError("Incomplete A-share universe")
    return industry_valuations(rows, day)


COUNCIL = "全国社会保障基金理事会"
COUNCIL_NAMES = [COUNCIL, *(COUNCIL + "转持" + n + "户" for n in "一二三")]


def shareholder_rows(day, condition):
    fields = ("SECUCODE,SECURITY_CODE,SECURITY_NAME_ABBR,HOLDER_NAME,HOLDER_RANK,"
              "END_DATE,HOLDER_MARKET_CAP,HOLDER_NEWTYPE")
    params = {"reportName": "RPT_F10_EH_FREEHOLDERS", "columns": fields, "source": "WEB", "client": "WEB",
              "sortColumns": "SECURITY_CODE,HOLDER_RANK", "sortTypes": "1,1",
              "pageSize": 500, "filter": f"(END_DATE='{day}')(HOLDER_RANK<=10){condition}"}
    seen = set()
    for page in range(1, 21):
        params["pageNumber"] = page
        result = get("https://datacenter-web.eastmoney.com/api/data/v1/get", params=params).json()["result"]
        if page == 1:
            count, pages = result["count"], result["pages"]
        if not result["data"] or (count, pages) != (result["count"], result["pages"]):
            raise ValueError("Inconsistent shareholder pages")
        for row in result["data"]:
            code = row["SECURITY_CODE"]
            key = (code, row["HOLDER_NAME"])
            if key in seen or row["END_DATE"][:10] != day or not 1 <= row["HOLDER_RANK"] <= 10:
                raise ValueError("Unexpected shareholder disclosure")
            seen.add(key)
            if row["SECUCODE"].endswith((".SH", ".SZ")) and code.startswith(("0", "3", "6")):
                yield row
        if page == pages and len(seen) == count:
            return
        if page >= pages:
            break
    raise ValueError("Incomplete shareholder report")


def disclosures(day, social):
    # Eastmoney classifies the Council itself as 'other', separately from its portfolios.
    names = COUNCIL_NAMES if social else HOLDERS.values()
    quoted = ",".join(f'"{name}"' for name in names)
    filters = [f"(HOLDER_NAME in ({quoted}))"]
    if social:
        filters.append('(HOLDER_NEWTYPE="社保")')
    records, seen = {}, set()
    labels = {name: short for short, name in HOLDERS.items()}
    for condition in filters:
        for row in shareholder_rows(day, condition):
            holder, code = row["HOLDER_NAME"], row["SECURITY_CODE"]
            if holder not in names and not (social and row["HOLDER_NEWTYPE"] == "社保"):
                raise ValueError("Unexpected holder")
            if (code, holder) in seen:
                continue
            seen.add((code, holder))
            value = number(row["HOLDER_MARKET_CAP"])
            if not value or value < 0:
                raise ValueError("Missing market value")
            key = code, "社保" if social else labels[holder]
            total = records[key][1] if key in records else 0
            records[key] = (row["SECURITY_NAME_ABBR"], round(total + value, 2))
    entities = {holder for _, holder in seen}
    if social:
        if COUNCIL not in entities or not entities.difference(COUNCIL_NAMES):
            raise ValueError("Incomplete social security disclosure")
    elif entities != set(HOLDERS.values()):
        raise ValueError("Missing Huijin reporting entity")
    return records


def institution(periods, social, old):
    if old.get("currency") != "CNY" or old.get("history_source") != "东方财富":
        old = {}
    cache = {r[0]: r for r in old.get("history", []) if r[1] is not None}
    dates = [p[0].isoformat() for p in periods]
    if old.get("date") == dates[-1] and old.get("rows"):
        result = {k: v for k, v in old.items() if k != "error"}
    else:
        previous, current = [disclosures(day, social) for day in dates[-2:]]
        result = holdings(previous, current, periods[-2:])
        for day, records in zip(dates[-2:], (previous, current)):
            cache[day] = [day, round(sum(v[1] for v in records.values()), 2), len({k[0] for k in records})]
    for day in dates:
        if day in cache:
            continue
        try:
            records = disclosures(day, social)
        except Exception as exc:
            print(f"{day} social={social}: {type(exc).__name__}", flush=True)
            continue
        cache[day] = [day, round(sum(v[1] for v in records.values()), 2), len({k[0] for k in records})]
    result["history"] = [cache.get(day, [day, None, None]) for day in dates]
    result["history_source"] = "东方财富"
    return result


def repurchases(day):
    params = {"reportName": "RPTA_WEB_GETHGLIST_NEW", "columns": "ALL", "source": "WEB",
              "sortColumns": "UPD,DIM_DATE,DIM_SCODE", "sortTypes": "-1,-1,-1", "pageSize": 500,
              "filter": f"(UPDATEDATE>='{day - timedelta(days=29)}')(UPDATEDATE<='{day}')"}
    records = []
    for page in range(1, 21):
        params["pageNumber"] = page
        result = get("https://datacenter-web.eastmoney.com/api/data/v1/get", params=params).json()["result"]
        records.extend(result["data"])
        if page == result["pages"]:
            if len(records) != result["count"] or len({r["REPURCODE"] for r in records}) != len(records):
                raise ValueError("Buyback pages inconsistent")
            return buybacks(records, day)
    raise ValueError("Buyback pages incomplete")


def series(points, cutoff, days=750):
    start = cutoff - timedelta(days=days)
    history = sorted((d, value) for d, value in points if start <= d <= cutoff and value and value > 0)
    if len(history) < 2 or len(set(d for d, _ in history)) != len(history):
        raise ValueError("Incomplete historical series")
    return {"date": history[-1][0].isoformat(), "value": history[-1][1],
            "change": round(history[-1][1] - history[-2][1], 4),
            "history": [[d.isoformat(), value] for d, value in history]}


def vix(day):
    response = get("https://cdn.cboe.com/api/global/us_indices/daily_prices/VIX_History.csv",
                   headers={"Cache-Control": "no-cache"})
    rows = csv.DictReader(response.content.decode("utf-8-sig").splitlines())
    result = series(((datetime.strptime(r["DATE"], "%m/%d/%Y").date(), number(r["CLOSE"])) for r in rows), day)
    if len(result["history"]) < 450:
        raise ValueError("Incomplete Cboe close history")
    return result


def gold(day, previous=None):
    # Jin10 returns 20 disclosures at a time. Reuse verified rows after reaching the overlap.
    prices = {date.fromisoformat(d): v for d, v in (previous or {}).get("history", [])
              if previous.get("currency") == "USD"}
    oldest = day - timedelta(days=1840)
    cursor = ""
    for _ in range(90):
        data = get("https://datacenter-api.jin10.com/reports/list_v2",
                   params={"category": "etf", "attr_id": "1", "max_date": cursor},
                   headers={"x-app-id": "rU6QIu7JHe2gOUeR", "x-version": "1.0.0",
                            "User-Agent": "Mozilla/5.0"}).json()["data"]
        if data["keys"][3]["unit"] != "美元" or data["keys"][3]["name"] != "总价值" or not data["values"]:
            raise ValueError("Incomplete gold disclosures")
        batch = {date.fromisoformat(r[0]): number(r[3]) for r in data["values"]}
        if (cursor and min(batch).isoformat() > cursor) or any(not v or v < 0 for v in batch.values()):
            raise ValueError("Invalid gold history page")
        overlap = not prices.keys().isdisjoint(batch)
        prices.update(batch)
        if min(batch) <= oldest or (overlap and min(prices) <= oldest):
            return {**series(prices.items(), day, days=1870), "currency": "USD"}
        cursor = (min(batch) - timedelta(days=1)).isoformat()
    raise ValueError("Gold history incomplete")


def fed_calendar(today):
    response = get("https://www.federalreserve.gov/monetarypolicy/fomccalendars.htm")
    tree = html.fromstring(response.content)
    events = []
    for panel in tree.find_class("panel-heading"):
        match = re.search(r"(\d{4}) FOMC Meetings", panel.text_content())
        if not match or int(match[1]) < today.year:
            continue
        for meeting in panel.getparent().find_class("fomc-meeting"):
            month = meeting.find_class("fomc-meeting__month")[0].text_content().strip().split("/")[-1]
            dates = meeting.find_class("fomc-meeting__date")[0].text_content().strip()
            if not re.fullmatch(r"\d{1,2}[-–]\d{1,2}\*?", dates):
                continue
            month_num = list(calendar.month_abbr).index(month[:3])
            end = date(int(match[1]), month_num, int(re.findall(r"\d+", dates)[-1]))
            if end >= today:
                events.append(end.isoformat())
    if not events:
        raise ValueError("FOMC schedule unavailable")
    return {"date": today.isoformat(), "meetings": sorted(set(events))}


def lpr_calendar(today):
    this_month = today.replace(day=20)
    next_month = (this_month + timedelta(days=31)).replace(day=20)
    for day in (this_month, next_month):
        while collection_day_status(day) != "trading":
            day += timedelta(days=1)
        if day >= today:
            return {"date": today.isoformat(), "scheduled": day.isoformat()}
    raise ValueError("LPR calendar unavailable")


def update(now, previous, overseas=False, holders_only=False):
    today = now.date()
    day = latest_completed_trading_day(now)
    periods = report_periods(today)
    jobs = {"vix": lambda: vix(today), "gold": lambda: gold(today, previous.get("gold")),
            "fed": lambda: fed_calendar(today), "lpr": lambda: lpr_calendar(today)}
    if holders_only:
        jobs = {"gold": jobs["gold"]}
    elif not overseas:
        jobs.update({"flows": lambda: flows(day), "valuation": lambda: valuations(day),
                     "buybacks": lambda: repurchases(today)})
    if not overseas:
        for key in ("social", "huijin"):
            old = previous.get(key, {})
            history = old.get("history", [])
            if (old.get("currency") != "CNY" or old.get("history_source") != "东方财富"
                    or old.get("date") != periods[-1][0].isoformat() or old.get("error")
                    or len(history) != len(periods) or any(row[1] is None for row in history)):
                jobs[key] = lambda k=key: institution(periods, k == "social", previous.get(k, {}))
    snapshot = {**previous, "generated_at": now.isoformat(timespec="seconds")}
    for key, collect in jobs.items():
        old = previous.get(key, {})
        try:
            result = collect()
            if result["date"] < old.get("date", ""):
                raise ValueError("Source date regressed")
            snapshot[key] = result
            count = len(result.get("rows", result.get("history", result.get("meetings", [result]))))
            print(f"{key}: {result['date']} scanned={result.get('scanned', count)} rows={count}", flush=True)
        except Exception as exc:
            # Never publish provider error bodies or credentials.
            snapshot[key] = {**old, "error": type(exc).__name__}
            print(f"{key}: {type(exc).__name__} (prior date retained: {old.get('date')})", flush=True)
    return snapshot


def web_snapshot(snapshot):
    # Cached pre-currency clients always interpret the old top-level keys as shares or tonnes.
    payload = dict(snapshot)
    values = {}
    for key, currency in (("social", "CNY"), ("huijin", "CNY"), ("gold", "USD")):
        item = payload.pop(key, None)
        if item and item.get("currency") == currency:
            values[key] = item
    payload["holding_values"] = values
    return payload


def write_snapshot(payload):
    data = json.dumps(payload, ensure_ascii=False, allow_nan=False, separators=(",", ":"))
    for path, text in ((OUTPUT, data), (OUTPUT.with_suffix(".js"), f"window.MARKET_WATCH = {data};")):
        tmp = path.with_suffix(path.suffix + ".tmp")
        tmp.write_text(text + "\n", encoding="utf-8")
        tmp.replace(path)


def refresh_vix(previous, day):
    if not previous.get("generated_at"):
        raise ValueError("A complete market snapshot is required before a VIX-only update")
    old = previous.get("vix") or {}
    latest = vix(day)
    if latest["date"] < old.get("date", ""):
        raise ValueError("Cboe returned an older close")
    print(f"VIX: {latest['date']} close={latest['value']} change={latest['change']:+}")
    if not old.get("error") and all(latest[k] == old.get(k) for k in ("date", "value", "change")):
        return False
    # Do not advance the timestamp of unrelated Chinese market data.
    write_snapshot({**previous, "vix": latest})
    return True


def main():
    parser = argparse.ArgumentParser()
    modes = parser.add_mutually_exclusive_group()
    modes.add_argument("--overseas", action="store_true")
    modes.add_argument("--holders-only", action="store_true")
    modes.add_argument("--vix-only", action="store_true")
    args = parser.parse_args()
    previous = json.loads(OUTPUT.read_text(encoding="utf-8-sig")) if OUTPUT.exists() else {}
    if args.vix_only:
        refresh_vix(previous, datetime.now(RUN_TZ).date())
        return 0
    previous.update(previous.pop("holding_values", {}))
    payload = update(datetime.now(RUN_TZ), previous, args.overseas, args.holders_only)
    write_snapshot(web_snapshot(payload))
    targets = {"social", "huijin", "gold"} if args.holders_only else set(payload) - {"generated_at"}
    if args.overseas:
        targets = {"vix", "gold", "fed", "lpr"}
    return int(any(payload[k].get("error") or any(r[1] is None for r in payload[k].get("history", []))
                   for k in targets))


if __name__ == "__main__":
    raise SystemExit(main())
