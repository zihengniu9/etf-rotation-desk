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

from build_dashboard_status import RUN_TZ, collection_day_status, is_trading_day, latest_completed_trading_day
from financial_data import fetch_all
from update_latest_review import load_query_function

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
from low_buy_selector.market_watch import (HISTORY_YEARS, buybacks, daily_basket, etf_flows, holder_observations, holdings, industry_valuations,
                                          number, price_basket, report_periods)

OUTPUT = ROOT / "outputs" / "market_watch.json"
HOLDERS = {"汇金投资": "中央汇金投资有限责任公司", "汇金资管": "中央汇金资产管理有限责任公司"}
# Keep a margin around the ten-calendar-year window for leap years and late disclosures.
HISTORY_DAYS = 366 * HISTORY_YEARS + 14


def get(url, **kwargs):
    for attempt in range(3):
        try:
            response = requests.get(url, timeout=(8, 25), **kwargs)
            break
        except (requests.ConnectionError, requests.Timeout, requests.exceptions.ChunkedEncodingError):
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
    suffix = f"[{day:%Y%m%d}]"
    pe = "市盈率(pe,ttm)" + suffix
    pb = ("市净率" + suffix, "市净率(pb)" + suffix)
    # Wencai may return both dated fields for PE alone and neither for PE + PB.
    attempts = (("pe", f"{label}市盈率TTM"), ("both", f"{label}市盈率TTM，{label}市净率"),
                ("pb", f"{label}市净率"))
    merged = {}
    for variant, fields in attempts:
        try:
            rows = query("沪深A股，所属同花顺行业，" + fields)
        except Exception as exc:
            print(f"valuation {variant}: {type(exc).__name__}", flush=True)
            continue
        print(f"valuation {variant}: scanned={len(rows)} pe={sum(pe in r for r in rows)} "
              f"pb={sum(any(k in r for k in pb) for r in rows)}", flush=True)
        codes = {r.get("股票代码") for r in rows}
        if len(rows) < 4500 or len(codes) != len(rows) or not all(codes):
            continue
        # Join only identical universes, never by row order or undated "latest" fields.
        if not merged:
            merged = {code: {} for code in codes}
        if codes == merged.keys():
            for row in rows:
                target = merged[row["股票代码"]]
                for field in ("所属同花顺行业", pe, *pb):
                    if row.get(field) not in (None, ""):
                        target[field] = row[field]
            rows = list(merged.values())
        try:
            return industry_valuations(rows, day)
        except ValueError:
            continue
    raise ValueError("Incomplete dated valuation universe after all queries")


COUNCIL = "全国社会保障基金理事会"
COUNCIL_NAMES = [COUNCIL, *(COUNCIL + "转持" + n + "户" for n in "一二三")]


def shareholder_rows(day, condition, *, through=None):
    fields = ("SECUCODE,SECURITY_CODE,SECURITY_NAME_ABBR,HOLDER_NAME,HOLDER_RANK,"
              "END_DATE,HOLDER_MARKET_CAP,HOLDER_NEWTYPE,HOLD_NUM,SHARES_TYPE,NOTICE_DATE")
    dates = f"(END_DATE='{day}')" if not through else f"(END_DATE>='{day}')(NOTICE_DATE<='{through}')"
    params = {"reportName": "RPT_F10_EH_FREEHOLDERS", "columns": fields, "source": "WEB", "client": "WEB",
              "sortColumns": "END_DATE,SECURITY_CODE,HOLDER_RANK", "sortTypes": "1,1,1",
              "pageSize": 500, "filter": f"{dates}(HOLDER_RANK<=10){condition}"}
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
            end = row["END_DATE"][:10]
            key = code, row["HOLDER_NAME"], end
            if key in seen or not day <= end <= (through or day) or not 1 <= row["HOLDER_RANK"] <= 10:
                raise ValueError("Unexpected shareholder disclosure")
            seen.add(key)
            if row["SECUCODE"].endswith((".SH", ".SZ")) and code.startswith(("0", "3", "6")):
                yield row
        if page == pages and len(seen) == count:
            return
        if page >= pages:
            break
    raise ValueError("Incomplete shareholder report")


