"use strict";

const TZ = "Asia/Ho_Chi_Minh";
const STATUS = { a: "", d: "⚠️ Bỏ ngỏ", i: "🚑 Chấn thương", s: "🟥 Treo giò", u: "❌ Không có mặt", n: "❌ Không đủ điều kiện" };
const PAGE = 40;

const state = { players: [], brief: null, history: {}, pos: "", search: "", maxPrice: 0, sort: "xp_h",
  onlyFit: true, shown: PAGE, fdrMode: "fdr_attack" };

const $ = (s) => document.querySelector(s);
const money = (c) => `£${(c / 10).toFixed(1)}m`;
const esc = (s) => String(s ?? "").replace(/[&<>"]/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" }[c]));
const fdrClass = (v) => `f${Math.min(5, Math.max(1, Math.round(v)))}`;
const fmtTime = (iso) => new Intl.DateTimeFormat("vi-VN", { timeZone: TZ, weekday: "long", day: "2-digit",
  month: "2-digit", hour: "2-digit", minute: "2-digit" }).format(new Date(iso));

async function load() {
  const get = (f) => fetch(`data/${f}`, { cache: "no-cache" }).then((r) => (r.ok ? r.json() : null));
  const [players, brief, history] = await Promise.all([get("players.json"), get("brief.json"), get("price_history.json")]);
  if (!players || !brief) {
    $("#player-list").innerHTML = '<li class="card">Chưa có dữ liệu. Hãy chạy workflow Daily snapshot.</li>';
    return;
  }
  state.players = players;
  state.brief = brief;
  state.history = history || {};
  state.gws = brief.horizon_gws;
  header();
  priceOptions();
  renderList();
  renderFdr();
  if (brief.my_team) {
    $("#tab-team-btn").hidden = false;
    renderTeam();
  }
}

function header() {
  const b = state.brief;
  $("#gw-badge").textContent = `GW${b.next_gw}`;
  const hours = Math.round((new Date(b.deadline_utc) - Date.now()) / 36e5);
  $("#deadline").textContent = `Deadline ${fmtTime(b.deadline_utc)}${hours > 0 ? ` · còn ${hours} giờ` : ""}`;
  $("#footer").textContent = `Cập nhật ${fmtTime(b.generated_at)} · xP = điểm kỳ vọng từ mô hình, tham khảo.`;
}

function priceOptions() {
  const sel = $("#max-price");
  const max = Math.max(...state.players.map((p) => p.now_cost));
  const opts = ['<option value="0">Không giới hạn</option>'];
  for (let c = 45; c <= max; c += 5) opts.push(`<option value="${c}">${money(c)}</option>`);
  sel.innerHTML = opts.join("");
}

function nextXp(p) { return p[`xp_gw${state.gws[0]}`] ?? 0; }

function filtered() {
  const q = state.search.trim().toLowerCase();
  let rows = state.players.filter((p) =>
    (!state.pos || p.position === state.pos) &&
    (!state.maxPrice || p.now_cost <= state.maxPrice) &&
    (!q || p.web_name.toLowerCase().includes(q) || p.team.toLowerCase().includes(q)) &&
    (!state.onlyFit || (p.status === "a" || (p.status === "d" && (p.chance ?? 0) >= 50))));
  const key = {
    xp_next: nextXp,
    value: (p) => p.xp_h / p.now_cost,
  }[state.sort] || ((p) => p[state.sort] ?? 0);
  return rows.sort((a, b) => key(b) - key(a));
}

function statusTag(p) {
  if (!p.status || p.status === "a") return "";
  const pct = p.chance != null ? ` ${p.chance}%` : "";
  return `<span class="st st-${p.status}">${STATUS[p.status] || "?"}${pct}</span>`;
}

function renderList() {
  const rows = filtered();
  $("#count").textContent = `${rows.length} cầu thủ`;
  $("#player-list").innerHTML = rows.slice(0, state.shown).map((p, i) => `
    <li><button class="row" data-id="${p.id}" aria-label="${esc(p.web_name)}, xP 5 GW ${p.xp_h.toFixed(1)}">
      <span class="rank">${i + 1}</span>
      <span><span class="name">${esc(p.web_name)}</span>${statusTag(p)}<br>
        <span class="meta">${p.team} · ${p.position} · ${money(p.now_cost)} · ${(p.selected_by_percent ?? 0).toFixed(1)}%</span></span>
      <span class="xp"><b>${p.xp_h.toFixed(1)}</b><span>GW${state.gws[0]}: ${nextXp(p).toFixed(1)}</span></span>
    </button></li>`).join("");
  $("#more").hidden = rows.length <= state.shown;
}

function teamFixtures(team) {
  return state.brief.fixtures.filter((f) => f.team === team);
}

