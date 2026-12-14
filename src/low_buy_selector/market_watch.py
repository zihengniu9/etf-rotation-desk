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


def report_periods(today: date):
    # Wait for the regular filing deadline, not just the quarter end.
    periods = []
    for year in range(today.year - 6, today.year + 1):
        for month, end, label, due in (
            (3, 31, "一季报", date(year, 4, 30)), (6, 30, "中报", date(year, 8, 31)),
            (9, 30, "三季报", date(year, 10, 31)), (12, 31, "年报", date(year + 1, 4, 30)),
        ):
            if today > due:
                periods.append((date(year, month, end), f"{year}年{label}"))
    return periods[-20:]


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
