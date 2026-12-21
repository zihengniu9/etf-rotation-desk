from __future__ import annotations

import argparse
import csv
import json
import re
from datetime import date, datetime, time, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo


RUN_TZ = ZoneInfo("Asia/Hong_Kong")
OUTPUTS = Path("outputs")
CLOSE_DATA_READY = time(15, 30)

# 沪深北交易所公布的工作日休市日（周末默认休市）。每年 12 月交易所公布次年安排后补充，
# 并同步更新 web/trading_calendar.js（tests/test_dashboard_status.py 会校验两边一致）。
MARKET_HOLIDAYS = frozenset({
    # 2026：元旦 1/1-1/3，春节 2/15-2/23，清明 4/4-4/6，劳动节 5/1-5/5，
    # 端午 6/19-6/21，中秋 9/25-9/27，国庆 10/1-10/7。
    "2026-01-01", "2026-01-02",
    "2026-02-16", "2026-02-17", "2026-02-18", "2026-02-19", "2026-02-20", "2026-02-23",
    "2026-04-06",
    "2026-05-01", "2026-05-04", "2026-05-05",
    "2026-06-19",
    "2026-09-25",
    "2026-10-01", "2026-10-02", "2026-10-05", "2026-10-06", "2026-10-07",
    # Provisional weekdays: 国办发明电〔2026〕10号. Reconcile with SSE/SZSE notices.
    "2027-01-01", "2027-02-05", "2027-02-08", "2027-02-09", "2027-02-10",
    "2027-02-11", "2027-02-12", "2027-04-05", "2027-05-03", "2027-05-04",
    "2027-05-05", "2027-06-09", "2027-09-15", "2027-10-01", "2027-10-04",
    "2027-10-05", "2027-10-06", "2027-10-07",
})
PROVISIONAL_YEARS = {2027}


def is_trading_day(value: date) -> bool:
    return value.weekday() < 5 and value.isoformat() not in MARKET_HOLIDAYS


def collection_day_status(value: date) -> str:
    covered_years = {int(day[:4]) for day in MARKET_HOLIDAYS}
    if value.year not in covered_years:
        raise ValueError(f"Trading calendar does not cover {value.year}; update the exchange calendar before collection")
    return "trading" if is_trading_day(value) else "closed"


def latest_completed_trading_day(now: datetime) -> date:
    """Latest trading day whose close data should already exist at ``now``."""
    now = now.replace(tzinfo=RUN_TZ) if now.tzinfo is None else now.astimezone(RUN_TZ)
    candidate = now.date()
    if not is_trading_day(candidate) or now.time() < CLOSE_DATA_READY:
        candidate -= timedelta(days=1)
    while not is_trading_day(candidate):
        candidate -= timedelta(days=1)
    return candidate


def review_is_complete(review: dict) -> bool:
    """A review explicitly marked incomplete must not be published as current."""
    evidence = review.get("market_evidence")
    return not (isinstance(evidence, dict) and evidence.get("complete") is False)


def news_file_state(news: dict, now: datetime) -> str:
    if not news:
        return "missing"
    if news.get("status") != "ok":
        return "error"
    try:
        generated = datetime.fromisoformat(str(news.get("generated_at") or ""))
        if generated.tzinfo is None or generated > now + timedelta(minutes=5):
            return "error"
    except ValueError:
        return "error"
    return "stale" if now - generated > timedelta(hours=24) else "current"


def load_json(name: str, directory: Path | None = None) -> dict:
    path = (directory or OUTPUTS) / name
    if not path.exists():
        return {}
    try:
        data = json.loads(path.read_text(encoding="utf-8-sig"))
        return data if isinstance(data, dict) else {}
    except (OSError, json.JSONDecodeError):
        return {}


def load_csv_first(name: str, directory: Path | None = None) -> dict[str, str]:
    path = (directory or OUTPUTS) / name
    if not path.exists():
        return {}
    try:
        with path.open("r", encoding="utf-8-sig", newline="") as handle:
            return next(csv.DictReader(handle), {})
    except OSError:
        return {}


def write_global_snapshot(name: str, payload: dict, global_name: str) -> None:
    if not payload:
        return
    serialized = json.dumps(payload, ensure_ascii=False, separators=(",", ":"))
    (OUTPUTS / name).write_text(f"window.{global_name} = {serialized};\n", encoding="utf-8")


