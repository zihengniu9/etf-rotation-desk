(() => {
  "use strict";
  const byId = id => document.getElementById(id);
  const esc = s => String(s ?? "").replace(/[&<>"']/g, c => ({
    "&":"&amp;", "<":"&lt;", ">":"&gt;", '"':"&quot;", "'":"&#39;"
  })[c]);
  const fmt = (value, decimals = 0) => value == null ? "—" : value.toLocaleString("zh-CN", {
    minimumFractionDigits: decimals, maximumFractionDigits: decimals
  });
  const sign = n => n > 0 ? "+" : n < 0 ? "−" : "";
  const tone = n => n > 0 ? "mw-up" : n < 0 ? "mw-down" : "";
  function units(n) {
    if (n == null) return "—";
    const a = Math.abs(n);
    return (n < 0 ? "−" : "") + (a >= 1e8 ? fmt(a / 1e8, 2) + "亿" : a >= 1e4 ? fmt(a / 1e4, 2) + "万" : fmt(a, 2));
  }
  function link(url, title) {
    return /^https?:\/\//i.test(url) ? `<a href="${esc(url)}" target="_blank" rel="noopener noreferrer">${esc(title)}</a>` : esc(title);
  }
  const note = text => `<p class="mw-note">${text}</p>`;
  const warning = text => `<span class="mw-warning">${text}</span>`;
  const today = () => new Date(Date.now() + 8 * 3600000).toISOString().slice(0,10);
  const stamp = (item, stale = false) => !item?.date ? warning("未接入") :
    esc(item.date) + (item.error ? warning(" · 更新失败，保留上次数据") : stale ? warning(" · 待更新") : "");
  const topics = ["货币政策", "外围形势", "国内政策", "宏观数据"];
  function readSnapshot(payload) {
    const {holding_values, ...snapshot} = payload;
    // A previous monetary snapshot is safe only when it identifies its currency.
    for (const key of ["social", "huijin", "gold"]) {
      const item = (holding_values || payload)[key];
      snapshot[key] = item?.currency === (key === "gold" ? "USD" : "CNY") ? item : null;
    }
    return snapshot;
  }
  let data = readSnapshot(window.MARKET_WATCH || {}), news = window.NEWS_SIGNAL, asOf = "";
  let allFunds = false, tab = "alerts", filter = "", sort = "", query = "", limit = 8;
  let refreshFailed = false, renderedMarket = "", renderedNews = "";
  const curveKey = feed => [feed.vix,(feed.holding_values || feed).gold].map(item =>
    [item?.date,item?.value,item?.change,item?.error,item?.history?.length,item?.history?.[0]?.[0]].join(":")
  ).join("|");
  const estimateKey = feed => ["social","huijin"].map(key => {
    const {daily,register,history} = (feed.holding_values || feed)[key] || {};
    return [history?.length,history?.filter(row=>row[1]!=null).length,daily?.date,daily?.error,
      daily?.history?.length,daily?.history?.at(-1)?.[1],register?.checked,
      register?.error,register?.trail_error,register?.rows?.length,register?.rows?.[0]?.notice,
      register?.rows?.[0]?.trail?.length].join(":");
  }).join("|");

  function drawFlows() {
    const snap = data.flows;
    const expanded = new Set(Array.from(byId("watch-flows").querySelectorAll("details[open] summary b"), el => el.textContent));
    const rows = (snap?.rows || []).filter(r => allFunds || r.thematic).slice(0,5);
    byId("watch-flows").innerHTML = `
      <div class="mw-row"><h3>ETF 主力净流入</h3>
        <div class="mw-options" role="group" aria-label="ETF 范围">
          <button data-scope="theme" aria-pressed="${!allFunds}">题材</button>
          <button data-scope="all" aria-pressed="${allFunds}">全部</button>
        </div>
      </div>
      ${note(stamp(snap, snap?.date < asOf) + (snap?.rows ? ` · 问财 · ${allFunds ? "全部有效" : "主题、行业及策略"} ${fmt(allFunds ? snap.valid : snap.thematic_count)} 只` : ""))}
      ${rows.map((r,i) => `<details class="mw-flow"${expanded.has(r.theme) ? " open" : ""}>
        <summary>
          <span class="mw-rank">${i+1}</span><b>${esc(r.theme)}</b><small>${r.funds.length} 只</small>
          <span class="mw-track"><i style="width:${100*r.net/rows[0].net}%"></i></span>
          <strong class="mw-up">+${units(r.net)}</strong>
        </summary>
        <div class="mw-funds">${r.funds.map(f => `<div class="mw-row">
          <span>${esc(f.code)}　${esc(f.name)}</span>
          <b class="${tone(f.net)}">${f.net > 0 ? "+" : ""}${units(f.net)}</b>
        </div>`).join("")}</div>
      </details>`).join("")}
      ${snap?.rows && !rows.length ? note("没有净额大于零的分组") : ""}
      ${snap?.rows ? note(`扫描 ${fmt(snap.scanned)} 只，净额有效 ${fmt(snap.valid)} 只。按问财标签归组${allFunds ? "，无标签按跟踪指数或基金名" : ""}，流入流出相抵后取正值前五。`) : ""}
    `;
  }

  const timeWindows = new Map();
  const positionView = new Map();
  const registerMonths = new Map();
  const registerFilters = new Map();

  function curve(item, title, source, unit, color, institution = "") {
    const history = item?.history || [];
    const points = history.filter(row => Number.isFinite(row[1]));
    const daily = !!institution && positionView.get(institution) === "daily";
    const quarterly = !!institution && !daily, gold = unit === "亿美元";
    const windowKey = title + (daily ? "-daily" : "");
    const display = n => n == null ? "—" : fmt(unit === "点" ? n : n / 1e8, 2);
    const box = document.createElement("section");
    box.className = "mw-curve";
    box.style.setProperty("--series",color);
    const stale = daily ? item?.date < asOf :
      !quarterly && (Date.parse(today())-Date.parse(item?.date))/86400000 > (gold ? 7 : 4);
    const label = institution ? "" : `<div class="mw-row"><h3>${title}</h3><small>${source}</small></div>`;
    if (points.length < 2 || (!daily && !Number.isFinite(history.at(-1)?.[1]))) {
      const only = daily && history.at(-1);
      const price = Number.isFinite(only?.[1]) ? `<div class="mw-price"><strong>${display(only[1])} ${unit}</strong></div>` : "";
      box.innerHTML = label + price + note(stamp(item,stale) + (item?.date ? " · 历史样本不足" : ""));
      return box;
    }
    const end = history.length - 1;
    const times = history.map(r => Date.parse(r[0]));
    const x = i => 100 * (times[i] - times[0]) / (times[end] - times[0]);
    const options = quarterly ? [[4,"1年"],[8,"2年"],[12,"3年"],[20,"5年"],[40,"10年"]] :
      daily ? [[5,"5日"],[10,"10日"],[20,"20日"],[0,"全部"]] :
      gold ? [[6,"半年"],[12,"1年"],[24,"2年"],[36,"3年"],[60,"5年"],[120,"10年"]] :
      [[3,"3个月"],[6,"半年"],[12,"1年"],[24,"2年"],[60,"5年"],[120,"10年"]];
    const defaultPeriod = options.at(-1)[0];
    const values = points.map(row => row[1]);
    const low = Math.min(...values), high = Math.max(...values);
    const y = value => high === low ? 50 : 90 - (value-low) / (high-low) * 80;
    const latest = history.at(-1)[1], prev = history.at(-2)[1];
    const switched = daily && history.at(-1)[3] !== history.at(-2)[3];
    const change = !switched && Number.isFinite(prev) && Number.isFinite(latest) ? latest - prev : null;
    const unpriced = daily ? item.unpriced || [] : [];
    const gap = unpriced.length === 1 ? esc(unpriced[0].name || unpriced[0].code) +
      (unpriced[0].halted ? "停牌" : "缺收盘价") : "收盘价不全";
    const delta = latest == null ? gap : switched ? "持仓基准变更" :
      change == null ? "上期缺失" : change === 0 ? "持平" :
      sign(change)+display(Math.abs(change))+" "+unit;
    const path = (data, px, py) => data.map((row,i) => row[1] == null ? "" :
      `${data[i-1]?.[1] == null || (daily && row[3] !== data[i-1][3]) ? "M" : "L"}${px(i)},${py(row[1])}`).join(" ");
    const missing = history.length - points.length;
    const basis = d => d.slice(0,4)+"Q"+Math.ceil(Number(d.slice(5,7))/3);
    const dailyCaption = !daily ? "" : latest == null ?
      ` · ${basis(item.basis)} 持仓 · 有效 ${history.at(-1)[2]}/${Object.keys(item.shares || {}).length} 家` :
      ` · 按 ${basis(item.basis)} 持仓估算${change != null ? " · 较前收盘" : ""}`;
    const caption = daily ? dailyCaption + (item.excluded ? warning(" · 剔除未拆分 "+item.excluded+" 笔") : "") :
      quarterly ? " · 季末市值 · 较上季末" : unit === "点" ? " · 较前收盘" : " · 较上次公布";
    box.innerHTML = label + `
      <div class="mw-price"><strong>${latest == null ? "暂无估值" : `${display(latest)} <span>${unit}</span>`}</strong><b class="${latest == null ? "mw-warning" : tone(change)}">${delta}</b></div>
      ${note(stamp(item, stale) + caption + (missing && (latest != null || missing > 1) ? warning(` · 缺 ${missing} ${daily?"日":"季"}`) : ""))}
      <div class="mw-period" role="group" aria-label="${title}时间范围">
        ${options.map(([v,t])=>`<button type="button" data-period="${v}">${t}</button>`).join("")}
      </div>
      <div class="mw-graph">
        <div class="mw-scale"><span></span><span></span><span></span></div>
        <div class="mw-plot" role="slider" aria-label="${title}历史" tabindex="0" aria-valuemin="1">
          <svg viewBox="0 0 100 100" preserveAspectRatio="none" aria-hidden="true">
            <path d="M0 10 H100 M0 50 H100 M0 90 H100" stroke="var(--line)" stroke-dasharray="3 3" vector-effect="non-scaling-stroke"/>
            <path class="mw-area" fill="currentColor" opacity=".06"/>
            <path class="mw-line" fill="none" stroke="currentColor" stroke-width="2" stroke-linejoin="round" vector-effect="non-scaling-stroke"/>
          </svg><div class="mw-dots"></div><span class="mw-marker"></span>
        </div>
        <div class="mw-axis"></div>
      </div>
      <div class="mw-reading"><time></time><strong></strong><span></span></div>
      <div class="mw-timeline">
        <svg viewBox="0 0 100 100" preserveAspectRatio="none" aria-hidden="true">
          <path d="${path(history,x,y)}" stroke="currentColor" stroke-width="1.2" fill="none" vector-effect="non-scaling-stroke"/>
        </svg>
        <div class="mw-window"></div>
        <span class="mw-grip" role="slider" tabindex="0" aria-label="${title}起始日期"></span>
        <span class="mw-grip" role="slider" tabindex="0" aria-label="${title}结束日期"></span>
      </div>
      <div class="mw-extent"><span></span><b></b></div>`;
    const find = selector => box.querySelector(selector);
    const plot = find(".mw-plot"), marker = find(".mw-marker"), timeline = find(".mw-timeline");
    const grips = timeline.querySelectorAll(".mw-grip");
    const presets = box.querySelectorAll("[data-period]");
    let first = 0, last = end, active = end, px, py, period = 0;

    function selectPoint(i) {
      active = i;
      const [day, value, count] = history[i];
      const amount = value == null ? "该期缺数" : display(value)+" "+unit;
      const coverage = daily ? basis(history[i][3])+" · "+fmt(count)+" 家" : quarterly && count != null ? fmt(count)+" 家" : "";
      find(".mw-reading time").textContent = day;
      find(".mw-reading strong").textContent = amount;
      find(".mw-reading span").textContent = coverage;
      marker.style.left = px(i)+"%";
      marker.classList.toggle("is-missing",value == null);
      if (value != null) marker.style.setProperty("--dot-y",py(value)+"%");
      plot.setAttribute("aria-valuenow",i+1);
      plot.setAttribute("aria-valuetext",[day,amount,coverage].filter(Boolean).join(" · "));
    }
    function draw() {
      const rows = history.slice(first,last+1);
      const local = rows.map(row=>row[1]).filter(Number.isFinite);
      const lo = Math.min(...local), hi = Math.max(...local);
      const span = times[last]-times[first];
      px = i => 100*(times[i]-times[first])/span;
      py = v => hi === lo ? 50 : 90 - 80*(v-lo)/(hi-lo);
      find(".mw-scale span").textContent = local.length ? display(hi) : "—";
      find(".mw-scale span:nth-child(2)").textContent = local.length && hi!==lo ? display((hi+lo)/2) : "";
      find(".mw-scale span:last-child").textContent = local.length && hi!==lo ? display(lo) : "";
      const sameBasis = !daily || rows[0][3] === rows.at(-1)[3];
      const line = path(rows,i=>px(i+first),py);
      find(".mw-line").setAttribute("d",line);
      find(".mw-area").setAttribute("d",sameBasis && local.length === rows.length ? line+" L100,100 L0,100 Z" : "");
      find(".mw-dots").classList.toggle("mw-dense", quarterly && rows.length > 24);
      find(".mw-dots").innerHTML = quarterly || rows.length < 24 ? rows.map(([day,v],i) =>
        v == null ? "" : `<i style="left:${px(i+first)}%;top:${py(v)}%"></i>`).join("") : "";
      const tick = day => quarterly ? day.slice(2,4)+"Q"+Math.ceil(Number(day.slice(5,7))/3) :
        span > 300*86400000 ? day.slice(2,7).replace("-","/") : day.slice(5);
      const ticks = Math.min(rows.length, plot.clientWidth < 240 ? 3 : 4);
      find(".mw-axis").innerHTML = Array.from({length:ticks},(_,i)=>{
        const day = quarterly || daily ? rows[Math.round(i*(rows.length-1)/(ticks-1))][0] :
          new Date(times[first]+span*i/(ticks-1)).toISOString().slice(0,10);
        return `<span>${tick(day)}</span>`;
      }).join("");
      find(".mw-window").style.left=x(first)+"%";
      find(".mw-window").style.right=(100-x(last))+"%";
      find(".mw-extent span").textContent = rows[0][0]+" 至 "+rows.at(-1)[0];
      const changePct = rows[0][1] && rows.at(-1)[1] != null ? (rows.at(-1)[1]/rows[0][1]-1)*100 : null;
      const stat = find(".mw-extent b");
      stat.className = tone(changePct);
      if (!sameBasis) stat.className = "";
      stat.textContent = !sameBasis ? "跨期不比较" : changePct == null ? "区间缺数" : "区间 "+sign(changePct)+fmt(Math.abs(changePct),2)+"%";
      [first,last].forEach((idx,i)=>{
        grips[i].style.left=x(idx)+"%";
        grips[i].setAttribute("aria-valuemin",i ? first+2 : 1);
        grips[i].setAttribute("aria-valuemax",i ? end+1 : last);
        grips[i].setAttribute("aria-valuenow",idx+1);
        grips[i].setAttribute("aria-valuetext",history[idx][0]);
      });
      presets.forEach(btn=>btn.setAttribute("aria-pressed",Number(btn.dataset.period)===period));
      plot.setAttribute("aria-valuemin",first+1);
      plot.setAttribute("aria-valuemax",last+1);
      selectPoint(last);
      timeWindows.set(windowKey,{period,first,last,date:item.date});
    }
    function preset(value) {
      period=value;
      last=end;
      const from = new Date(times[end]);
      const day = from.getUTCDate();
      from.setUTCMonth(from.getUTCMonth()-value,1);
      const endOfMonth = new Date(Date.UTC(from.getUTCFullYear(),from.getUTCMonth()+1,0));
      from.setUTCDate(Math.min(day,endOfMonth.getUTCDate()));
      if (daily || quarterly) first=value ? Math.max(0,end-value+1) : 0;
      else first=Math.min(end-1,times.findIndex(t=>t>=from.getTime()));
      draw();
    }
    function nearest(event,el,start,finish) {
      const rect=el.getBoundingClientRect();
      const target=times[start]+(event.clientX-rect.left)/rect.width*(times[finish]-times[start]);
      let index=start;
      for(let i=start+1;i<=finish;i++) if(Math.abs(times[i]-target)<Math.abs(times[index]-target)) index=i;
      return index;
    }
    function step(event,index,min,max) {
      const next = {Home:min,End:max,ArrowLeft:index-1,ArrowRight:index+1,ArrowUp:index+1,ArrowDown:index-1}[event.key];
      if (!Number.isFinite(next)) return index;
      event.preventDefault();
      return Math.max(min, Math.min(next,max));
    }
    plot.addEventListener("pointerdown", e=>selectPoint(nearest(e,plot,first,last)));
    plot.addEventListener("pointermove", e=>selectPoint(nearest(e,plot,first,last)));
    plot.addEventListener("pointerleave", e=>{
      if(e.pointerType==="mouse" && document.activeElement!==plot) selectPoint(last);
    });
    plot.addEventListener("keydown",e=>selectPoint(step(e,active,first,last)));
    presets.forEach(btn=>btn.addEventListener("click",()=>preset(Number(btn.dataset.period))));
    function move(which,idx) {
      if(which===0) first=Math.max(0,Math.min(last-1,idx));
      else last=Math.min(end,Math.max(first+1,idx));
      period=first===0 && last===end && (daily || quarterly) ? (daily ? 0 : defaultPeriod) : null;
      draw();
    }
    grips.forEach((grip,i)=>grip.addEventListener("keydown",e=>{
      const idx=i?last:first;
      const next=step(e,idx,i?first+1:0,i?end:last-1);
      if(idx!==next) move(i,next);
    }));
    let drag;
    timeline.addEventListener("pointerdown",e=>{
      const idx=nearest(e,timeline,0,end);
      const handle=Array.from(grips).indexOf(e.target);
      const which=handle>=0 ? handle : idx>first && idx<last ? 2 : idx<=first ? 0 : 1;
      drag={which,idx,first,last};
      timeline.setPointerCapture(e.pointerId);
      if(which!==2 && handle<0) move(which,idx);
    });
    timeline.addEventListener("pointermove",e=>{
      if(!drag || !timeline.hasPointerCapture(e.pointerId)) return;
      const idx=nearest(e,timeline,0,end);
      if(drag.which!==2) return move(drag.which,idx);
      const shift=Math.max(-drag.first,Math.min(end-drag.last,idx-drag.idx));
      first=drag.first+shift;
      last=drag.last+shift;
      period=null;
      draw();
    });
    timeline.addEventListener("lostpointercapture",()=>{drag=null;});
    const saved=timeWindows.get(windowKey);
    if(saved && saved.period == null && saved.date===item.date && saved.last<=end) {
      period=null;
      first=saved.first; last=saved.last; draw();
    } else preset(saved?.period ?? defaultPeriod);
    return box;
  }

  // Follow the comparison chain up to this filing, never a later register for the same stock.
  function registerSeries(rows) {
    const chains = new Map();
    const result = new Map();
    for (const row of [...rows].reverse()) {
      const key = [row.code,row.holder,row.kind].join("|");
      const prior = chains.get(key);
      const points = row.change == null ? [] : prior?.at(-1).date === row.previous ?
        prior.slice() : [{date:row.previous,shares:row.shares-row.change}];
      points.push({date:row.end,shares:row.shares});
      if (!prior || prior.at(-1).date < row.end) chains.set(key,points);
      const earlier = (row.trail || []).map(([date,shares])=>({date,shares}));
      result.set(row,earlier.concat(points));
    }
    return result;
  }

  function registerLine(points, change) {
    if (points.length < 2) return '<small class="mw-single">单期记录</small>';
    const first = Date.parse(points[0].date), span = Date.parse(points.at(-1).date)-first;
    const values = points.map(p=>p.shares);
    const low = Math.min(...values), high = Math.max(...values);
    const center = (low+high)/2;
    // Scale each series independently, with a floor so small changes stay small.
    const range = Math.max(high-low,values[0]*0.1,1);
    const radius = points.length > 12 ? 1.5 : points.length > 6 ? 2.4 : 3.5;
    const coords = points.map(p=>[
      5+110*(Date.parse(p.date)-first)/span,
      17-22*(p.shares-center)/range
    ]);
    const label = points.map(p=>esc(p.date)+" · "+fmt(p.shares)+" 股").join("，");
    return `<svg class="mw-spark ${tone(change)}" viewBox="0 0 120 34" role="img" aria-label="${label}">
      <title>${label}</title>
      <polyline points="${coords.map(p=>p.join(",")).join(" ")}" fill="none" stroke="currentColor" stroke-width="1.8" stroke-dasharray="4 3"/>
      ${coords.map(([x,y])=>`<circle cx="${x}" cy="${y}" r="${radius}" fill="currentColor"/>`).join("")}
    </svg>`;
  }

  function registerPanel(box, key, filing) {
    const report = filing?.register;
    if (!report?.rows || report.baseline !== filing.date) {
      box.innerHTML = note(warning("持股名册未接入"));
      return;
    }
    const status = report.error ? warning(" · 查询失败，保留上次记录") :
      report.checked < asOf ? warning(" · 待更新") : "";
    const range = report.trail_error ? warning(" · 早期记录未接入") :
      report.rows.some(r=>r.trail?.length) ? " · 近10年名册折线" : "";
    const checked = note(`核对至 ${esc(report.checked)} · 基准 ${esc(report.baseline)}${range}${status}`);
    if (!report.rows.length) {
      box.innerHTML = checked + `<div class="mw-no-register">
        <strong>暂无新披露</strong>${note("上次季报后未查到新名册，期间买卖未知。")}
        <dl><dt>最近报告期</dt><dd>${esc(filing.date)}</dd>
        <dt>披露公司</dt><dd>${fmt(new Set(filing.rows.map(r=>r.code)).size)} 家</dd>
        <dt>持股记录</dt><dd>${fmt(filing.rows.length)} 条</dd></dl>
        <button type="button" data-tab="${key}">查看季度明细</button></div>`;
      box.querySelector("[data-tab]").onclick = () => byId("watch-tabs").scrollIntoView({block:"center"});
      return;
    }
    const months = [...new Set([report.checked.slice(0,7), ...report.rows.map(r=>r.notice.slice(0,7))])];
    const saved = registerMonths.get(key);
    const month = saved === "" || months.includes(saved) ? saved : months[0];
    const rows = report.rows.filter(r=>r.notice.startsWith(month));
    const changed = rows.filter(r=>r.change !== null && r.change !== 0);
    const all = registerFilters.get(key) ?? !changed.length;
    const counts = [rows.filter(r=>r.change>0).length, rows.filter(r=>r.change<0).length,
      rows.filter(r=>r.change===0).length, rows.filter(r=>r.change==null).length];
    const visible = all ? rows : changed;
    const series = registerSeries(report.rows);
    const record = r => {
      const delta = r.change == null ? "不可比" : !r.change ? "持平" :
        sign(r.change)+fmt(Math.abs(r.change))+" 股";
      const holder = r.holder.replace(/^.*?社保基金/,"社保");
      const points = series.get(r);
      return `<details class="mw-record"><summary>
        <span><b>${esc(r.name)}</b><small>${esc(holder)}</small></span>
        ${registerLine(points,r.change)}
        <span><b class="${tone(r.change)}">${delta}</b><small>${esc(r.notice.slice(5))} 公告</small></span>
      </summary><div>${esc(r.code)} · ${esc(r.holder)} · ${esc(r.kind)}<br>
        ${r.previous ? "" : "本期无可比名册<br>"}
        ${points.slice().reverse().map(p=>`名册日 ${esc(p.date)} · ${fmt(p.shares)} 股`).join("<br>")}<br>
        公告日：${esc(r.notice)} · ${link("https://data.eastmoney.com/gdfx/stock/"+encodeURIComponent(r.code)+".html","股东资料")}</div></details>`;
    };
    box.innerHTML = checked + `<div class="mw-row mw-register-controls">
      <select aria-label="公告月份">${[...months,""].map(m=>`<option value="${esc(m)}"${month===m?" selected":""}>${esc(m || "全部月份")}</option>`).join("")}</select>
      <div class="mw-options"><button type="button" data-scope-records="changes" aria-pressed="${!all}">有变化 ${changed.length}</button>
        <button type="button" data-scope-records="all" aria-pressed="${all}">全部 ${rows.length}</button></div></div>
      <div class="mw-breakdown">${["增加","减少","持平","不可比"].map((name,i)=>
        `<span>${name} <b class="${["mw-up","mw-down"][i]||""}">${counts[i]}</b></span>`).join("")}</div>
      <div class="mw-records">${visible.map(record).join("") || note(rows.length?"未见可比持股数量变化":"当月未见新披露，买卖未知。")}</div>`;
    const refreshPanel = selector => {
      registerPanel(box,key,filing);
      box.querySelector(selector).focus({preventScroll:true});
    };
    box.querySelector("select").onchange = e => {
      registerMonths.set(key,e.target.value);
      registerFilters.delete(key);
      refreshPanel("select");
    };
    box.querySelectorAll("[data-scope-records]").forEach(btn => btn.onclick = () => {
      registerFilters.set(key,btn.dataset.scopeRecords==="all");
      refreshPanel('[data-scope-records][aria-pressed="true"]');
    });
  }

  function holdingCurve(key, title, color) {
    const filing = data[key];
    const estimate = filing?.daily?.currency === "CNY" ? filing.daily : null;
    const view = positionView.get(key) || "filing";
    const box = curve(view === "filing" ? filing : estimate, title, "", "亿元", color, key);
    box.dataset.institution = key;
    box.insertAdjacentHTML("afterbegin",`<div class="mw-row"><h3>${title}</h3>
      <div class="mw-options mw-frequency" role="group" aria-label="${title}口径">
        ${[["filing","季报"],["daily","日估值"]].map(([id,name])=>
          `<button type="button" aria-pressed="${view===id}" data-view="${id}">${name}</button>`).join("")}
      </div></div>`);
    box.addEventListener("click", event => {
      const button = event.target.closest("[data-view]");
      if (!button || button.dataset.view === view) return;
      positionView.set(key,button.dataset.view);
      const next = holdingCurve(key,title,color);
      box.replaceWith(next);
      next.querySelector('[data-view][aria-pressed="true"]').focus({preventScroll:true});
    });
    return box;
  }

  function registers() {
    const band = document.createElement("div");
    band.className = "mw-registers";
    for (const [key,title] of [["social","社保基金"],["huijin","中央汇金"]]) {
      const section = document.createElement("section");
      section.dataset.institution = key;
      section.innerHTML = `<h3>${title}持股披露</h3><div></div>`;
      registerPanel(section.lastElementChild,key,data[key]);
      band.append(section);
    }
    return band;
  }

  function drawGlobal() {
    const { vix, fed, lpr } = data;
    const usDay = new Intl.DateTimeFormat("sv-SE", {timeZone:"America/New_York"}).format(new Date());
    const next = fed?.meetings?.find(day => day >= usDay);
    const meeting = (day, item) => day ? esc(day) + (item.error ? warning(" · 待核对") : "") : warning("待更新");
    byId("watch-global").innerHTML =
      `<div class="mw-calendar"><h3>利率日程</h3>
        <div class="mw-row">${link("https://www.chinamoney.com.cn/chinese/bklpr/", "中国 LPR 报价 · 预计 09:00")}<b>${meeting(lpr?.scheduled >= today() && lpr.scheduled, lpr)}</b></div>
        <div class="mw-row">${link("https://www.federalreserve.gov/monetarypolicy/fomccalendars.htm","美联储议息会议结束 · 美东")}<b>${meeting(next, fed)}</b></div>
      </div>`;
    byId("watch-global").prepend(curve(vix, "美股恐慌指数 VIX",
      link("https://www.cboe.com/tradable-products/vix/vix-historical-data","Cboe 收盘"),"点","#3469cc"));
    byId("watch-holdings").replaceChildren(
      holdingCurve("social", "社保基金市值", "#c82835"),
      holdingCurve("huijin", "中央汇金市值", "#137a80"),
      curve(data.gold, "SPDR 黄金持仓总值", link("https://datacenter.jin10.com/reportType/dc_etf_gold","金十 · 披露日"), "亿美元", "#a96d08"),
      registers()
    );
    byId("watch-holdings").insertAdjacentHTML("beforeend",note(
      "持股披露来自"+link("https://data.eastmoney.com/gdfx/holdingDetail.html","东方财富十大流通股东")+"，按公告月归组。虚线连接同一主体的名册记录，股数差不等于当日买卖；未上榜不代表清仓。"+
      "日估值按已披露 A 股股数和问财不复权收盘价计算，季报市值含合并披露的 A/H 股。"));
  }

  function alerts() {
    return (news?.macro_alerts || []).filter(row => {
      const age = Date.now() - Date.parse(row.published_at);
      return age >= 0 && age <= 86400000;
    });
  }

  function drawTabs() {
    const count = key => data[key]?.rows?.length;
    const position = key => {
      if (!count(key)) return "未接入";
      const rows = data[key].rows;
      const up = rows.filter(r => r.change > 0).length, down = rows.filter(r => r.change < 0).length;
      return up || down ? `市值升 ${up} · 降 ${down}` : `持平 ${rows.filter(r=>r.change === 0).length} 笔`;
    };
    const recent = news?.status === "ok" && news.macro_alerts;
    const expired = Date.now() - Date.parse(news?.generated_at) > 86400000;
    const tabs = [
      ["alerts","大事提醒",!recent ? "未接入" : expired ? "已过期" : `近 24h · ${alerts().length} 条`],
      ["social","社保基金",position("social")], ["huijin","中央汇金",position("huijin")],
      ["buybacks","公司回购",data.buybacks?.rows ? `${fmt(data.buybacks.companies)} 家实付` : "未接入"],
      ["valuation","行业估值",count("valuation") ? `${count("valuation")} 个行业` : "未接入"]
    ];
    byId("watch-tabs").innerHTML = tabs.map(([key,label,meta]) =>
      `<button data-tab="${key}" aria-pressed="${key===tab}" aria-controls="watch-detail">${label}<small>${meta}${data[key]?.error?" · 待更新":""}</small></button>`).join("");
  }

  function select(id, title, options, current) {
    return `<select id="mw-${id}" aria-label="${title}">${options.map(([key,text]) =>
      `<option value="${key}" ${current === key ? "selected" : ""}>${text}</option>`).join("")}</select>`;
  }

  function drawDetail() {
    const detail = byId("watch-detail"), snap = data[tab];
    let desc, tools = "";
    if (tab === "alerts") {
      desc = news?.status === "ok" && news.macro_alerts ?
        `快讯截至 ${esc(news.generated_at.slice(0,16).replace("T"," "))} · 北京时间${Date.now()-Date.parse(news.generated_at)>86400000? warning(" · 已过期"):""}` :
        warning("大事快讯未接入");
      tools = select("filter","事件类别",[["","全部事件"],...topics.map(t=>[t,t])],filter);
    } else if (!snap?.rows) {
      detail.innerHTML = note(warning("数据未接入，暂不展示明细"));
      return;
    } else {
      const valuation = tab === "valuation", repurchase = tab === "buybacks";
      desc = stamp(snap,(valuation || repurchase) && snap.date < asOf);
      if (valuation) {
        desc += ` · 问财沪深 A 股 ${fmt(snap.scanned)} 只，${fmt(snap.valid)} 只按同花顺二级行业分组。PE（TTM）、PB 分别取正值算术平均。`;
        tools = select("sort","估值排序",[["pe","PE 从低到高"],["-pe","PE 从高到低"],["pb","PB 从低到高"],["-pb","PB 从高到低"]],sort);
      } else if (repurchase) {
        desc += ` · ${link("https://data.eastmoney.com/gphg/hglist.html","东方财富")} · 近 30 天公告 ${snap.scanned} 个方案，${snap.rows.length} 个已有实付。金额为方案累计，非区间新增。`;
        tools = select("sort","回购排序",[["amount","实付金额优先"],["date","最近公告优先"]],sort);
      } else {
        desc += ` 对比 ${esc(snap.previous)} · 东方财富 · 十大流通股东 · ${snap.rows.length} 笔（人民币）。市值变化仅比较两期均披露的持仓，上期另有 ${snap.missing} 笔本期未见，不推断清仓。`;
        tools = select("filter","市值变动",[["","全部持仓"],["up","市值增加"],["down","市值减少"],["flat","持平"],["new","上期未见"]],filter);
      }
      const hint = valuation ? "搜索行业" : "公司或代码";
      tools = `<input id="mw-query" type="search" aria-label="${hint}" placeholder="${hint}" value="${esc(query)}">` + tools;
    }
    detail.innerHTML = `<div class="mw-tools">${note(desc)}<div>${tools}</div></div><div id="mw-result"></div>`;
    drawRows();
  }

  function drawRows() {
    const result = byId("mw-result");
    let rows, content;
    if (tab === "alerts") {
      rows = alerts().filter(r => !filter || r.topic === filter);
      if (!filter) {
        // Interleave categories so a burst of headlines on one release cannot crowd out policy.
        const groups = topics.map(t => rows.filter(r => r.topic === t));
        rows = Array.from({length:4}, (_, i) => groups.map(g => g[i]).filter(Boolean)).flat();
      }
      content = `<ul class="mw-news">${rows.slice(0,limit).map(r => `<li>
        <div><b>${esc(r.topic)}</b>${esc(r.published_at.slice(5,16).replace("T"," "))} · ${esc(r.source)}</div>
        ${link(r.url,r.title)}</li>`).join("")}</ul>`;
    } else {
      rows = data[tab].rows.filter(r => (r.sector || r.name + r.code).toLowerCase().includes(query.trim().toLowerCase()));
      let headings, cells;
      if (tab === "valuation") {
        const key = sort.replace("-", "") || "pe", dir = sort.startsWith("-") ? -1 : 1;
        rows.sort((a,b) => a[key] == null ? Number(b[key] != null) : b[key] == null ? -1 : dir*(a[key]-b[key]));
        headings = ["行业","股票数","平均 PE","平均 PB"];
        cells = r => [esc(r.sector), r.count, ...["pe","pb"].map(k=>`${fmt(r[k],2)}<small>${r[k+"_n"]} 只有效</small>`)];
      } else if (tab === "buybacks") {
        if (sort === "date") rows.sort((a,b) => b.date.localeCompare(a.date));
        headings = ["公司","公告日","进度","累计实付"];
        cells = r => [`${esc(r.name)}<small>${esc(r.code)}</small>`,esc(r.date.slice(5)),esc(r.stage),units(r.amount)];
      } else {
        if (filter) rows = rows.filter(r => (r.change == null ? "new" : r.change > 0 ? "up" : r.change < 0 ? "down" : "flat") === filter);
        headings = ["公司","机构","持仓市值","较上季末"];
        cells = r => [`${esc(r.name)}<small>${esc(r.code)}</small>`,esc(r.holder),
            `${units(r.amount)}<small class="mw-inline-holder">${esc(r.holder)}</small>`,
            r.change == null ? "上期未见" : `<b class="${tone(r.change)}">${r.change > 0 ? "+" : ""}${r.change ? units(r.change) : "持平"}</b>`];
      }
      content = `<table class="${tab === "social" || tab === "huijin" ? "mw-positions" : ""}"><thead><tr>${headings.map(h=>`<th scope="col">${h}</th>`).join("")}</tr></thead>
        <tbody>${rows.slice(0,limit).map(r=>`<tr>${cells(r).map(c=>`<td>${c}</td>`).join("")}</tr>`).join("")}</tbody></table>`;
    }
    result.innerHTML = rows.length ? content : note(tab === "alerts" ? "暂无符合条件的近期快讯" : "暂无匹配记录");
    if (rows.length > limit || limit > 8) {
      result.insertAdjacentHTML("beforeend",`<div class="mw-more">
        ${rows.length > limit ? `<button data-more="next">查看更多（${limit} / ${rows.length}）</button>` : ""}
        ${limit > 8 ? '<button data-more="less">收起</button>' : ""}
      </div>`);
    }
  }

  byId("market-watch").addEventListener("click", event => {
    const button = event.target.closest("button");
    if (!button) return;
    const {scope,tab:key,more} = button.dataset;
    if (scope) {
      allFunds = scope === "all";
      drawFlows();
      document.querySelector(`[data-scope="${scope}"]`).focus({preventScroll:true});
    } else if (key) {
      tab = key;
      filter = query = sort = "";
      limit = 8;
      drawTabs();
      drawDetail();
      byId("watch-tabs").querySelector('[aria-pressed="true"]').focus({preventScroll:true});
    } else if (more) {
      limit = more === "less" ? 8 : limit + 25;
      drawRows();
      if (more === "less") byId("watch-tabs").scrollIntoView({block:"center"});
    }
  });
  byId("watch-detail").addEventListener("input", ({target}) => {
    if (target.id === "mw-query") query = target.value;
    if (target.id === "mw-filter") filter = target.value;
    if (target.id === "mw-sort") sort = target.value;
    limit = 8;
    drawRows();
  });

  function render(feed, day) {
    news = feed || window.NEWS_SIGNAL;
    asOf = window.TRADING_CALENDAR?.completedDay() || day;
    if (location.protocol === "file:" && window.MARKET_WATCH?.generated_at >= (data.generated_at || "")) {
      data = readSnapshot(window.MARKET_WATCH);
    }
    const failed = Object.values(data).filter(m => m?.error).length;
    byId("watch-status").textContent = refreshFailed ? "联网刷新失败 · 保留快照" :
      !data.generated_at ? "未找到资金快照" : failed ? `${failed} 项更新失败` :
        "采集 " + data.generated_at.slice(0,16).replace("T"," ");
    const marketKey = [data.generated_at,asOf,today(),curveKey(data),estimateKey(data)].join("|");
    const newsKey = [news?.generated_at,news?.status,Date.now() - Date.parse(news?.generated_at) > 86400000].join("|");
    const marketChanged = marketKey !== renderedMarket;
    if (marketChanged) {
      drawFlows();
      drawGlobal();
    }
    if (marketChanged || renderedNews !== newsKey) {
      const search = byId("mw-query");
      const selection = search && document.activeElement === search ? [search.selectionStart,search.selectionEnd] : null;
      drawTabs();
      if (marketChanged || tab === "alerts") drawDetail();
      if (selection && byId("mw-query")) {
        byId("mw-query").focus({preventScroll:true});
        byId("mw-query").setSelectionRange(...selection);
      }
    }
    renderedMarket = marketKey;
    renderedNews = newsKey;
  }

  async function refresh() {
    try {
      const res = await fetch("../outputs/market_watch.json?ts=" + Date.now(), {cache:"no-store"});
      if (!res.ok) throw new Error("Unavailable");
      const next = await res.json();
      if (!next.generated_at || next.generated_at < (data.generated_at || "")) throw new Error("Older snapshot");
      if ((next.vix?.date || "") < (data.vix?.date || "")) next.vix = data.vix;
      if (!refreshFailed && next.generated_at === data.generated_at && curveKey(next) === curveKey(data) && estimateKey(next) === estimateKey(data)) return;
      data = readSnapshot(next);
      refreshFailed = false;
    } catch {
      refreshFailed = true;
    }
    render(news,asOf);
  }
  window.MarketWatch = {render,refresh};
})();