function sparkline(series) {
  if (!series || series.length < 2) return '<p class="muted small">Chưa đủ dữ liệu giá (lưu từ 14/12, mỗi ngày 1 điểm).</p>';
  const w = 300, h = 56, pad = 4;
  const costs = series.map((s) => s[1]);
  const lo = Math.min(...costs), hi = Math.max(...costs);
  const x = (i) => pad + (i / (series.length - 1)) * (w - 2 * pad);
  const y = (c) => (hi === lo ? h / 2 : h - pad - ((c - lo) / (hi - lo)) * (h - 2 * pad));
  const d = series.map((s, i) => `${i ? "L" : "M"}${x(i).toFixed(1)},${y(s[1]).toFixed(1)}`).join(" ");
  return `<svg class="spark" viewBox="0 0 ${w} ${h + 8}" role="img"
      aria-label="Giá từ ${money(series[0][1])} đến ${money(series.at(-1)[1])}">
    <path class="spark-line" d="${d}"/>
    <text class="spark-axis" x="${pad}" y="${h + 8}">${series[0][0].slice(5)} ${money(series[0][1])}</text>
    <text class="spark-axis" x="${w - pad}" y="${h + 8}" text-anchor="end">${series.at(-1)[0].slice(5)} ${money(series.at(-1)[1])}</text>
  </svg>`;
}

function openDetail(id) {
  const p = state.players.find((x) => x.id === id);
  if (!p) return;
  const isDef = p.position === "GKP" || p.position === "DEF";
  const fx = teamFixtures(p.team);
  const maxXp = Math.max(1, ...state.gws.map((g) => p[`xp_gw${g}`] ?? 0));
  $("#d-name").textContent = p.web_name;
  $("#d-sub").textContent = `${p.team} · ${p.position} · ${money(p.now_cost)} · sở hữu ${(p.selected_by_percent ?? 0).toFixed(1)}%`;
  const bars = state.gws.map((g) => {
    const v = p[`xp_gw${g}`] ?? 0;
    const opps = fx.filter((f) => f.gw === g);
    const oppHtml = opps.length ? opps.map((f) => {
      const val = isDef ? f.fdr_defence : f.fdr_attack;
      return `<span class="pill ${fdrClass(val)}">${f.opponent}${f.home ? "(H)" : "(a)"}</span>`;
    }).join("") : '<span class="muted">Không đá</span>';
    return `<div class="bar"><span class="opp">GW${g} ${oppHtml}</span>
      <span class="track"><span class="fill" style="width:${(v / maxXp) * 100}%"></span></span><b>${v.toFixed(1)}</b></div>`;
  }).join("");
  $("#d-body").innerHTML = `
    ${p.news ? `<p class="news">${esc(p.news)}</p>` : ""}
    <div class="stats">
      <div class="stat"><b>${p.xp_h.toFixed(1)}</b><span>xP 5 GW</span></div>
      <div class="stat"><b>${(p.xg90 ?? 0).toFixed(2)}</b><span>xG / 90</span></div>
      <div class="stat"><b>${(p.xa90 ?? 0).toFixed(2)}</b><span>xA / 90</span></div>
      <div class="stat"><b>${Math.round((p.p60_recent ?? 0) * 100)}%</b><span>Đá ≥60' gần đây</span></div>
      <div class="stat"><b>${Math.round((p.dc60 ?? 0) * 100)}%</b><span>Đạt DefCon</span></div>
      <div class="stat"><b>${(p.bonus60 ?? 0).toFixed(2)}</b><span>Bonus / trận</span></div>
    </div>
    <h3>xP từng GW · màu = FDR ${isDef ? "phòng ngự" : "tấn công"}</h3>
    <div class="bars">${bars}</div>
    <h3>Giá</h3>
    ${sparkline(state.history[String(p.id)])}`;
  $("#detail").showModal();
}

function renderFdr() {
  const mode = state.fdrMode;
  const teams = [...new Set(state.brief.fixtures.map((f) => f.team))];
  const rows = teams.map((t) => {
    const fx = teamFixtures(t);
    const cells = state.gws.map((g) => fx.filter((f) => f.gw === g));
    const vals = fx.map((f) => f[mode]);
    const blanks = cells.filter((c) => !c.length).length;
    const avg = (vals.reduce((a, b) => a + b, 0) + blanks * 5) / Math.max(1, state.gws.length);
    return { t, cells, avg };
  }).sort((a, b) => a.avg - b.avg);
  const head = `<thead><tr><th scope="col">Đội</th>${state.gws.map((g) => `<th scope="col">GW${g}</th>`).join("")}</tr></thead>`;
  const body = rows.map((r) => `<tr><th scope="row">${r.t}</th>${r.cells.map((c) => c.length
    ? `<td class="cell ${fdrClass(c.reduce((a, f) => a + f[mode], 0) / c.length)}">${c.map((f) =>
      `${f.opponent}<small>${f.home ? "H" : "a"} ${f[mode].toFixed(1)}</small>`).join("")}</td>`
    : '<td class="cell f5">—<small>nghỉ</small></td>').join("")}</tr>`).join("");
  $("#fdr-table").innerHTML = head + `<tbody>${body}</tbody>`;
}

