window.DASHBOARD_STATUS = {
  "version": "dashboard-status-v2",
  "updated_at": "2026-12-18T14:51:55+08:00",
  "reference_date": "2026-12-17",
  "calendar_notice": "2027 年暂按国务院假期及周末排期，待交易所公告核对",
  "reference_rule": "北京时间15:30切换收盘日，竞价、行情与披露数据分别核对",
  "summary": {
    "current": 6,
    "stale": 0,
    "missing": 0,
    "error": 0
  },
  "modules": [
    {
      "key": "home",
      "title": "行情模式",
      "href": "./market_mode.html",
      "state": "current",
      "data_as_of": "2026-12-18",
      "updated_at": "2026-12-18 14:51:21",
      "expected_date": "2026-12-18",
      "coverage": "资金数据 2026-12-17",
      "cadence": "早盘、盘中与盘后；持仓按披露日",
      "note": "早盘、盘中与盘后；持仓按披露日"
    },
    {
      "key": "etf",
      "title": "ETF 轮动",
      "href": "./index.html",
      "state": "current",
      "data_as_of": "2026-12-18",
      "updated_at": "2026-12-18 14:51:55",
      "expected_date": "2026-12-18",
      "coverage": "排名 96 只",
      "cadence": "盘中每半小时、收盘后",
      "note": "盘中每半小时、收盘后"
    },
    {
      "key": "industry",
      "title": "行业主线",
      "href": "./industry_mainline_dashboard.html",
      "state": "current",
      "data_as_of": "2026-12-18",
      "updated_at": "2026-12-18 14:49:02",
      "expected_date": "2026-12-18",
      "coverage": "行情 22679 行 · 热榜 100 只",
      "cadence": "盘中每半小时、收盘后",
      "note": "盘中每半小时、收盘后"
    },
    {
      "key": "leader",
      "title": "短线观察",
      "href": "./shortterm_dashboard.html",
      "state": "current",
      "data_as_of": "2026-12-17",
      "updated_at": "2026-12-17 23:45:03",
      "expected_date": "2026-12-17",
      "coverage": "AKShare · 3052/3054 只",
      "cadence": "GitHub 收盘后独立采集",
      "note": "GitHub 收盘后独立采集"
    },
    {
      "key": "short",
      "title": "短线因子",
      "href": "./shortterm_factor_preview.html",
      "state": "current",
      "data_as_of": "2026-12-18",
      "updated_at": "2026-12-18 14:49:01",
      "expected_date": "2026-12-18",
      "coverage": "竞价 · 候选 16 只",
      "cadence": "09:28 采集竞价、收盘后重算",
      "note": "09:28 采集竞价、收盘后重算"
    },
    {
      "key": "review",
      "title": "每日复盘",
      "href": "./market_mode.html#daily-review",
      "state": "current",
      "data_as_of": "2026-12-17",
      "updated_at": "2026-12-17 16:21:27",
      "expected_date": "2026-12-17",
      "coverage": "涨停清单 12 只",
      "cadence": "交易日 16:20 起收盘复盘",
      "note": "交易日 16:20 起收盘复盘"
    }
  ]
};