def positions(day, social, *, through=None):
    # Eastmoney classifies the Council itself as 'other', separately from its portfolios.
    names = COUNCIL_NAMES if social else HOLDERS.values()
    quoted = ",".join(f'"{name}"' for name in names)
    filters = [f"(HOLDER_NAME in ({quoted}))"]
    if social:
        filters.append('(HOLDER_NEWTYPE="社保")')
    records, seen = [], set()
    for condition in filters:
        for row in shareholder_rows(day, condition, through=through):
            holder, code = row["HOLDER_NAME"], row["SECURITY_CODE"]
            if holder not in names and not (social and row["HOLDER_NEWTYPE"] == "社保"):
                raise ValueError("Unexpected holder")
            key = code, holder, row["END_DATE"][:10]
            if key in seen:
                continue
            seen.add(key)
            records.append(row)
    entities = {holder for _, holder, end in seen if end == day}
    if social:
        if COUNCIL not in entities or not entities.difference(COUNCIL_NAMES):
            raise ValueError("Incomplete social security disclosure")
    elif entities != set(HOLDERS.values()):
        raise ValueError("Missing Huijin reporting entity")
    return records


def register_trails(report, social, today):
    """Add earlier points to the current stocks' charts without changing the comparison period."""
    events = report["rows"]
    if not events:
        return
    start = today.replace(year=today.year - HISTORY_YEARS, day=28 if today.month == 2 and today.day == 29 else today.day)
    names = COUNCIL_NAMES if social else HOLDERS.values()
    filters = {}
    for event in events:
        code = event["code"]
        if not re.fullmatch(r"\d{6}", code):
            raise ValueError("Unexpected shareholder stock code")
        if event["holder"] in names:
            condition = f'(HOLDER_NAME="{event["holder"]}")'
        elif social:
            condition = '(HOLDER_NEWTYPE="社保")'
        else:
            raise ValueError("Unknown shareholder")
        filters.setdefault(condition, set()).add(code)
    trails = {}
    for condition, codes in filters.items():
        ordered = sorted(codes)
        for offset in range(0, len(ordered), 60):
            quoted = ",".join(f'"{c}"' for c in ordered[offset:offset+60])
            for row in shareholder_rows(start.isoformat(), f"{condition}(SECURITY_CODE in ({quoted}))",
                                        through=today.isoformat()):
                end = row["END_DATE"][:10]
                qty = number(row["HOLD_NUM"])
                if end >= report["baseline"] or not qty or qty < 0 or not qty.is_integer():
                    continue
                key = row["SECURITY_CODE"], row["HOLDER_NAME"], row["SHARES_TYPE"]
                trails.setdefault(key, []).append((end, int(qty), row["NOTICE_DATE"][:10]))
    for event in events:
        key = event["code"], event["holder"], event["kind"]
        event["trail"] = [[end, qty] for end, qty, notice in sorted(trails.get(key, []))
                          if end <= notice <= event["notice"]]


def update_register(filing, social, today):
    baseline = date.fromisoformat(filing["date"])
    if baseline != report_periods(today)[-1][0]:
        raise ValueError("Missing latest filing for register comparison")
    records = positions(filing["date"], social, through=today.isoformat())
    anchor = {r["SECURITY_CODE"] for r in records if r["END_DATE"][:10] == filing["date"]}
    if anchor != {r["code"] for r in filing["rows"]}:
        raise ValueError("Register baseline incomplete")
    report = holder_observations(records, baseline, today)
    try:
        register_trails(report, social, today)
    except Exception as exc:
        report["trail_error"] = type(exc).__name__
        print(f"WARN register history: {type(exc).__name__}", flush=True)
    filing["register"] = report
    print(f"register social={social} checked={today} baseline={baseline} companies={len(anchor)} "
          f"later observations={len(report['rows'])}", flush=True)


def disclosures(day, social):
    labels = {name: short for short, name in HOLDERS.items()}
    records = {}
    for row in positions(day, social):
        value = number(row["HOLDER_MARKET_CAP"])
        if not value or value < 0:
            raise ValueError("Missing market value")
        key = row["SECURITY_CODE"], "社保" if social else labels[row["HOLDER_NAME"]]
        total = records[key][1] if key in records else 0
        records[key] = (row["SECURITY_NAME_ABBR"], round(total + value, 2))
    return records


def daily_closes(days):
    fields = "，".join(f"{d.year}年{d.month}月{d.day}日收盘价（不复权）" for d in days)
    rows = query("沪深A股，股票代码，" + fields)
    for day in days:
        field = f"收盘价_不复权[{day:%Y%m%d}]"
        prices = {r["股票代码"].split(".")[0]: r.get(field) for r in rows}
        if len(prices) != len(rows) or sum((number(v) or 0) > 0 for v in prices.values()) < 4500:
            # Multi-date natural-language queries occasionally resolve 11/3 as 11/30.
            if len(days) == 1:
                raise ValueError(f"Incomplete unadjusted closes for {day}")
            yield from daily_closes([day])
            continue
        yield day, prices


