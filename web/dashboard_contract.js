(function (scope) {
  "use strict";

  var modules = [
    {
      key: "short",
      eyebrow: "SHORT TERM",
      title: "短线观察",
      href: "./shortterm_dashboard.html",
      description: "龙头低吸与情绪冰点",
      resolve: function (snapshot, analysis) {
        var signal = (snapshot.leaderDip || scope.LEADER_DIP_DATA)?.strategies?.main?.signal;
        if (!signal || signal.data_as_of !== snapshot.asOf || analysis.currentAllowed === false) {
          return {label:"待复核", tone:"pending", detail:"短线收盘数据尚未对齐"};
        }
        return {label:signal.can_open_next_day ? "窗口内" : "不开仓", tone:"watch", detail:"收盘 " + signal.data_as_of};
      },
    },
    {
      key: "short-factor",
      eyebrow: "FACTOR",
      title: "短线因子",
      href: "./shortterm_factor_preview.html",
      description: "市场状态和候选股排序",
      resolve: function (snapshot) {
        var day = snapshot.shortFactor?.data_as_of;
        return day && day === snapshot.asOf ? {label:"已更新", tone:"ready", detail:day}
          : {label:"待更新", tone:"pending", detail:day || "缺少因子快照"};
      },
    },
    {
      key: "review",
      eyebrow: "REVIEW",
      title: "每日复盘",
      href: "./market_mode.html#daily-review",
      description: "涨跌停、连板和隔日反馈",
      resolve: function (snapshot) {
        var review = snapshot.latestReview;
        return review?.data_as_of && review.data_as_of === snapshot.asOf && review.market_evidence?.complete !== false
          ? {label:"收盘复盘", tone:"ready", detail:review.data_as_of}
          : {label:"待复核", tone:"pending", detail:review?.data_as_of || "复盘未接入"};
      },
    },
    {
      key: "industry",
      eyebrow: "INDUSTRY",
      title: "行业主线",
      href: "./industry_mainline_dashboard.html",
      description: "中期资金承载与行业扩散",
      resolve: function () {
        return { label: "中期参考", tone: "watch", detail: "行业主线不等于当日短线主线" };
      },
    },
    {
      key: "etf",
      eyebrow: "ETF ROTATION",
      title: "ETF轮动",
      href: "./index.html",
      description: "工具趋势、波动、回撤与轮动",
      resolve: function (snapshot, analysis) {
        if (analysis.currentAllowed === false) {
          return { label: "暂停确认", tone: "pending", detail: "核心行情日期未统一，先补齐最新数据" };
        }
        var etf = snapshot.etf || {};
        if (etf.mode === "attack") {
          return { label: "可研究", tone: "ready", detail: "策略强度偏进攻，仍需检查回撤与基准" };
        }
        return { label: "防守观察", tone: "watch", detail: "保持独立配置，不等同于股票热点" };
      },
    },
  ];

  scope.DASHBOARD_CONTRACT = {
    version: "dashboard-contract-v2",
    modules: modules,
    statusFor: function (module, snapshot, analysis) {
      return module.resolve(snapshot || {}, analysis || {});
    },
  };
})(typeof window !== "undefined" ? window : globalThis);