function renderTeam() {
  const b = state.brief, mt = b.my_team, adv = b.advice;
  const g0 = state.gws[0];
  const byPos = { GKP: [], DEF: [], MID: [], FWD: [] };
  const outs = new Set(adv ? adv.recommended.out_ids : []);
  mt.players.forEach((p) => byPos[p.position].push(p));
  const squad = Object.entries(byPos).map(([pos, ps]) => `<div class="pos">${pos}</div>` + ps.map((p) => `
    <div class="pl"><span class="${outs.has(p.id) ? "out" : ""}">${esc(p.web_name)}
      ${adv && adv.lineup.captain === p.web_name ? '<span class="cap">C</span>' : ""}
      ${adv && adv.lineup.vice === p.web_name ? '<span class="cap">V</span>' : ""}${statusTag(p)}</span>
      <span class="muted">${(p[`xp_gw${g0}`] ?? 0).toFixed(1)} · bán ${money(p.selling)}</span></div>`).join("")).join("");
  let rec = "";
  if (adv) {
    const r = adv.recommended;
    rec = adv.roll_transfer || !r.in.length
      ? "<p>Giữ FT, không transfer.</p>"
      : `<p>${r.out.map((o, i) => `<span class="out">${esc(o)}</span> → <span class="in">${esc(r.in[i])}</span>`).join("<br>")}</p>
         <p class="muted">xP 5 GW +${r.gain_xp_h.toFixed(1)}${r.hits ? ` · hit −${4 * r.hits}` : ""}</p>`;
    rec += adv.chips.map((c) => `<p class="small">🃏 ${c.label}: còn ${c.gws_left} GW, tốt nhất GW${c.best_gw} (+${c.gain}) → <b>${c.verdict}</b></p>`).join("");
  }
  $("#tab-team").innerHTML = `
    <div class="card"><h2>${esc(mt.name)}</h2>
      <p class="muted">Bank ${money(mt.bank)} · FT ${mt.free_transfers} · Giá trị bán ${money(mt.total_budget)}</p></div>
    <div class="card"><h2>Gợi ý GW${g0}</h2>${rec}
      ${adv ? `<p class="small">Captain <b>${esc(adv.lineup.captain)}</b> · Vice ${esc(adv.lineup.vice)}</p>` : ""}</div>
    <div class="card squad"><h2>Đội hình đã khóa GW${mt.locked_gw}</h2>${squad}</div>`;
}

// ---------- Sự kiện ----------
document.querySelectorAll(".tabs button").forEach((btn) => btn.addEventListener("click", () => {
  document.querySelectorAll(".tabs button").forEach((b) => b.setAttribute("aria-selected", String(b === btn)));
  ["scout", "fdr", "team"].forEach((t) => { $(`#tab-${t}`).hidden = t !== btn.dataset.tab; });
}));
$("#pos-chips").addEventListener("click", (e) => {
  const b = e.target.closest("button"); if (!b) return;
  $("#pos-chips").querySelectorAll("button").forEach((x) => x.setAttribute("aria-pressed", String(x === b)));
  state.pos = b.dataset.pos; state.shown = PAGE; renderList();
});
$("#fdr-mode").addEventListener("click", (e) => {
  const b = e.target.closest("button"); if (!b) return;
  $("#fdr-mode").querySelectorAll("button").forEach((x) => x.setAttribute("aria-pressed", String(x === b)));
  state.fdrMode = b.dataset.mode; renderFdr();
});
$("#search").addEventListener("input", (e) => { state.search = e.target.value; state.shown = PAGE; renderList(); });
$("#max-price").addEventListener("change", (e) => { state.maxPrice = +e.target.value; state.shown = PAGE; renderList(); });
$("#sort").addEventListener("change", (e) => { state.sort = e.target.value; renderList(); });
$("#only-fit").addEventListener("change", (e) => { state.onlyFit = e.target.checked; renderList(); });
$("#more").addEventListener("click", () => { state.shown += PAGE; renderList(); });
$("#player-list").addEventListener("click", (e) => {
  const b = e.target.closest(".row"); if (b) openDetail(+b.dataset.id);
});
$("#detail").addEventListener("click", (e) => { if (e.target === e.currentTarget) e.currentTarget.close(); });

load();