def unpriced_positions(day, basket, prices, rows):
    names = {r["code"]: r.get("name", "") for r in rows}
    missing = [c for c in basket["shares"] if (number(prices.get(c)) or 0) <= 0]
    if not missing:
        return []
    halted = set()
    # Only label a halt when the same day's explicit status and volume agree.
    if len(missing) <= 5 and all(re.fullmatch(r"\d{6}", c) for c in missing):
        label = day.strftime("%Y年%m月%d日")
        try:
            details = query(f"{'、'.join(missing)}，{label}交易状态，{label}成交量，停牌原因")
            for r in details:
                status = str(r.get(f"交易状态[{day:%Y%m%d}]") or "")
                if ("停牌" in status and not re.search("未停牌|不停牌|复牌", status)
                        and number(r.get(f"成交量[{day:%Y%m%d}]")) == 0):
                    halted.add(r["股票代码"].split(".")[0])
        except Exception as exc:
            print(f"WARN trading status: {type(exc).__name__}", flush=True)
    return [{"code": c, "name": names.get(c, ""), "halted": c in halted} for c in missing]


def update_daily(snapshot, day):
    quarter = report_periods(day)[-1][0]
    baskets, history, missing = {}, {}, set()
    for key in ("social", "huijin"):
        filing = snapshot[key]
        old = filing.get("daily") or {}
        try:
            if filing.get("date") != quarter.isoformat() or not filing.get("rows") or filing.get("error"):
                raise ValueError("Missing quarterly basis")
            if old.get("basis") == filing["date"] and old.get("shares"):
                basket = {k: old[k] for k in ("basis", "available_after", "shares", "excluded")}
            else:
                basket = daily_basket(positions(filing["date"], key == "social"), quarter,
                                      {r["code"] for r in filing["rows"]})
        except Exception as exc:
            filing["daily"] = {**old, "error": type(exc).__name__}
            print(f"WARN {key} daily basis: {type(exc).__name__}", flush=True)
            continue
        baskets[key] = basket
        cutoff = (day - timedelta(days=HISTORY_DAYS)).isoformat()
        history[key] = {r[0]: r for r in old.get("history", []) if cutoff <= r[0] <= day.isoformat()}
        current = day
        while current.isoformat() > basket["available_after"]:
            row = history[key].get(current.isoformat())
            if is_trading_day(current) and (not row or (row[1] is None and (day-current).days <= 7)):
                missing.add(current)
            current -= timedelta(days=1)

    # Both institutions share a dated, unadjusted Wencai cross-section.
    days = sorted(missing)
    unpriced = {}
    for offset in range(0, len(days), 5):
        for d, prices in daily_closes(days[offset:offset+5]):
            for key, basket in baskets.items():
                if d.isoformat() > basket["available_after"]:
                    history[key][d.isoformat()] = price_basket(basket, d, prices)
                    if d == day and history[key][d.isoformat()][1] is None:
                        unpriced[key] = unpriced_positions(d, basket, prices, snapshot[key]["rows"])
            print(f"daily close: {d} source=hithink-astock-selector scanned={len(prices)}", flush=True)
    for key, basket in baskets.items():
        points = sorted(history[key].values())
        if not points or points[-1][0] != day.isoformat():
            snapshot[key]["daily"] = {**snapshot[key].get("daily", {}), "error": "MissingClose"}
            continue
        snapshot[key]["daily"] = {**basket, "date": points[-1][0], "history": points,
                                  "unpriced": unpriced.get(key, []),
                                  "source": "东方财富 · 问财", "currency": "CNY"}
        print(f"{key} daily: {day} basis={basket['basis']} valid={points[-1][2]}/{len(basket['shares'])}"
              f" excluded={basket['excluded']} closes={len(points)}", flush=True)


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
        if old.get("daily"):
            result["daily"] = old["daily"]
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
    params = {"reportName": "RPTA_WEB_GETHGLIST_NEW", "source": "WEB",
              "columns": "UPDATEDATE,REPURAMOUNT,REPURCODE,DIM_SCODE,SECURITYSHORTNAME,REPURPROGRESS",
              "sortColumns": "UPD,DIM_DATE,DIM_SCODE", "sortTypes": "-1,-1,-1", "pageSize": 500,
              "filter": f"(UPDATEDATE>='{day - timedelta(days=29)}')(UPDATEDATE<='{day}')"}
    records = []
    for page in range(1, 21):
        params["pageNumber"] = page
        result = get("https://datacenter-web.eastmoney.com/api/data/v1/get", params=params).json()["result"]
        if page == 1:
            pages, count = result["pages"], result["count"]
        if (result["pages"], result["count"]) != (pages, count):
            raise ValueError("Buyback total changed during collection")
        records.extend(result["data"])
        if page == result["pages"]:
            if len(records) != result["count"] or len({r["REPURCODE"] for r in records}) != len(records):
                raise ValueError("Buyback pages inconsistent")
            return buybacks(records, day)
    raise ValueError("Buyback pages incomplete")


