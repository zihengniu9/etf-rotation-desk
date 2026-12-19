"""Descriptive market snapshots only. None of these values enter strategy gates."""
from __future__ import annotations

from collections import defaultdict
from datetime import date, timedelta
from math import isfinite
from statistics import fmean


def number(value):
    try:
        value = float(value)
    except (TypeError, ValueError):
        return None
    return value if isfinite(value) else None


def etf_flows(rows, day):
    groups = defaultdict(list)
    valid = 0
    key = f"主力资金流向[{day:%Y%m%d}]"
    for row in rows:
        net = number(row.get(key))
        if net is None:
            continue
        code = row["基金代码"].split(".")[0]
        valid += 1
        labels = row.get("基金类型") or []
        if isinstance(labels, str):
            labels = labels.replace("||", ";").split(";")
        # Each ETF contributes exactly once even when the provider tags multiple concepts.
        theme = next((t.split("-", 1)[1] for prefix in ("主题ETF-", "行业ETF-", "风格策略ETF-")
                      for t in labels if t.startswith(prefix)), None)
        name = row.get("基金扩位简称") or row["基金简称"]
        bucket = theme or row.get("跟踪指数") or name
        groups[(bool(theme), bucket)].append({"code": code, "name": name, "net": round(net, 2)})
    if not rows or valid < len(rows) * 0.9:
        raise ValueError("ETF dated flow coverage incomplete")
    result = []
    for (thematic, theme), funds in groups.items():
        total = round(sum(fund["net"] for fund in funds), 2)
        if total > 0:
            funds.sort(key=lambda r: -r["net"])
            result.append({"theme": theme, "thematic": thematic, "net": total, "funds": funds})
    result.sort(key=lambda r: -r["net"])
    return {"date": day.isoformat(), "scanned": len(rows), "valid": valid, "groups": len(groups),
            "thematic_count": sum(len(items) for (tag, _), items in groups.items() if tag),
            "rows": result}


def industry_valuations(rows, day):
    sectors = defaultdict(list)
    suffix = f"[{day:%Y%m%d}]"
    for row in rows:
        path = row.get("所属同花顺行业") or []
        if isinstance(path, str):
            path = path.split("-")
        if len(path) < 2 or not path[1]:
            continue
        pe = number(row.get("市盈率(pe,ttm)" + suffix))
        pb = number(row.get("市净率" + suffix, row.get("市净率(pb)" + suffix)))
        sectors[path[1]].append((pe, pb))
    result = []
    for sector, quotes in sorted(sectors.items()):
        record = {"sector": sector, "count": len(quotes)}
        for field, values in zip(("pe", "pb"), zip(*quotes)):
            positive = [v for v in values if v is not None and v > 0]
            record[field] = round(fmean(positive), 2) if positive else None
            record[field + "_n"] = len(positive)
        result.append(record)
    valid = sum(r["count"] for r in result)
    if not valid or valid < len(rows) * 0.95 or any(
        sum(r[k] for r in result) < valid * 0.5 for k in ("pe_n", "pb_n")
    ):
        raise ValueError("Dated valuation fields or sectors incomplete")
    return {"date": day.isoformat(), "scanned": len(rows), "valid": valid, "rows": result}


def filing_deadline(quarter: date) -> date:
    year = quarter.year
    return {3: date(year, 4, 30), 6: date(year, 8, 31),
            9: date(year, 10, 31), 12: date(year + 1, 4, 30)}[quarter.month]


HISTORY_YEARS = 10


def report_periods(today: date):
    # Wait for the regular filing deadline, not just the quarter end.
    periods = []
    for year in range(today.year - HISTORY_YEARS - 1, today.year + 1):
        for month, end, label in (
            (3, 31, "一季报"), (6, 30, "中报"), (9, 30, "三季报"), (12, 31, "年报"),
        ):
            quarter = date(year, month, end)
            if today > filing_deadline(quarter):
                periods.append((quarter, f"{year}年{label}"))
    return periods[-4 * HISTORY_YEARS:]


# Issuer filings split the mixed A/H rows that the shareholder feed aggregates.
# Match the quarter, entity and combined quantity; never roll the split forward.
A_SHARE_SPLITS = {
    # https://static.cninfo.com.cn/finalpage/2026-10-31/1225650048.PDF p.3
    ("2026-09-30", "601328", "全国社会保障基金理事会", 11_538_488_900): 3_105_155_568,
    # https://www.sse.com.cn/disclosure/listedinfo/announcement/c/new/2026-10-31/601939_20261031_Z0MS.pdf p.4
    ("2026-09-30", "601939", "中央汇金投资有限责任公司", 142_857_887_595): 267_392_944,
}