def write_local_industry(flow: dict, status: dict) -> None:
    # Browsers deny file:// JSON fetches. Keep the full history local, never in the Pages bundle.
    if not flow.get("rows") or not flow.get("data_as_of"):
        return
    snapshot = {"flow": flow, "status": status, "roles": load_json("industry_stock_roles.json")}
    serialized = json.dumps(snapshot, ensure_ascii=False, separators=(",", ":"), allow_nan=False)
    target = OUTPUTS / "industry_local_data.js"
    temp = target.with_suffix(".tmp")
    temp.write_text(f"window.INDUSTRY_LOCAL = {serialized};\n", encoding="utf-8")
    temp.replace(target)


def build_latest_industry_snapshot(payload: dict) -> dict:
    if not payload:
        return {}
    data_as_of = iso_date(payload.get("data_as_of"))
    rows = [
        row for row in (payload.get("rows") or [])
        if iso_date(row.get("date")) == data_as_of
    ]
    return {
        "updated_at": payload.get("updated_at"),
        "data_as_of": data_as_of,
        "history_days": payload.get("history_days"),
        "rows": rows,
    }


def iso_date(value: object) -> str | None:
    match = re.search(r"(20[0-9]{2})[-/]?([01][0-9])[-/]?([0-3][0-9])", str(value or ""))
    return "-".join(match.groups()) if match else None


def file_state(
    data_date: str | None,
    reference_date: str | None,
    *,
    exists: bool,
    source_status: str = "",
    max_lag_days: int = 0,
) -> str:
    if not exists or not data_date:
        return "missing"
    if source_status and source_status.lower() not in {"success", "ok"}:
        return "error"
    if reference_date and data_date < reference_date:
        lag = (datetime.fromisoformat(reference_date).date() - datetime.fromisoformat(data_date).date()).days
        if lag > max_lag_days:
            return "stale"
    return "current"


def calendar_notice(today: date) -> str:
    last_year = max(int(day[:4]) for day in MARKET_HOLIDAYS)
    if (date(last_year, 12, 31) - today).days <= 45:
        return f"交易日历仅覆盖至 {last_year} 年底，请补齐次年休市安排"
    if today.year in PROVISIONAL_YEARS or (today.month == 12 and today.year + 1 in PROVISIONAL_YEARS):
        return "2027 年暂按国务院假期及周末排期，待交易所公告核对"
    return ""


def stamp(value: str | None) -> str:
    try:
        parsed = datetime.fromisoformat(str(value))
    except ValueError:
        return ""
    if parsed.tzinfo:
        parsed = parsed.astimezone(RUN_TZ)
    return parsed.strftime("%Y-%m-%d %H:%M:%S")


def watch_gaps(watch: dict, reference: str, *, as_of: date | None = None) -> list[str]:
    gaps = []
    as_of = as_of or date.fromisoformat(reference)
    for key, label in (("flows", "ETF净流入"), ("valuation", "行业估值"), ("buybacks", "公司回购")):
        part = watch.get(key) or {}
        # Announcements can be published before the next A-share close.
        accepted = {reference, as_of.isoformat()} if key == "buybacks" else {reference}
        if (part.get("date") not in accepted or part.get("error") or not isinstance(part.get("rows"), list)
                or (key == "valuation" and not part["rows"]) or part.get("valid") == 0):
            gaps.append(label)
    values = watch.get("holding_values") or {}
    for key, label in (("social", "社保"), ("huijin", "汇金"), ("gold", "黄金"),
                       ("vix", "VIX"), ("fed", "美联储日历"), ("lpr", "LPR")):
        part = values.get(key) or watch.get(key) or {}
        try:
            age = (as_of - date.fromisoformat(str(part.get("date")))).days
        except ValueError:
            gaps.append(label)
            continue
        # Match the overseas disclosure windows in web/market_watch.js.
        if (part.get("error") or age < 0 or (key == "gold" and age > 7) or (key == "vix" and age > 4)
                or (key in ("fed", "lpr") and part["date"] < reference)):
            gaps.append(label)
        elif key in ("social", "huijin"):
            if any(p[1] is None for p in part.get("history", [])):
                gaps.append(label + "季报")
            daily = part.get("daily")
            register = part.get("register")
            if daily and (daily.get("error") or daily.get("date", "") < reference
                          or any(not p.get("halted") for p in daily.get("unpriced", []))):
                gaps.append(label + "日估值")
            if register and (register.get("error") or register.get("trail_error")
                             or register.get("checked", "") < reference):
                gaps.append(label + "名册")
    return gaps