def series(points, cutoff, days=HISTORY_DAYS):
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
    if len(result["history"]) < 230 * HISTORY_YEARS or date.fromisoformat(result["history"][0][0]) > day - timedelta(days=365 * HISTORY_YEARS):
        raise ValueError("Incomplete Cboe close history")
    return result


def gold(day, previous=None):
    # Jin10 returns 20 disclosures at a time. Reuse verified rows after reaching the overlap.
    prices = {date.fromisoformat(d): v for d, v in (previous or {}).get("history", [])
              if previous.get("currency") == "USD"}
    oldest = day - timedelta(days=366 * HISTORY_YEARS)
    cursor = ""
    for _ in range(HISTORY_DAYS // 20 + 2):
        data = get("https://datacenter-api.jin10.com/reports/list_v2",
                   params={"category": "etf", "attr_id": "1", "max_date": cursor},
                   headers={"x-app-id": "rU6QIu7JHe2gOUeR", "x-version": "1.0.0",
                            "User-Agent": "Mozilla/5.0"}).json()["data"]
        if data["keys"][3]["unit"] != "美元" or data["keys"][3]["name"] != "总价值" or not data["values"]:
            raise ValueError("Incomplete gold disclosures")
        batch = {date.fromisoformat(r[0]): number(r[3]) for r in data["values"]}
        if (cursor and max(batch).isoformat() > cursor) or any(not v or v < 0 for v in batch.values()):
            raise ValueError("Invalid gold history page")
        overlap = not prices.keys().isdisjoint(batch)
        prices.update(batch)
        # After reaching a known page, resume at the oldest cached disclosure.
        boundary = min(prices) if overlap else min(batch)
        if boundary <= oldest:
            return {**series(prices.items(), day), "currency": "USD"}
        cursor = (boundary - timedelta(days=1)).isoformat()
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
    if not old.get("error") and all(latest[k] == old.get(k) for k in ("date", "value", "change", "history")):
        return False
    # Do not advance the timestamp of unrelated Chinese market data.
    write_snapshot({**previous, "vix": latest})
    return True


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--allow-partial", action="store_true",
                        help="Let the cloud publisher audit individual sections of a written snapshot")
    modes = parser.add_mutually_exclusive_group()
    modes.add_argument("--overseas", action="store_true")
    modes.add_argument("--holders-only", action="store_true")
    modes.add_argument("--vix-only", action="store_true")
    modes.add_argument("--daily-only", action="store_true", help="Update daily institutional estimates only")
    modes.add_argument("--registers-only", action="store_true", help="Check disclosed shareholder registers only")
    args = parser.parse_args()
    previous = json.loads(OUTPUT.read_text(encoding="utf-8-sig")) if OUTPUT.exists() else {}
    if args.vix_only:
        refresh_vix(previous, datetime.now(RUN_TZ).date())
        return 0
    previous.update(previous.pop("holding_values", {}))
    now = datetime.now(RUN_TZ)
    if args.registers_only:
        for key in ("social", "huijin"):
            update_register(previous[key], key == "social", now.date())
        write_snapshot(web_snapshot(previous))
        return 0
    if args.daily_only:
        collection_day_status(now.date())
        update_daily(previous, latest_completed_trading_day(now))
        write_snapshot(web_snapshot(previous))
        return 0
    payload = update(now, previous, args.overseas, args.holders_only)
    if not args.overseas and not args.holders_only:
        for key in ("social", "huijin"):
            filing = payload[key]
            try:
                update_register(filing, key == "social", now.date())
            except Exception as exc:
                print(f"WARN {key} registers: {type(exc).__name__}", flush=True)
                filing["register"] = {**filing.get("register", {}), "error": type(exc).__name__}
        try:
            update_daily(payload, latest_completed_trading_day(now))
        except Exception as exc:
            # A daily price outage must not block quarterly or unrelated observations.
            print(f"WARN institutional estimates: {type(exc).__name__}", flush=True)
            for key in ("social", "huijin"):
                payload[key]["daily"] = {**payload[key].get("daily", {}), "error": type(exc).__name__}
    write_snapshot(web_snapshot(payload))
    if args.allow_partial:
        return 0
    targets = {"social", "huijin", "gold"} if args.holders_only else set(payload) - {"generated_at"}
    if args.overseas:
        targets = {"vix", "gold", "fed", "lpr"}
    return int(any(payload[k].get("error") or any(r[1] is None for r in payload[k].get("history", []))
                   for k in targets))


if __name__ == "__main__":
    raise SystemExit(main())
