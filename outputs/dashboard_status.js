window.DASHBOARD_STATUS = {
  "version": "dashboard-status-v2",
  "updated_at": "2026-12-31T16:07:13+08:00",
  "reference_date": "2026-12-31",
  "calendar_notice": "2027 年暂按国务院假期及周末排期，待交易所公告核对",
  "reference_rule": "北京时间15:30切换收盘日，竞价、行情与披露数据分别核对",
  "summary": {
    "current": 1,
    "stale": 3,
    "missing": 0,
    "error": 2
  },
  "modules": [
    {
      "key": "home",
      "title": "行情模式",
      "href": "./market_mode.html",
      "state": "error",
      "data_as_of": "2026-12-31",
      "updated_at": "2026-12-31 16:05:18",
      "expected_date": "2026-12-31",
      "coverage": "资金数据 2026-12-30",
      "cadence": "早盘、盘中与盘后；持仓按披露日",
      "note": "待更新：ETF净流入、行业估值"
    },
    {
      "key": "etf",
      "title": "ETF 轮动",
      "href": "./index.html",
      "state": "current",
      "data_as_of": "2026-12-31",
      "updated_at": "2026-12-31 16:07:12",
      "expected_date": "2026-12-31",
      "coverage": "排名 48 只",
      "cadence": "盘中每半小时、收盘后",
      "note": "盘中每半小时、收盘后"
    },
    {
      "key": "industry",
      "title": "行业主线",
      "href": "./industry_mainline_dashboard.html",
      "state": "stale",
      "data_as_of": "2026-12-30",
      "updated_at": "2026-12-30 17:15:19",
      "expected_date": "2026-12-31",
      "coverage": "行情 22680 行 · 热榜 100 只",
      "cadence": "盘中每半小时、收盘后",
      "note": "尚未更新到 2026-12-31"
    },
    {
      "key": "leader",
      "title": "短线观察",
      "href": "./shortterm_dashboard.html",
      "state": "stale",
      "data_as_of": "2026-12-30",
      "updated_at": "2026-12-30 17:38:28",
      "expected_date": "2026-12-31",
      "coverage": "AKShare · 3010/3055 只",
      "cadence": "GitHub 收盘后独立采集",
      "note": "尚未更新到 2026-12-31"
    },
    {
      "key": "short",
      "title": "短线因子",
      "href": "./shortterm_factor_preview.html",
      "state": "error",
      "data_as_of": "2026-12-31",
      "updated_at": "2026-12-31 16:04:13",
      "expected_date": "2026-12-31",
      "coverage": "竞价 · 候选 8 只",
      "cadence": "09:28 采集竞价、收盘后重算",
      "note": "缺少盘后因子，竞价数据不能替代"
    },
    {
      "key": "review",
      "title": "每日复盘",
      "href": "./market_mode.html#daily-review",
      "state": "stale",
      "data_as_of": "2026-12-30",
      "updated_at": "2026-12-30 17:15:18",
      "expected_date": "2026-12-31",
      "coverage": "涨停清单 12 只",
      "cadence": "交易日 16:20 起收盘复盘",
      "note": "尚未更新到 2026-12-31"
    }
  ]
};
