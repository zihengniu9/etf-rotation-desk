const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const vm = require("node:vm");

const root = path.join(__dirname, "..");
const html = fs.readFileSync(path.join(root, "web/market_mode.html"), "utf8");
function source(name, next) {
  return html.slice(html.indexOf(`      function ${name}(`), html.indexOf(`      function ${next}(`));
}
const data = name => JSON.parse(fs.readFileSync(path.join(root, `outputs/${name}.json`), "utf8").replace(/^\uFEFF/, ""));
const signal = {date: "2026-09-08", score: 81};
const review = {data_as_of: "2026-09-11", market: {limit_up: 40, limit_down: 0, failed_rate: 0.2, max_boards: 4}, previous_limit_up_feedback: {avg_return: 1, positive_ratio: 0.5}};
const factor = {data_as_of: "2026-09-11", market: {score: 69.1}};
const industry = {data_as_of: "2026-09-11", rows: []};
const health = {modules: ["short", "industry", "etf"].map(key => ({key, state: "current", data_as_of: "2026-09-11"}))};
const context = vm.createContext({
  window: {}, FALLBACK: {}, state: {},
  num: (value, fallback = 0) => Number.isFinite(Number(value)) ? Number(value) : fallback,
  clamp: (value, min, max) => Math.min(max, Math.max(min, value)),
  $: () => ({classList: {add() {}, remove() {}}}),
  render: snapshot => { context.rendered = snapshot; },
});
vm.runInContext(source("buildShortView", "formatGeneratedAt"), context);
vm.runInContext(fs.readFileSync(path.join(root, "web/trading_calendar.js"), "utf8"), context);
const {completedDay} = context.window.TRADING_CALENDAR;
for (const [time, expected] of [
  ["2026-10-01T04:00Z", "2026-09-30"],
  ["2026-10-08T07:29Z", "2026-09-30"],
  ["2026-10-08T07:30Z", "2026-10-08"],
  ["2026-10-11T12:00Z", "2026-10-09"],
  ["2027-01-04T08:00Z", "2027-01-04"],
  ["2027-02-14T08:00Z", "2027-02-04"],
  ["2028-01-04T08:00Z", ""],
]) assert.equal(completedDay(Date.parse(time)), expected, time);
vm.runInContext(source("nextTradingDay", "shanghaiNow"), context);
context.shanghaiNow = () => "2026-09-11 16:00";
vm.runInContext(source("themeKey", "buildShortView"), context);
vm.runInContext(source("analyze", "renderList"), context);
vm.runInContext(source("healthModules", "render"), context);
vm.runInContext(source("loadLocal", "hydrateFileFallback"), context);
vm.runInContext(html.slice(html.indexOf("      function hydrateFileFallback("), html.indexOf('      $("refresh").addEventListener')), context);

