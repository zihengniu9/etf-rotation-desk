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


def positions(period, social):
    day, label = period
    key = day.strftime("%Y%m%d")
    result = {}
    for short, company in ({"社保": ""} if social else HOLDERS).items():
        text = (f"沪深A股，{label}社保持股数量大于0" if social else
                f"沪深A股，{label}十大流通股东含{company}，持股数量")
        rows = query(text)
        if not rows:
            raise ValueError("Holder data missing")
        for row in rows:
            if not social and (str(row["报告期截止日"]) != key or row["流通股东名称"] != company):
                raise ValueError("Unexpected holder or report date")
            shares = number(row[f"社保持股数量[{key}]"] if social else row["持股数量"])
            if not shares or shares < 0:
                raise ValueError("Invalid shares")
            result[(row["股票代码"].split(".")[0], short)] = (row["股票简称"], int(shares))
    return result


def huijin_disclosures(day):
    names = ",".join(f'"{name}"' for name in HOLDERS.values())
    params = {"reportName": "RPT_F10_EH_FREEHOLDERS", "columns": "ALL", "source": "WEB", "client": "WEB",
              "sortColumns": "UPDATE_DATE,SECURITY_CODE,HOLDER_RANK", "sortTypes": "-1,1,1",
              "pageSize": 500, "pageNumber": 1, "filter": f"(END_DATE='{day}')(HOLDER_NAME in ({names}))"}
    result = get("https://datacenter-web.eastmoney.com/api/data/v1/get", params=params).json()["result"]
    if len(result["data"]) != result["count"] or result["pages"] != 1:
        raise ValueError("Incomplete Huijin report")
    records = {}
    for row in result["data"]:
        if not row["SECUCODE"].endswith((".SH", ".SZ")) or not row["SECURITY_CODE"].startswith(("0", "3", "6")):
            continue
        key = row["SECURITY_CODE"], row["HOLDER_NAME"]
        shares = number(row["HOLD_NUM"])
        if (row["END_DATE"][:10] != day or not 1 <= row["HOLDER_RANK"] <= 10
                or key in records or not shares or shares < 0):
            raise ValueError("Unexpected Huijin disclosure")
        records[key] = (row["SECURITY_NAME_ABBR"], int(shares))
    if {key[1] for key in records} != set(HOLDERS.values()):
        raise ValueError("Missing Huijin reporting entity")
    return records


def institution(periods, social, old):
    # Do not mix an issuer universe filtered today with historical filings in the same curve.
    source = "问财" if social else "东方财富"
    cache = {r[0]: r for r in old.get("history", []) if r[1] is not None and old.get("history_source", "问财") == source}
    current_period = periods[-1][0].isoformat()
    if old.get("date") == current_period and old.get("rows"):
        result = {k: v for k, v in old.items() if k != "error"}
    else:
        previous, current = [positions(period, social) for period in periods[-2:]]
        result = holdings(previous, current, periods[-2:])
        if social:
            for period, records in zip(periods[-2:], (previous, current)):
                day = period[0].isoformat()
                cache[day] = [day, sum(v[1] for v in records.values()), len(records)]
    history = []
    for period in periods:
        day = period[0].isoformat()
        if day in cache:
            history.append(cache[day])
            continue
        try:
            records = positions(period, True) if social else huijin_disclosures(day)
        except Exception as exc:
            print(f"{period[1]} social={social}: {type(exc).__name__}", flush=True)
            history.append([day, None, None])
            continue
        history.append([day, sum(v[1] for v in records.values()), len({k[0] for k in records})])
    result["history"] = history
    result["history_source"] = source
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


def series(points, cutoff):
    start = cutoff - timedelta(days=750)
    history = sorted((d, value) for d, value in points if start <= d <= cutoff and value and value > 0)
    if len(history) < 2 or len(set(d for d, _ in history)) != len(history):
        raise ValueError("Incomplete historical series")
    return {"date": history[-1][0].isoformat(), "value": history[-1][1],
            "change": round(history[-1][1] - history[-2][1], 4),
            "history": [[d.isoformat(), value] for d, value in history]}


def vix(day):
    response = get("https://cdn.cboe.com/api/global/us_indices/daily_prices/VIX_History.csv")
    rows = csv.DictReader(response.content.decode("utf-8-sig").splitlines())
    return series(((datetime.strptime(r["DATE"], "%m/%d/%Y").date(), number(r["CLOSE"])) for r in rows), day)


def gold(day, previous=None):
    # Jin10 returns 20 disclosures at a time. Reuse verified rows after reaching the overlap.
    prices = {date.fromisoformat(d): v for d, v in (previous or {}).get("history", [])}
    oldest = day - timedelta(days=740)
    cursor = ""
    for _ in range(32):
        data = get("https://datacenter-api.jin10.com/reports/list_v2",
                   params={"category": "etf", "attr_id": "1", "max_date": cursor},
                   headers={"x-app-id": "rU6QIu7JHe2gOUeR", "x-version": "1.0.0",
                            "User-Agent": "Mozilla/5.0"}).json()["data"]
        if data["keys"][1]["unit"] != "吨" or not data["values"]:
            raise ValueError("Incomplete gold disclosures")
        batch = {date.fromisoformat(r[0]): number(r[1]) for r in data["values"]}
        if (cursor and min(batch).isoformat() > cursor) or any(not v or v < 0 for v in batch.values()):
            raise ValueError("Invalid gold history page")
        overlap = not prices.keys().isdisjoint(batch)
        prices.update(batch)
        if min(batch) <= oldest or (overlap and min(prices) <= oldest):
            return series(prices.items(), day)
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
        jobs = {}
    elif not overseas:
        jobs.update({"flows": lambda: flows(day), "valuation": lambda: valuations(day),
                     "buybacks": lambda: repurchases(today)})
    if not overseas:
        for key in ("social", "huijin"):
            old = previous.get(key, {})
            history = old.get("history", [])
            if (not old.get("history_source") or old.get("date") != periods[-1][0].isoformat() or old.get("error")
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


def main():
    parser = argparse.ArgumentParser()
    modes = parser.add_mutually_exclusive_group()
    modes.add_argument("--overseas", action="store_true")
    modes.add_argument("--holders-only", action="store_true")
    args = parser.parse_args()
    previous = json.loads(OUTPUT.read_text(encoding="utf-8-sig")) if OUTPUT.exists() else {}
    payload = update(datetime.now(RUN_TZ), previous, args.overseas, args.holders_only)
    data = json.dumps(payload, ensure_ascii=False, allow_nan=False, separators=(",", ":"))
    for path, text in ((OUTPUT, data), (OUTPUT.with_suffix(".js"), f"window.MARKET_WATCH = {data};")):
        tmp = path.with_suffix(path.suffix + ".tmp")
        tmp.write_text(text + "\n", encoding="utf-8")
        tmp.replace(path)
    targets = {"social", "huijin"} if args.holders_only else set(payload) - {"generated_at"}
    if args.overseas:
        targets = {"vix", "gold", "fed", "lpr"}
    return int(any(payload[k].get("error") or any(r[1] is None for r in payload[k].get("history", []))
                   for k in targets))


if __name__ == "__main__":
    raise SystemExit(main())
