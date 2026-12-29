window.DASHBOARD_STATUS = {
  "version": "dashboard-status-v2",
  "updated_at": "2026-12-29T16:32:47+08:00",
  "reference_date": "2026-12-29",
  "calendar_notice": "2027 年暂按国务院假期及周末排期，待交易所公告核对",
  "reference_rule": "北京时间15:30切换收盘日，竞价、行情与披露数据分别核对",
  "summary": {
    "current": 5,
    "stale": 1,
    "missing": 0,
    "error": 0
  },
  "modules": [
    {
      "key": "home",
      "title": "行情模式",
      "href": "./market_mode.html",
      "state": "current",
      "data_as_of": "2026-12-29",
      "updated_at": "2026-12-29 16:31:23",
      "expected_date": "2026-12-29",
      "coverage": "资金数据 2026-12-29",
      "cadence": "早盘、盘中与盘后；持仓按披露日",
      "note": "早盘、盘中与盘后；持仓按披露日"
    },
    {
      "key": "etf",
      "title": "ETF 轮动",
      "href": "./index.html",
      "state": "current",
      "data_as_of": "2026-12-29",
      "updated_at": "2026-12-29 16:32:47",
      "expected_date": "2026-12-29",
      "coverage": "排名 24 只",
      "cadence": "盘中每半小时、收盘后",
      "note": "盘中每半小时、收盘后"
    },
    {
      "key": "industry",
      "title": "行业主线",
      "href": "./industry_mainline_dashboard.html",
      "state": "current",
      "data_as_of": "2026-12-29",
      "updated_at": "2026-12-29 16:29:51",
      "expected_date": "2026-12-29",
      "coverage": "行情 22680 行 · 热榜 100 只",
      "cadence": "盘中每半小时、收盘后",
      "note": "盘中每半小时、收盘后"
    },
    {
      "key": "leader",
      "title": "短线观察",
      "href": "./shortterm_dashboard.html",
      "state": "stale",
      "data_as_of": "2026-12-28",
      "updated_at": "2026-12-28 17:34:23",
      "expected_date": "2026-12-29",
      "coverage": "AKShare · 2963/3054 只",
      "cadence": "GitHub 收盘后独立采集",
      "note": "尚未更新到 2026-12-29"
    },
    {
      "key": "short",
      "title": "短线因子",
      "href": "./shortterm_factor_preview.html",
      "state": "current",
      "data_as_of": "2026-12-29",
      "updated_at": "2026-12-29 16:30:43",
      "expected_date": "2026-12-29",
      "coverage": "盘后 · 候选 40 只",
      "cadence": "09:28 采集竞价、收盘后重算",
      "note": "09:28 采集竞价、收盘后重算"
    },
    {
      "key": "review",
      "title": "每日复盘",
      "href": "./market_mode.html#daily-review",
      "state": "current",
      "data_as_of": "2026-12-29",
      "updated_at": "2026-12-29 16:29:50",
      "expected_date": "2026-12-29",
      "coverage": "涨停清单 12 只",
      "cadence": "交易日 16:20 起收盘复盘",
      "note": "交易日 16:20 起收盘复盘"
    }
  ]
};