function freshness(short, dates = {}) {
  return context.dataFreshness({asOf: "2026-09-11", dataDates: {short: short.data_as_of, industry: industry.data_as_of, etf: "2026-09-11", ...dates}, dashboardStatus: health});
}
const close = context.buildShortView(signal, review, factor);
assert.equal(close.basis, "close");
assert.equal(close.data_as_of, review.data_as_of);
assert.equal(close.score, 69.1);
assert.equal(close.auctionPoints, null, "Close data must not stand in for auction evidence");
assert.equal(freshness(close).blocked, false);
for (const [now, blocked] of [["2026-09-13 23:59",false],["2026-09-14 09:34",false],["2026-09-14 09:35",true],["2026-09-15 12:00",true]]) {
  context.shanghaiNow = () => now;
  assert.equal(freshness(close).blocked, blocked, now);
}
context.shanghaiNow = () => "2026-09-11 16:00";
assert.ok(context.dataFreshness({asOf:"2027-12-31"}).timeIssue.includes("日历"));
assert.ok(context.dataFreshness({asOf:"2026-09-14"}).timeIssue.includes("晚于"));
const oldAuction = context.buildShortView(signal, null, factor);
assert.equal(oldAuction.basis, "auction");
assert.equal(freshness(oldAuction).blocked, true, "Stale auction remains blocked without newer review");
const currentAuction = context.buildShortView({...signal, date: review.data_as_of}, review, factor);
assert.equal(currentAuction.basis, "close", "A same-day close must supersede the morning auction");
assert.equal(freshness(currentAuction).blocked, false);
assert.equal(context.buildShortView({...signal, date: "2026-09-14"}, review, factor).basis, "auction");
assert.equal(freshness(close, {industry: "2026-09-10"}).blocked, true);
const staleTwice = context.dataFreshness({asOf: "2026-09-11", dataDates: {short: "2026-09-11", industry: "2026-09-10", etf: "2026-09-11"}, dashboardStatus: {modules: [{key: "industry", state: "stale", data_as_of: "2026-09-10"}]}});
assert.deepEqual(Array.from(staleTwice.stale), ["industry 2026-09-10"], "The snapshot and status list must not duplicate a stale module");
assert.equal(freshness(close, {etf: ""}).missing[0], "etf");
assert.equal(freshness(context.buildShortView(null, null, null)).blocked, true);
// 生态数据早于信号日期、或任一模块更新失败时，不阻断但必须标为“需复核”。
const lagged = context.buildShortView({...signal, date: "2026-09-11", base_date: "2026-09-10"}, null, factor);
assert.equal(lagged.ecoDate, "2026-09-10");
const laggedFresh = context.dataFreshness({asOf: "2026-09-11", short: lagged, dataDates: {short: lagged.data_as_of, industry: "2026-09-11", etf: "2026-09-11"}, dashboardStatus: health});
assert.equal(laggedFresh.blocked, false);
assert.ok(laggedFresh.degraded.some(item => item.includes("09-10")), "Lagged eco data must be flagged");
context.shanghaiNow = () => "2026-09-11 09:40";
const morning = context.dataFreshness({asOf: "2026-09-11", short: lagged, dataDates: {
  short: lagged.data_as_of, industry: "2026-09-11", etf: "2026-09-11"}, dashboardStatus: health});
assert.deepEqual([...morning.degraded], [], "Yesterday's close is current during the morning auction cycle");
context.shanghaiNow = () => "2026-09-11 16:00";
const failedReview = context.dataFreshness({asOf: "2026-09-11", short: close, dataDates: {short: close.data_as_of, industry: "2026-09-11", etf: "2026-09-11"}, dashboardStatus: {modules: health.modules.concat([{key: "review", title: "行情复盘", state: "error", data_as_of: "2026-09-11"}])}});
assert.equal(failedReview.blocked, false);
assert.equal(failedReview.degraded.length, 1, "A failed module must be reported as degraded");
assert.equal(freshness(close).degraded.length, 0, "Clean data must not be flagged");
assert.equal(context.ecoLabel(lagged, "涨/跌停"), "涨/跌停 · 09-10 收盘");
assert.equal(context.ecoLabel(close, "炸板率"), "炸板率");
const incompleteWithoutManifest = context.dataFreshness({asOf: "2026-09-11", short: close, dataDates: {short: "2026-09-11", industry: "2026-09-11", etf: "2026-09-11"}, latestReview: {market_evidence: {complete: false}}});
assert.ok(incompleteWithoutManifest.degraded.includes("行情复盘取数不完整"), "An explicit review failure needs a warning even without a manifest");
const falselyCurrentReview = context.dataFreshness({asOf: "2026-09-11", short: close, dataDates: {short: "2026-09-11", industry: "2026-09-11", etf: "2026-09-11"}, latestReview: {market_evidence: {complete: false}}, dashboardStatus: {modules: health.modules.concat([{key: "review", title: "行情复盘", state: "current"}])}});
assert.deepEqual(Array.from(falselyCurrentReview.degraded), ["行情复盘更新失败"], "Review evidence must override an optimistic status manifest without duplicate warnings");
const base = {short: close, industry: {name: "a", share: 1, breadth: 1, ratio: 0.5}, etf: {mode: "defense", pickTheme: "a", hotTheme: "a", pickScore: 0.99}};
const retired = ["growth", "dividend", "trend"].map(key => ({key, state:"error"}));
const active = context.healthModules({dashboardStatus:{modules:[...retired, {key:"short", state:"current"}]}});
assert.deepEqual(Array.from(active, row=>row.key), ["short"]);
assert.equal(context.analyze(base).mode, "defense", "Highest relative score cannot bypass a module's entry conditions");
const risky = context.buildShortView(signal, {...review, market: {...review.market, limit_down: 21}}, {...factor, market: {score: 90}});
assert.equal(risky.allowResearch, false);
assert.equal(context.analyze({...base, short: risky}).mode, "defense");
assert.equal(context.analyze({...base, short: risky, etf: {...base.etf, mode: "attack"}}).mode, "etf", "Short-term weakness must not override independent ETF rules");
const incomplete = context.buildShortView(signal, {...review, market: {...review.market, failed_rate: null}}, factor);
assert.equal(incomplete.score, null);
assert.equal(incomplete.available, false);
assert.equal(incomplete.allowResearch, false);
context.window.TrendEngine = {analyze: () => ({score: 100, historyAvailable: true, status: "blocked", blockers: ["breadth"]})};
assert.equal(context.analyze(base).mode, "defense", "A high trend score cannot bypass its breadth gate");
delete context.window.TrendEngine;