def build_health(now: datetime, flow: dict, directory: Path | None = None) -> dict:
    today = now.date().isoformat()
    reference = latest_completed_trading_day(now).isoformat()
    trading = is_trading_day(now.date())
    auction_day = today if trading and now.time() >= time(9, 35) else reference
    quote_day = today if trading and now.time() >= time(10) else reference
    factor = load_json("shortterm_factor_preview.json", directory)
    signal = load_json("shortterm_signal.json", directory)
    review = load_json("latest_market_review.json", directory)
    leader = load_json("leader_dip.json", directory)
    news = load_json("news_signal.json", directory)
    watch = load_json("market_watch.json", directory)
    etf = load_csv_first("etf_update_status.csv", directory)
    industry = load_json("industry_update_status.json", directory)
    roles = load_json("industry_stock_roles.json", directory)
    hot = load_json("industry_stock_roles_status.json", directory)
    modules = []

    def add(key, title, href, day, updated, expected, coverage, cadence, problem="", requires_close=False):
        day = iso_date(day)
        timestamp = stamp(updated)
        state = file_state(day, expected, exists=bool(day))
        if not day:
            problem = "未取得带日期的数据"
        elif day > today or (day == today and not trading):
            state, problem = "error", "数据日期异常"
        elif problem:
            state = "error"
        elif day < expected:
            problem = f"尚未更新到 {expected}"
        elif requires_close and timestamp > stamp(now + timedelta(minutes=5)):
            state, problem = "error", "采集时间异常"
        elif requires_close and day == reference and timestamp < day + " 15:00:00":
            state, problem = "stale", "还不是收盘后的数据"
        modules.append(dict(key=key, title=title, href="./" + href, state=state, data_as_of=day,
                            updated_at=timestamp, expected_date=expected, coverage=coverage,
                            cadence=cadence, note=problem or cadence))

    gaps = watch_gaps(watch, reference, as_of=now.date())
    news_state = news_file_state(news, now)
    if news_state != "current":
        gaps.append("快讯采集失败" if news_state == "error" else "快讯缺失或过期")
    # Weekend news can be fresh without creating a new A-share session.
    home_day = news.get("generated_at") if trading else (watch.get("flows") or {}).get("date")
    add("home", "行情模式", "market_mode.html", home_day, news.get("generated_at"),
        auction_day, "资金数据 " + str((watch.get("flows") or {}).get("date") or "未接入"),
        "早盘、盘中与盘后；持仓按披露日", "待更新：" + "、".join(gaps) if gaps else "", True)

    valid_etf = str(etf.get("ranked_count", "")).isdigit() and int(etf["ranked_count"]) > 0
    add("etf", "ETF 轮动", "index.html", etf.get("data_date"), etf.get("updated_at"), quote_day,
        f"排名 {etf.get('ranked_count', '—')} 只", "盘中每半小时、收盘后",
        "" if valid_etf else "排名数据缺失", True)

    industry_day = flow.get("data_as_of")
    issue = ""
    if industry.get("status") != "success" or industry.get("data_as_of") != industry_day or not flow.get("rows"):
        issue = "行业行情缺失或日期不一致"
    elif (hot.get("status") != "success" or not hot.get("hot_rows") or not roles.get("industries")
          or not roles.get("hot_industries")
          or hot.get("data_as_of") != industry_day or roles.get("data_as_of") != industry_day):
        issue = "个股热榜或行业角色缺失、日期不一致"
    elif industry_day == reference and stamp(roles.get("updated_at")) < reference + " 15:00":
        issue = "个股热榜缺少收盘快照"
    add("industry", "行业主线", "industry_mainline_dashboard.html", industry_day, flow.get("updated_at"),
        quote_day, f"行情 {len(flow.get('rows') or [])} 行 · 热榜 {hot.get('hot_rows', 0)} 只",
        "盘中每半小时、收盘后", issue, True)

    cov = leader.get("coverage") or {}
    total, fresh = cov.get("valid_history") or 0, cov.get("updated_today") or 0
    ld_signal = ((leader.get("strategies") or {}).get("main") or {}).get("signal") or {}
    leader_ok = (leader.get("status") == "ok" and total > 0 and fresh >= total * .95
                 and cov.get("hot_ranked_on_last_day") and cov.get("data_as_of") == leader.get("data_as_of")
                 and ld_signal.get("data_as_of") == leader.get("data_as_of"))
    add("leader", "短线观察", "shortterm_dashboard.html", leader.get("data_as_of"), leader.get("generated_at"),
        reference, f"AKShare · {fresh}/{total} 只", "GitHub 收盘后独立采集",
        "" if leader_ok else "行情覆盖不足 95%、热榜缺失或信号日期不一致")

    phase = factor.get("phase")
    issue = ""
    if factor.get("status") != "ok" or not factor.get("market"):
        issue = "因子生成失败或缺少市场数据"
    elif factor.get("data_as_of") == reference:
        if phase != "close" or factor.get("factor_as_of") != reference:
            issue = "缺少盘后因子，竞价数据不能替代"
        elif not (factor.get("pool") or {}).get("trend_scanned"):
            issue = "缺少同日主板行情截面"
    elif phase != "open" or signal.get("status") != "ok" or signal.get("date") != factor.get("data_as_of"):
        issue = "竞价信号缺失或日期不一致"
    add("short", "短线因子", "shortterm_factor_preview.html", factor.get("data_as_of"), factor.get("generated_at"),
        auction_day, f"{'盘后' if phase == 'close' else '竞价'} · 候选 {len(factor.get('candidates') or [])} 只",
        "09:28 采集竞价、收盘后重算", issue)
    add("review", "每日复盘", "market_mode.html#daily-review", review.get("data_as_of"), review.get("updated_at"),
        reference, f"涨停清单 {len(review.get('leader_board') or [])} 只", "交易日 16:20 起收盘复盘",
        "" if review_is_complete(review) and review.get("market") and review.get("review") else "复盘取数不完整，需重新采集")

    return {"version": "dashboard-status-v2", "updated_at": now.isoformat(timespec="seconds"),
            "reference_date": reference, "calendar_notice": calendar_notice(now.date()),
            "reference_rule": "北京时间15:30切换收盘日，竞价、行情与披露数据分别核对",
            "summary": {s: sum(m["state"] == s for m in modules) for s in ("current", "stale", "missing", "error")},
            "modules": modules}


