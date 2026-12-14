(function () {
  "use strict";

  var items = [
    { key: "market", label: "行情模式", href: "./market_mode.html?v=holdings-v2" },
    { key: "etf", label: "ETF轮动", href: "./index.html" },
    { key: "industry", label: "行业主线", href: "./industry_mainline_dashboard.html" },
    { key: "short", label: "短线观察", href: "./shortterm_dashboard.html" },
    { key: "short-factor", label: "短线因子", href: "./shortterm_factor_preview.html" },
    { key: "review", label: "每日复盘", href: "./market_mode.html?v=holdings-v2#daily-review" },
  ];

  function activeKey() {
    var file = (window.location.pathname.split("/").pop() || "index.html").toLowerCase();
    if ((file === "market_mode.html" || file === "market_overview.html") && window.location.hash === "#daily-review") return "review";
    if (file === "index.html" || file === "etf_rotation.html") return "etf";
    if (file === "industry_mainline_dashboard.html") return "industry";
    if (file === "shortterm_dashboard.html") return "short";
    if (file === "shortterm_factor_preview.html") return "short-factor";
    return "market";
  }

  function render() {
    var current = activeKey();
    if (document.body) {
      document.body.classList.toggle("review-view", current === "review");
      const title = document.getElementById("home-heading");
      if (title) title.textContent = current === "review" ? "每日复盘" : "行情模式";
    }
    Array.prototype.forEach.call(document.querySelectorAll(".dashboard-tabs"), function (nav) {
      nav.setAttribute("aria-label", "统一看板导航");
      nav.innerHTML = items.map(function (item) {
        var active = item.key === current;
        return '<a class="dashboard-tab' + (active ? ' active' : '') + '" href="' + item.href + '"' +
          (active ? ' aria-current="page"' : '') + '>' + item.label + '</a>';
      }).join("");
    });
  }

  if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", render);
  else render();
  window.addEventListener("hashchange", render);
})();