async function load(values) {
  context.fetchJson = file => Promise.resolve(values[path.basename(file, ".json")]);
  context.fetchCsv = () => Promise.resolve([]);
  await context.loadLocal();
  assert.ok(context.rendered);
  return context.rendered;
}
(async () => {
  const files = {shortterm_signal: signal, latest_market_review: review, shortterm_factor_preview: factor, industry_flow_latest: industry, dashboard_status: health};
  const live = await load(files);
  assert.equal(live.dataDates.short, "2026-09-11");
  assert.equal(context.dataFreshness(live).blocked, false);
  // 复盘滞后（或取数失败）时，基准日取更新更快的核心模块，不能把它们反判为过期。
  const reviewBehind = await load({...files, shortterm_signal: {...signal, date: "2026-09-11"}, latest_market_review: {...review, data_as_of: "2026-09-10"}, shortterm_factor_preview: {...factor, data_as_of: "2026-09-10"}});
  assert.equal(reviewBehind.asOf, "2026-09-11", "Reference date must follow the newest core module");
  assert.equal(reviewBehind.short.basis, "auction");
  assert.equal(context.dataFreshness(reviewBehind).blocked, false, "A lagging review must not pause fresher core modules");
  const industryBehind = await load({...files, industry_flow_latest: {...industry, data_as_of: "2026-09-10"}});
  assert.deepEqual(Array.from(context.dataFreshness(industryBehind).stale), ["industry 2026-09-10"], "Only modules older than the reference are stale");
  const one=context.loadLocal(), two=context.loadLocal();
  assert.equal(one,two,"Concurrent refreshes should share one request batch");
  await one;
  context.state.source="live";
  const beforeFailure=context.rendered;
  context.fetchJson=()=>Promise.reject(new Error("offline"));
  await context.loadLocal();
  assert.equal(context.rendered,beforeFailure,"Network errors must preserve the last successful snapshot");
  assert.equal(context.state.refreshInFlight,null);
  context.state.source=undefined;
  Object.assign(context.window, {SHORT_SIGNAL: signal, LATEST_MARKET_REVIEW: review, SHORT_FACTOR_PREVIEW: factor, INDUSTRY_FLOW: industry, DASHBOARD_STATUS: health});
  context.hydrateFileFallback();
  assert.equal(context.FALLBACK.dataDates.short, live.dataDates.short);
  assert.equal(context.dataFreshness(context.FALLBACK).blocked, false);
  context.window.DASHBOARD_STATUS = null;
  context.hydrateFileFallback();
  assert.equal(context.FALLBACK.dataDates.etf, "", "Missing dates must not be filled with the reference date");
  const missing = await load({...files, dashboard_status: null});
  assert.equal(context.dataFreshness(missing).blocked, true);

  const actual = Object.fromEntries(Object.keys(files).map(key => [key, data(key)]));
  const actualSnapshot = await load(actual);
  assert.equal(actualSnapshot.dataDates.short, actualSnapshot.short.data_as_of);
  console.log("Actual snapshot:", actualSnapshot.asOf, actualSnapshot.short.basis, context.dataFreshness(actualSnapshot));
  console.log("market freshness tests passed");
})().catch(error => { console.error(error); process.exitCode = 1; });