def close_plan(target: date) -> list[str]:
    """Decide from source files, never from the success of a previous process."""
    day = target.isoformat()
    clock = datetime.now(RUN_TZ)
    now = clock if clock.date() == target and clock.time() >= CLOSE_DATA_READY else datetime.combine(target, time.max, tzinfo=RUN_TZ)
    flow = load_json("industry_flow.json")
    health = build_health(now, flow)
    views = {m["key"]: m for m in health["modules"]}
    due = []
    for key in ("review", "industry", "etf", "short"):
        m = views[key]
        if m["state"] != "current" or m["updated_at"] < day + " 16:20":
            due.append(key)
    if ("review" in due or "industry" in due) and "short" not in due:
        due.append("short")
    news = load_json("news_signal.json")
    if news_file_state(news, now) != "current" or stamp(news.get("generated_at")) < day + " 16:20":
        due.append("news")
    watch = load_json("market_watch.json")
    if watch_gaps(watch, day) or stamp(watch.get("generated_at")) < day + " 16:20":
        due.append("watch")
    return due


def main(now: datetime | None = None) -> int:
    review = load_json("latest_market_review.json")
    short = load_json("shortterm_signal.json")
    industry_flow = load_json("industry_flow.json")
    industry = load_json("industry_update_status.json")
    now = now or datetime.now(RUN_TZ)
    now = now.replace(tzinfo=RUN_TZ) if now.tzinfo is None else now.astimezone(RUN_TZ)
    industry_latest = build_latest_industry_snapshot(industry_flow)
    payload = build_health(now, industry_flow)
    reference, counts = payload["reference_date"], payload["summary"]
    serialized = json.dumps(payload, ensure_ascii=False, indent=2)
    (OUTPUTS / "dashboard_status.json").write_text(serialized + "\n", encoding="utf-8")
    (OUTPUTS / "dashboard_status.js").write_text("window.DASHBOARD_STATUS = " + serialized + ";\n", encoding="utf-8")
    write_global_snapshot("shortterm_signal.js", short, "SHORT_SIGNAL")
    if industry_latest:
        industry_latest_serialized = json.dumps(industry_latest, ensure_ascii=False, separators=(",", ":"))
        (OUTPUTS / "industry_flow_latest.json").write_text(industry_latest_serialized + "\n", encoding="utf-8")
    write_global_snapshot("industry_flow_latest.js", industry_latest, "INDUSTRY_FLOW")
    write_local_industry(industry_flow, industry)
    write_global_snapshot("latest_market_review.js", review, "LATEST_MARKET_REVIEW")
    print(f"wrote=outputs/dashboard_status.json reference={reference} current={counts['current']} stale={counts['stale']}")
    return 0


def cli(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Build dashboard status or check the exchange trading calendar.")
    parser.add_argument("--check-trading-day", type=date.fromisoformat)
    parser.add_argument("--close-plan", type=date.fromisoformat)
    args = parser.parse_args(argv)
    if args.close_plan:
        if collection_day_status(args.close_plan) != "trading":
            parser.error("Close target is not a trading day")
        print(",".join(close_plan(args.close_plan)))
        return 0
    if args.check_trading_day is not None:
        try:
            print(collection_day_status(args.check_trading_day))
        except ValueError as error:
            parser.error(str(error))
        return 0
    return main()


if __name__ == "__main__":
    raise SystemExit(cli())