def daily_basket(rows, quarter, reported_codes):
    shares = defaultdict(int)
    available = filing_deadline(quarter)
    excluded = 0
    seen = set()
    for row in rows:
        code, name = row["SECURITY_CODE"], row["HOLDER_NAME"]
        count = number(row.get("HOLD_NUM"))
        if (row["END_DATE"][:10] != quarter.isoformat() or not count or count < 0
                or not count.is_integer() or (code, name) in seen):
            raise ValueError("Invalid or duplicate disclosed position")
        seen.add((code, name))
        available = max(available, date.fromisoformat(row["NOTICE_DATE"][:10]))
        if row["SHARES_TYPE"] != "A股":
            count = A_SHARE_SPLITS.get((quarter.isoformat(), code, name, int(count)))
            if count is None:
                excluded += 1
                continue
        shares[code] += int(count)
    if not shares or {code for code, _ in seen} != reported_codes:
        raise ValueError("Daily basket does not match the quarterly universe")
    return {"basis": quarter.isoformat(), "available_after": available.isoformat(),
            "shares": dict(shares), "excluded": excluded}


def price_basket(basket, day, prices):
    if day.isoformat() <= basket["available_after"] or report_periods(day)[-1][0].isoformat() != basket["basis"]:
        raise ValueError("Disclosure unavailable at this close")
    shares = basket["shares"]
    cents = 0
    valid = 0
    for code, quantity in shares.items():
        price = number(prices.get(code))
        if price and price > 0:
            cents += quantity * round(price * 100)
            valid += 1
    # A missing quote is not a sale. Leave a gap instead of summing a smaller basket.
    return [day.isoformat(), cents / 100 if valid == len(shares) else None, valid, basket["basis"]]


def holder_observations(records, baseline, as_of):
    """Compare visible share counts, never prices, across successive dated registers."""
    first = baseline.isoformat()
    cutoff = as_of.isoformat()
    observations = []
    seen = set()
    for r in records:
        end, notice = r["END_DATE"][:10], r["NOTICE_DATE"][:10]
        if notice > cutoff or end < first:
            continue
        if date.fromisoformat(end) > date.fromisoformat(notice):
            raise ValueError("Invalid register dates")
        key = r["SECURITY_CODE"], r["HOLDER_NAME"], end
        qty = number(r["HOLD_NUM"])
        if key in seen or not qty or qty < 0 or not qty.is_integer() or not r["SHARES_TYPE"]:
            raise ValueError("Invalid share observation")
        seen.add(key)
        observations.append({"code": key[0], "name": r["SECURITY_NAME_ABBR"], "holder": key[1],
                             "kind": r["SHARES_TYPE"], "end": end, "notice": notice, "shares": int(qty)})

    # An older register released late must not change an earlier disclosure's comparison.
    last, events = {}, []
    for item in sorted(observations, key=lambda r: (r["notice"], r["end"], r["code"], r["holder"])):
        key = item["code"], item["holder"]
        prior = last.get(key)
        if not prior or prior["end"] < item["end"]:
            last[key] = item
        if item["end"] == first:
            continue
        comparable = prior and prior["end"] < item["end"] and prior["kind"] == item["kind"]
        events.append({**item, "previous": prior["end"] if comparable else None,
                       "change": item["shares"] - prior["shares"] if comparable else None})
    return {"checked": cutoff, "baseline": first, "source": "东方财富 · 十大流通股东",
            "rows": events[::-1]}


def holdings(previous, current, periods):
    if not previous or not current:
        raise ValueError("Missing quarterly holdings")
    rows = []
    for key, (name, amount) in current.items():
        before = previous.get(key)
        delta = round(amount - before[1], 2) if before else None
        rows.append({"code": key[0], "holder": key[1], "name": name, "amount": amount, "change": delta})
    rows.sort(key=lambda r: (r["change"] is None, -abs(r["change"] or 0), -r["amount"]))
    if all(row["change"] is None for row in rows):
        raise ValueError("No comparable holdings")
    return {"date": periods[1][0].isoformat(), "previous": periods[0][0].isoformat(), "currency": "CNY",
            "missing": len(previous.keys() - current.keys()), "rows": rows}


def buybacks(records, today):
    stages = {"001": "董事会预案", "002": "股东大会通过", "003": "股东大会否决",
              "004": "实施中", "005": "停止实施", "006": "完成实施"}
    start = today - timedelta(days=29)
    selected = {}
    for row in records:
        announced = date.fromisoformat(row["UPDATEDATE"][:10])
        if not start <= announced <= today:
            continue
        amount = number(row["REPURAMOUNT"])
        if amount is None or amount <= 0:
            continue
        plan = row["REPURCODE"]
        if plan not in selected or announced.isoformat() > selected[plan]["date"]:
            selected[plan] = {"code": row["DIM_SCODE"], "name": row["SECURITYSHORTNAME"],
                              "date": announced.isoformat(), "amount": amount,
                              "stage": stages.get(row["REPURPROGRESS"], "进度未知")}
    rows = sorted(selected.values(), key=lambda row: -row["amount"])
    return {"date": today.isoformat(), "start": start.isoformat(), "scanned": len(records),
            "companies": len({r["code"] for r in rows}), "rows": rows}
