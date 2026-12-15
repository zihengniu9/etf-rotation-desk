(() => {
  "use strict";
  const local = location.protocol === "file:";
  const nowCN = () => new Date(Date.now() + 8 * 3600000).toISOString();
  const reduced = matchMedia("(prefers-reduced-motion: reduce)");
  const session = document.createElement("div");
  session.className = "session-line";
  session.innerHTML = '<span class="session-clock"><i></i><b></b><time></time></span><span class="session-sync"></span>';
  document.querySelector(".dashboard-tabs").after(session);
  const status = session.querySelector(".session-sync");
  const source = local ? "本地快照" : "在线快照";
  status.textContent = source;

  function clock() {
    const now = nowCN(), date = now.slice(0,10), time = now.slice(11,16);
    const cal = window.TRADING_CALENDAR;
    const label = !cal?.isCovered(date) ? "交易日待确认" : !cal.isTradingDay(date) ? "休市" :
      time < "09:15" ? "盘前" : time < "09:25" ? "集合竞价" : time < "09:30" ? "开盘前" :
      time < "11:30" ? "早盘" : time < "13:00" ? "午间休市" : time < "15:00" ? "午盘" : "已收盘";
    session.querySelector("b").textContent = label;
    session.querySelector("time").textContent = "北京 " + now.slice(11,19);
    session.classList.toggle("trading", ["早盘","午盘","集合竞价"].includes(label));
  }
  function checked(ok) {
    status.textContent = source + " · " + (ok ? nowCN().slice(11,16) + " 已检查" : "读取失败");
    status.classList.toggle("sync-error", !ok);
  }
  function watch(refresh) {
    let pending = false, last = Date.now();
    async function check() {
      if (pending || document.hidden || Date.now() - last < 15000) return;
      pending = true;
      last = Date.now();
      try { checked((await refresh()) !== false); }
      catch (e) { checked(false); console.warn("Dashboard refresh", e); }
      finally { pending = false; }
    }
    setInterval(check, 120000);
    window.addEventListener("focus", check);
    document.addEventListener("visibilitychange", check);
  }
  // file:// cannot fetch sibling JSON. Read only the generated script snapshots.
  function readLocal(file, key) {
    return new Promise((resolve,reject) => {
      const script = document.createElement("script");
      const before = window[key];
      script.src = "../outputs/" + file + ".js?ts=" + Date.now();
      script.onload = () => {
        script.remove();
        if (window[key] && before !== window[key]) resolve(window[key]);
        else reject(new Error("Invalid snapshot: " + file));
      };
      script.onerror = () => { script.remove(); reject(new Error("Unavailable: " + file)); };
      document.head.appendChild(script);
    });
  }
  async function read(file, key) {
    if (local) return readLocal(file, key);
    const r = await fetch("../outputs/" + file + ".json?ts=" + Date.now(), {cache:"no-store"});
    if (!r.ok) throw new Error(file + ": " + r.status);
    return r.json();
  }
  window.DashboardLive = {local, read, watch, checked};
  window.addEventListener("DOMContentLoaded", () => {
    clock();
    setInterval(() => { if (!document.hidden) clock(); },1000);
    document.addEventListener("visibilitychange", clock);
  });

  // Replay is deliberate; neither market signals nor polling start an animation.
  let stopConfetti;
  function playConfetti() {
      stopConfetti?.();
      const canvas = document.createElement("canvas");
      canvas.id = "confetti-layer";
      canvas.setAttribute("aria-hidden","true");
      canvas.style.cssText = "position:fixed;inset:0;width:100%;height:100%;z-index:9999;pointer-events:none";
      const scale = Math.min(devicePixelRatio,2), w = innerWidth, h = innerHeight;
      canvas.width = w*scale;
      canvas.height = h*scale;
      const ctx = canvas.getContext("2d");
      if (!ctx) return;
      document.body.appendChild(canvas);
      ctx.scale(scale,scale);
      const colors = ["#d92346","#f4ac19","#0fbaa1","#3171de","#f27652","#8966cb"];
      const particles = Array.from({length:w<600?140:320},(_,i)=>({
        side:i%2, speed: .18+Math.random()*.6, lift:.6+Math.random()*.64,
        delay:(i%4<2 ? 0 : 1.65)+Math.random()*.46, twist:6+Math.random()*12, size:7+Math.random()*7,
        color:colors[Math.floor(Math.random()*colors.length)]
      }));
      let start, animation;
      stopConfetti = () => {
        cancelAnimationFrame(animation);
        canvas.remove();
        stopConfetti = null;
      };
      function frame(now) {
        start ??= now;
        const elapsed = (now-start)/1000;
        if (elapsed>5.4 || document.hidden || (reduced.matches && elapsed>1.5)) return stopConfetti();
        ctx.clearRect(0,0,w,h);
        for (const p of particles) {
          const t=reduced.matches ? 1.1-p.delay : elapsed-p.delay;
          if (t<0) continue;
          const x=w*(p.side+(p.side?-1:1)*p.speed*(1-Math.exp(-t*1.45)))+Math.sin(t*p.twist)*12;
          const y=h*(.82-p.lift*(1-Math.exp(-t*3))+.125*t*t);
          ctx.save();
          ctx.translate(x,y);
          ctx.rotate(p.twist*t/2);
          ctx.globalAlpha=Math.min(1,5.4-elapsed);
          ctx.fillStyle=p.color;
          ctx.fillRect(-p.size/2,-3,p.size,6*Math.cos(p.twist*t));
          ctx.restore();
        }
        animation=requestAnimationFrame(frame);
      }
      animation=requestAnimationFrame(frame);
  }
  function replayLink() {
    if (location.hash !== "#confetti" || reduced.matches) return;
    if (document.hidden) {
      document.addEventListener("visibilitychange", replayLink, {once:true});
    } else {
      playConfetti();
    }
  }
  window.addEventListener("DOMContentLoaded", () => {
    document.getElementById("play-confetti")?.addEventListener("click",playConfetti);
  });
  window.addEventListener("load",replayLink,{once:true});
  window.addEventListener("hashchange",replayLink);
  window.addEventListener("keydown", e => { if (e.key === "Escape") stopConfetti?.(); });
})();
