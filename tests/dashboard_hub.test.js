const assert = require("assert");
const fs = require("fs");
const vm = require("vm");
const path = require("path");

const root = path.join(__dirname, "../web");
const market = fs.readFileSync(path.join(root, "market_mode.html"), "utf8");
const shortterm = fs.readFileSync(path.join(root, "shortterm_dashboard.html"), "utf8");
const contract = fs.readFileSync(path.join(root, "dashboard_contract.js"), "utf8");
const hubCss = fs.readFileSync(path.join(root, "dashboard_hub.css"), "utf8");
const redCss = fs.readFileSync(path.join(root, "red_theme.css"), "utf8");
const etfAlias = fs.readFileSync(path.join(root, "etf_rotation.html"), "utf8");

assert.ok(market.includes('id="strategy-hub"'));
assert.ok(market.includes('id="current-mode-desk"'));
assert.ok(market.includes('id="daily-review"'));
assert.doesNotMatch(market, /trend_engine|trend-module-section|growth_factor|dividend_factor/);
assert.ok(market.includes('.mode-fill { display:block;'));
assert.ok(market.includes('src="./dashboard_contract.js?v=20261214-six"'));
assert.ok(market.includes('href="./index.html"'));
assert.ok(market.includes('latest_market_review.json'));
assert.ok(market.includes("leader_dip.json"));
assert.ok(market.includes('dashboard_status.json'));
for (const fallback of ["shortterm_signal.js", "industry_flow_latest.js", "etf_local_data.js", "market_watch.js", "leader_dip.js"]) {
  assert.ok(market.includes(fallback), `missing file fallback: ${fallback}`);
}
assert.ok(market.includes('fetchJson("../outputs/industry_flow_latest.json")'));
assert.ok(market.includes("hydrateFileFallback();"));
assert.ok(market.includes("核心数据已对齐"));
assert.ok(market.includes('fetchJson("../outputs/latest_market_review.json")'));
assert.ok(market.includes('id="data-health-grid"'));
assert.ok(market.includes('数据覆盖与新鲜度'));
assert.ok(market.includes('复盘日期'));
assert.ok(market.includes("renderHub();"));
assert.ok(market.includes("renderCurrentDesk();"));
assert.ok(market.includes("renderDailyReview();"));
assert.ok(market.includes('id="watch-holdings"'));
assert.ok(market.includes('id="short-focus-title"'));
// 短线观察页已替换为“龙头低吸”：必须展示数据来源、股票池覆盖、信号、回测和交易明细。
const leaderDipJs = fs.readFileSync(path.join(root, "leader_dip_page.js"), "utf8");
assert.ok(shortterm.includes('src="../outputs/leader_dip.js"'), "short-term page needs the file:// data fallback");
assert.ok(shortterm.includes("leader_dip_page.js"));
for (const id of ["ld-leaders", "ld-verdict", "ld-nav", "ld-variants", "ld-sizing", "ld-effects", "ld-trades", "cov-scanned", "cov-valid", "ld-source-text"]) {
  assert.ok(shortterm.includes(`id="${id}"`), `missing leader-dip element: ${id}`);
}
for (const label of ["股票池与数据覆盖", "下一交易日信号", "回测结果", "个股历史赚钱效应与交易明细", "数据来源 AKShare · 非问财"]) {
  assert.ok(shortterm.includes(label), `missing leader-dip section: ${label}`);
}
assert.ok(leaderDipJs.includes('"leader-dip-v2"'), "page must reject data that is not the leader-dip contract");
assert.ok(leaderDipJs.includes("window.LEADER_DIP_DATA"));
assert.ok(leaderDipJs.includes("数据缺失"), "page must show an explicit data-missing state");
for (const key of ["short-factor", "review", "short", "industry", "etf"]) {
  assert.ok(contract.includes(`key: "${key}"`), `missing module contract: ${key}`);
}
assert.ok(hubCss.includes(".module-grid"));
assert.ok(hubCss.includes(".data-health-grid"));
assert.ok(hubCss.includes("@media (max-width: 620px)"));
assert.ok(redCss.includes("grid-template-columns: repeat(6, minmax(0, 1fr))"));
assert.ok(/@media \(max-width: 700px\)[\s\S]*?grid-template-columns: repeat\(3, minmax\(0, 1fr\)\)/.test(redCss));
assert.ok(redCss.includes("transform: none !important"));
assert.ok(redCss.includes("transition: color 160ms ease, background-color 160ms ease, box-shadow 160ms ease !important"));
assert.ok(redCss.includes("justify-items: stretch !important"));
assert.ok(/\.dashboard-tabs > \.dashboard-tab[\s\S]*?justify-self: stretch !important/.test(redCss));
assert.ok(redCss.includes("#bt-period-tabs"));
assert.ok(!/\.btn\.primary,[\s\S]*?\.period-tabs button\.active,[\s\S]*?\.refresh\.primary/.test(redCss));
for (const page of ["index.html", "market_mode.html", "industry_mainline_dashboard.html", "shortterm_dashboard.html", "shortterm_factor_preview.html"]) {
  const html = fs.readFileSync(path.join(root, page), "utf8");
  assert.equal((html.match(/class="dashboard-tab(?: active)?"/g)||[]).length, 6);
  assert.doesNotMatch(html, /href="\.\/(growth_factor|dividend_factor|trend_engine)\.html"/);
  assert.ok(html.includes("red_theme.css?v=20261215-live"), `stale shared theme cache key: ${page}`);
  assert.ok(html.includes('src="./dashboard_live.js?'), `missing live refresh: ${page}`);
}
assert.ok(etfAlias.includes('window.location.replace("./index.html")'));

{
  const ctx = {window: {}}; vm.createContext(ctx); vm.runInContext(contract, ctx);
  const modules = ctx.window.DASHBOARD_CONTRACT.modules;
  assert.deepEqual(Array.from(modules, m => m.key).sort(), ["etf","industry","review","short","short-factor"]);
  const review = modules.find(m=>m.key==="review");
  const date = "2026-12-14";
  assert.equal(review.resolve({asOf:date,latestReview:{data_as_of:date,market_evidence:{complete:false}}}).tone,"pending");
  assert.equal(review.resolve({asOf:date,latestReview:{data_as_of:date}}).tone,"ready");
}
{
  const nav = {};
  const location = {pathname:"/etf-rotation-desk/web/", hash:""};
  nav.setAttribute = () => {};
  let rerender;
  vm.runInNewContext(fs.readFileSync(path.join(root,"dashboard_nav.js"),"utf8"), {
    window:{location, addEventListener:(_,fn)=>{rerender=fn;}},
    document:{querySelectorAll:()=>[nav]}
  });
  assert.match(nav.innerHTML, /href="\.\/index\.html" aria-current="page"/);
  assert.equal(nav.innerHTML.match(/<a /g).length, 6);
  assert.doesNotMatch(nav.innerHTML, /趋势因子|成长因子|红利因子/);
  location.pathname += "market_mode.html";
  location.hash = "#daily-review";
  rerender();
  assert.match(nav.innerHTML, /href="\.\/market_mode\.html\?v=holdings-v2#daily-review" aria-current="page"/);
}
console.log("dashboard hub tests passed");
