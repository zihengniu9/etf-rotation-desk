window.DASHBOARD_STATUS = {
  "version": "dashboard-status-v1",
  "updated_at": "2026-12-03T12:00:18+08:00",
  "reference_date": "2026-12-02",
  "reference_rule": "以交易日历上的最新完成交易日（15:30后计入当日）为新鲜度基准；早于基准日的模块判为过期，取数不完整的复盘判为失败",
  "summary": {
    "current": 6,
    "stale": 1,
    "missing": 0,
    "error": 1
  },
  "modules": [
    {
      "key": "review",
      "title": "行情复盘",
      "href": "./market_mode.html#daily-review",
      "state": "error",
      "data_as_of": "2026-12-01",
      "coverage": "涨停板清单 12 只",
      "source": "同花顺问财 · hithink-astock-selector",
      "note": "复盘取数不完整（涨停、炸板或隔日反馈缺失），需重新采集",
      "cadence": "每个交易日收盘"
    },
    {
      "key": "short",
      "title": "短线观察",
      "href": "./shortterm_dashboard.html",
      "state": "current",
      "data_as_of": "2026-12-03",
      "coverage": "梯队 8 只 · 因子候选 16 只",
      "source": "短线 M/S/E/Q 本地生成器",
      "note": "信号日期早于复盘日期时仅作历史快照",
      "cadence": "每个交易日09:25与收盘"
    },
    {
      "key": "industry",
      "title": "行业主线",
      "href": "./industry_mainline_dashboard.html",
      "state": "current",
      "data_as_of": "2026-12-03",
      "coverage": "252 个历史日 · 22680 行",
      "source": "行业成分股行情与资金承载",
      "note": "行业主线数据已成功刷新",
      "cadence": "每个交易日收盘"
    },
    {
      "key": "etf",
      "title": "ETF轮动",
      "href": "./index.html",
      "state": "current",
      "data_as_of": "2026-12-03",
      "coverage": "排名 19 只 · 实时报价 225 只",
      "source": "ETF策略池与行情报价",
      "note": "策略首选与热榜保持双口径",
      "cadence": "交易时段与收盘"
    },
    {
      "key": "trend",
      "title": "趋势因子",
      "href": "./trend_engine.html",
      "state": "stale",
      "data_as_of": "2026-12-01",
      "coverage": "历史股票 3032 只 · 信号 2616 个",
      "source": "同花顺问财 · hithink-astock-selector · 36个历史时点",
      "note": "全主板趋势赚钱效应",
      "cadence": "每个交易日收盘"
    },
    {
      "key": "growth",
      "title": "成长因子",
      "href": "./growth_factor.html",
      "state": "current",
      "data_as_of": "2026-12-02",
      "coverage": "主板 1856 只 · 有效 1594 只",
      "source": "同花顺问财财务查询 + 同花顺问财 news-search 历史资讯",
      "note": "财务截面每日更新；历史资讯证据按已采集覆盖",
      "cadence": "每日收盘；早盘自动补更"
    },
    {
      "key": "dividend",
      "title": "红利因子",
      "href": "./dividend_factor.html",
      "state": "current",
      "data_as_of": "2026-12-02",
      "coverage": "匹配 5033 只 · 有效 632 只",
      "source": "同花顺问财 · hithink-astock-selector",
      "note": "当前截面已更新；PandaAI 历史回测待参数确认",
      "cadence": "每日收盘；早盘自动补更"
    },
    {
      "key": "news",
      "title": "消息面",
      "href": "./market_mode.html#news-panel",
      "state": "current",
      "data_as_of": "2026-12-03",
      "coverage": "相关快讯 1486 条 · 源 3/3",
      "source": "财联社 / 东方财富 / 新浪财经 7×24",
      "note": "重大利空：美国财政部：自8月25日（财长贝森特宣布启动“经济弃儿行动”的次日）以来，伊朗没有再向任何船只装载石油。数十年来，伊朗石…",
      "cadence": "早盘09:28、盘中、收盘后"
    }
  ]
};
