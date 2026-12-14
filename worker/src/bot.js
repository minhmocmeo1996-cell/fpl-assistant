// Logic lệnh tra cứu của bot Telegram (giai đoạn 1.5). Thuần JS, không phụ thuộc Cloudflare,
// để test được bằng Node. Dữ liệu: brief.json + players.json do dashboard (Cloudflare Pages) phục vụ.

const POS = ["GKP", "DEF", "MID", "FWD"];
const WEEKDAYS = ["Chủ Nhật", "Thứ Hai", "Thứ Ba", "Thứ Tư", "Thứ Năm", "Thứ Sáu", "Thứ Bảy"];
const UNAVAILABLE = new Set(["i", "s", "u", "n"]);
const CHIP_LABEL = { "3xc": "Triple Captain", bboost: "Bench Boost", wildcard: "Wildcard", freehit: "Free Hit" };
const MAX_LEN = 3900;

export const COMMANDS = [
  ["doi", "Đội của tôi + đội hình gợi ý GW tới"],
  ["goiy", "Gợi ý transfer, captain, chip"],
  ["cauthu", "Tra cầu thủ: /cauthu saka"],
  ["top", "Top xP 5 GW: /top mid 8.5"],
  ["lich", "Lịch FDR: /lich ars, hoặc /lich để xem đội dễ nhất"],
  ["chip", "Kế hoạch chip; /chip wc, /chip fh xem đội nháp"],
  ["deadline", "Deadline GW tới"],
  ["help", "Danh sách lệnh"],
];

const ALIASES = {
  start: "help", help: "help", h: "help",
  doi: "doi", team: "doi", myteam: "doi",
  goiy: "goiy", advice: "goiy", tip: "goiy",
  cauthu: "cauthu", player: "cauthu", p: "cauthu",
  top: "top",
  lich: "lich", fdr: "lich", fixtures: "lich",
  deadline: "deadline", dl: "deadline",
  chip: "chip", chips: "chip",
};

export const esc = (s) => String(s ?? "").replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;");
const SPECIAL = { ø: "o", æ: "ae", œ: "oe", ß: "ss", ł: "l", đ: "d", ð: "d", þ: "th", ı: "i" };
export const fold = (s) => String(s ?? "").toLowerCase().normalize("NFD").replace(/[\u0300-\u036f]/g, "")
  .replace(/[øæœßłđðþı]/g, (c) => SPECIAL[c]).trim();
const price = (c) => `£${(c / 10).toFixed(1)}m`;
const num = (x, d = 1) => (x == null || Number.isNaN(+x) ? "–" : (+x).toFixed(d));

export function parseCommand(text) {
  const t = String(text || "").trim();
  if (!t.startsWith("/")) return null;
  const [head, ...rest] = t.split(/\s+/);
  const name = head.slice(1).split("@")[0].toLowerCase();
  return { cmd: ALIASES[name] || "unknown", args: rest };
}

function localTime(iso, tz = "Asia/Ho_Chi_Minh") {
  const d = new Date(iso);
  const parts = Object.fromEntries(
    new Intl.DateTimeFormat("en-GB", { timeZone: tz, weekday: "short", day: "2-digit", month: "2-digit", hour: "2-digit", minute: "2-digit", hour12: false })
      .formatToParts(d).map((p) => [p.type, p.value]),
  );
  const wd = ["Sun", "Mon", "Tue", "Wed", "Thu", "Fri", "Sat"].indexOf(parts.weekday);
  return `${WEEKDAYS[wd]} ${parts.day}/${parts.month} ${parts.hour}:${parts.minute}`;
}

function untilText(iso, now) {
  const h = (new Date(iso) - now) / 3.6e6;
  if (h < 0) return "đã qua";
  if (h < 48) return `còn ${Math.floor(h)} giờ ${Math.round((h % 1) * 60)} phút`;
  return `còn ${Math.floor(h / 24)} ngày ${Math.round(h % 24)} giờ`;
}

function statusTag(p) {
  if (!p.status || p.status === "a") return "";
  const ch = p.chance == null ? "" : ` ${Math.round(p.chance)}%`;
  return p.status === "d" ? ` ⚠️${ch}` : " ⛔";
}

const gwKey = (gw) => `xp_gw${gw}`;

function fixturesOf(brief, team) {
  return (brief.fixtures || []).filter((f) => f.team === team).sort((a, b) => a.gw - b.gw);
}

function fdrDot(v) {
  if (v == null) return "⚪";
  if (v < 2) return "🟢";
  if (v < 2.75) return "🟩";
  if (v < 3.5) return "⬜";
  if (v < 4.25) return "🟧";
  return "🟥";
}

function fixtureLine(brief, team, kind) {
  const byGw = new Map();
  for (const f of fixturesOf(brief, team)) {
    if (!byGw.has(f.gw)) byGw.set(f.gw, []);
    byGw.get(f.gw).push(f);
  }
  const out = [];
  for (const gw of brief.horizon_gws || []) {
    const fs = byGw.get(gw) || [];
    if (!fs.length) { out.push(`GW${gw} –`); continue; }
    out.push(`GW${gw} ` + fs.map((f) => `${fdrDot(f[kind])}${f.home ? f.opponent : f.opponent.toLowerCase()}`).join("+"));
  }
  return out.join(" · ");
}

// ---------- lệnh ----------

function cmdHelp() {
  const lines = ["🤖 <b>FPL Assistant</b> – lệnh tra cứu", ""];
  for (const [c, d] of COMMANDS) lines.push(`/${c} – ${esc(d)}`);
  lines.push("", "<i>Dữ liệu cập nhật mỗi sáng (~09:15 giờ VN). Đội nhà viết HOA, đội khách viết thường.</i>");
  return lines.join("\n");
}

function cmdDeadline(brief, now) {
  return `⏰ <b>Deadline GW${brief.next_gw}</b>\n${localTime(brief.deadline_utc)} (giờ VN) · ${untilText(brief.deadline_utc, now)}`;
}

function cmdDoi(brief, players) {
  const t = brief.my_team;
  if (!t) return "Chưa có dữ liệu đội (dashboard.include_my_team đang tắt).";
  const a = brief.advice || {};
  const lu = a.lineup || {};
  const k = gwKey(brief.next_gw);
  const byName = new Map([...(players || []), ...t.players].map((p) => [p.web_name, p]));
  const incoming = new Set(a.roll_transfer ? [] : (a.recommended?.in || []));
  const row = (n) => {
    const p = byName.get(n) || {};
    const tag = (n === lu.captain ? " (C)" : n === lu.vice ? " (V)" : "") + (incoming.has(n) ? " 🆕" : "");
    return `${esc(p.position || "")} <b>${esc(n)}</b>${tag} ${esc(p.team || "")} · ${num(p[k])}${statusTag(p)}`;
  };
  const lines = [
    `👕 <b>${esc(t.name)}</b> · GW${brief.next_gw}`,
    `Bank ${price(t.bank)} · FT ${t.free_transfers} · Ngân sách ${price(t.total_budget)}`,
    "",
    `<b>XI gợi ý</b> (xP GW${brief.next_gw}: ${num(lu.xi_xp_next_gw)})`,
    ...(lu.xi || []).map(row),
    "",
    "<b>Dự bị</b>",
    ...(lu.bench || []).map(row),
  ];
  const used = (t.chips_used || []).map(([c, gw]) => `${CHIP_LABEL[c] || c} (GW${gw})`).join(", ");
  if (used) lines.push("", `Chip đã dùng: ${esc(used)}`);
  const out = a.roll_transfer ? [] : (a.recommended?.out || []);
  if (out.length) lines.push("", `<i>Đội hình đã tính transfer gợi ý (🆕 vào, ra: ${esc(out.join(", "))}). Chi tiết: /goiy</i>`);
  return lines.join("\n");
}

function planText(p) {
  if (!p || !p.out || !p.out.length) return "Không đổi (roll)";
  const moves = p.out.map((o, i) => `${esc(o)} → <b>${esc(p.in[i])}</b>`).join(", ");
  const hit = p.hits ? ` · −${p.hits * 4}` : "";
  return `${moves} (+${num(p.gain_xp_h)} xP 5 GW${hit})`;
}

function cmdGoiy(brief) {
  const a = brief.advice;
  if (!a) return "Chưa có gợi ý (dashboard.include_my_team đang tắt).";
  const lu = a.lineup || {};
  const lines = [`💡 <b>Gợi ý GW${brief.next_gw}</b>`, ""];
  lines.push(`<b>Transfer:</b> ${a.roll_transfer ? "Giữ FT (roll)" : planText(a.recommended)}`);
  const alts = (a.alternatives || []).slice(0, 3);
  if (alts.length) {
    lines.push("<b>Phương án khác:</b>");
    for (const p of alts) lines.push(`• ${planText(p)}`);
  }
  lines.push("", `<b>Captain:</b> ${esc(lu.captain)} · <b>Vice:</b> ${esc(lu.vice)}`);
  const chips = a.chips || [];
  if (chips.length) {
    lines.push("", "<b>Chip</b>");
    for (const c of chips) {
      const left = c.stop_event ? ` · hết hạn sau GW${c.stop_event}` : "";
      lines.push(`• ${esc(c.label)}: <b>${esc(c.verdict)}</b> (tốt nhất GW${c.best_gw}, +${num(c.gain)}${left})`);
    }
  }
  return lines.join("\n");
}

function findPlayers(players, query) {
  const q = fold(query);
  if (!q) return [];
  const exact = players.filter((p) => fold(p.web_name) === q);
  if (exact.length) return exact;
  const byXp = (a, b) => (b.xp_h || 0) - (a.xp_h || 0);
  const prefix = players.filter((p) => fold(p.web_name).split(/[\s.\-']+/).some((w) => w.startsWith(q)));
  if (prefix.length) return prefix.sort(byXp);
  return players.filter((p) => fold(p.web_name).includes(q)).sort(byXp);
}

function playerCard(brief, p) {
  const kind = p.position === "GKP" || p.position === "DEF" ? "fdr_defence" : "fdr_attack";
  const gws = (brief.horizon_gws || []).map((g) => `GW${g} ${num(p[gwKey(g)])}`).join(" · ");
  const lines = [
    `🔎 <b>${esc(p.web_name)}</b> · ${esc(p.team)} · ${esc(p.position)} · ${price(p.now_cost)}${statusTag(p)}`,
    `Sở hữu ${num(p.selected_by_percent)}% · đá ≥60' gần đây ${Math.round((p.p60_recent || 0) * 100)}%`,
  ];
  if (p.news) lines.push(`📰 ${esc(p.news)}`);
  lines.push(
    "",
    `<b>xP 5 GW:</b> ${num(p.xp_h)}`,
    gws,
    "",
    `xG/90 ${num(p.xg90, 2)} · xA/90 ${num(p.xa90, 2)}` + (p.position !== "GKP" ? ` · DefCon/60' ${Math.round((p.dc60 || 0) * 100)}%` : ""),
    "",
    `<b>Lịch</b> (${kind === "fdr_attack" ? "FDR tấn công" : "FDR phòng ngự"})`,
    fixtureLine(brief, p.team, kind),
  );
  return lines.join("\n");
}

function cmdCauthu(brief, players, args) {
  const q = args.join(" ");
  if (!q) return "Gõ tên cầu thủ, ví dụ: /cauthu saka";
  const found = findPlayers(players, q);
  if (!found.length) return `Không tìm thấy cầu thủ “${esc(q)}”.`;
  if (found.length === 1 || fold(found[0].web_name) === fold(q)) return playerCard(brief, found[0]);
  const lines = [`Có ${found.length} cầu thủ khớp “${esc(q)}”:`];
  for (const p of found.slice(0, 10)) lines.push(`• <b>${esc(p.web_name)}</b> ${esc(p.team)} ${esc(p.position)} ${price(p.now_cost)} · xP ${num(p.xp_h)}`);
  lines.push("", "Gõ tên đầy đủ hơn để xem chi tiết.");
  return lines.join("\n");
}

function cmdTop(brief, players, args) {
  let pos = null;
  let maxPrice = null;
  for (const a of args) {
    const u = a.toUpperCase();
    if (u === "GK") pos = "GKP";
    else if (POS.includes(u)) pos = u;
    else if (!Number.isNaN(parseFloat(a.replace(",", ".")))) maxPrice = parseFloat(a.replace(",", "."));
  }
  const list = players
    .filter((p) => !UNAVAILABLE.has(p.status))
    .filter((p) => !pos || p.position === pos)
    .filter((p) => maxPrice == null || p.now_cost / 10 <= maxPrice + 1e-9)
    .sort((a, b) => (b.xp_h || 0) - (a.xp_h || 0))
    .slice(0, 12);
  const title = `🏆 <b>Top xP 5 GW</b>${pos ? ` · ${pos}` : ""}${maxPrice != null ? ` · ≤ £${maxPrice}m` : ""}`;
  if (!list.length) return `${title}\nKhông có cầu thủ phù hợp.`;
  const k = gwKey(brief.next_gw);
  const lines = [title, ""];
  list.forEach((p, i) => {
    lines.push(`${i + 1}. <b>${esc(p.web_name)}</b> ${esc(p.team)}${pos ? "" : " " + esc(p.position)} ${price(p.now_cost)} · <b>${num(p.xp_h)}</b> (GW${brief.next_gw} ${num(p[k])})${statusTag(p)}`);
  });
  lines.push("", "<i>Lọc: /top def 5.5 · bỏ cầu thủ chấn thương/treo giò.</i>");
  return lines.join("\n");
}

function teamsOf(brief) {
  return [...new Set((brief.fixtures || []).map((f) => f.team))].sort();
}

function avgFdr(brief, team, kind) {
  const fs = fixturesOf(brief, team);
  const gws = brief.horizon_gws || [];
  const w = brief.horizon_weights || gws.map(() => 1);
  let s = 0, ws = 0;
  gws.forEach((g, i) => {
    const xs = fs.filter((f) => f.gw === g);
    const v = xs.length ? xs.reduce((a, f) => a + f[kind], 0) / xs.length - 0.5 * (xs.length - 1) : 5;
    s += v * w[i];
    ws += w[i];
  });
  return ws ? s / ws : null;
}

function cmdLich(brief, args) {
  const teams = teamsOf(brief);
  const gws = brief.horizon_gws || [];
  const range = gws.length ? `GW${gws[0]}–${gws[gws.length - 1]}` : "";
  if (!args.length) {
    const rank = (kind) => teams.map((t) => [t, avgFdr(brief, t, kind)]).sort((a, b) => a[1] - b[1]).slice(0, 6);
    const lines = [`📅 <b>Lịch dễ nhất ${range}</b>`, "", "<b>Tấn công</b> (dễ ghi bàn)"];
    for (const [t, v] of rank("fdr_attack")) lines.push(`${esc(t)} ${num(v)} · ${fixtureLine(brief, t, "fdr_attack")}`);
    lines.push("", "<b>Phòng ngự</b> (dễ giữ sạch lưới)");
    for (const [t, v] of rank("fdr_defence")) lines.push(`${esc(t)} ${num(v)} · ${fixtureLine(brief, t, "fdr_defence")}`);
    lines.push("", "<i>FDR 1 dễ → 5 khó. Xem 1 đội: /lich ars</i>");
    return lines.join("\n");
  }
  const q = fold(args.join(" "));
  const team = teams.find((t) => fold(t) === q) || teams.find((t) => fold(t).startsWith(q));
  if (!team) return `Không thấy đội “${esc(args.join(" "))}”. Dùng mã 3 chữ: ${teams.join(" ")}`;
  const lines = [`📅 <b>${esc(team)}</b> · ${range}`, ""];
  for (const f of fixturesOf(brief, team)) {
    lines.push(`GW${f.gw} ${f.home ? "vs" : "@"} ${esc(f.opponent)} (${f.home ? "H" : "A"}) · tấn công ${fdrDot(f.fdr_attack)}${num(f.fdr_attack)} · phòng ngự ${fdrDot(f.fdr_defence)}${num(f.fdr_defence)} · FPL ${f.fdr_fpl ?? "–"}`);
  }
  const blanks = gws.filter((g) => !fixturesOf(brief, team).some((f) => f.gw === g));
  if (blanks.length) lines.push(`Không đá (BGW): ${blanks.map((g) => "GW" + g).join(", ")}`);
  return lines.join("\n");
}


const schedText = (sc) => Object.entries(sc || {}).sort((a, b) => a[1] - b[1])
  .map(([c, g]) => `${CHIP_LABEL[c] || c} GW${g}`).join(" → ") || "không dùng";

function draftText(d, title) {
  const byPos = { GKP: [], DEF: [], MID: [], FWD: [] };
  for (const p of d.xi) byPos[p.position]?.push(`${esc(p.name)}${p.name === d.captain ? " (C)" : p.name === d.vice ? " (V)" : ""} ${num(p.xp)}`);
  const lines = [`<b>${title} GW${d.gw}</b> · xP ${num(d.xi_xp)} · còn ${price(d.bank_left)}`];
  for (const pos of POS) lines.push(`${pos}: ${byPos[pos].join(", ")}`);
  lines.push(`Dự bị: ${d.bench.map((p) => `${esc(p.name)} ${num(p.xp)}`).join(", ")}`);
  if (d.out?.length) lines.push(`Bán: ${esc(d.out.join(", "))}`, `Mua: ${esc(d.in.join(", "))}`);
  return lines.join("\n");
}

function cmdChip(brief, args) {
  const cp = brief.advice?.chip_plan;
  if (!cp || !cp.chips?.length) return "Chưa có kế hoạch chip (hết chip, hoặc dashboard.include_my_team đang tắt).";
  const want = (args[0] || "").toLowerCase();
  if (want === "wc" || want === "wildcard") return cp.wildcard_squad ? draftText(cp.wildcard_squad, "🃏 Đội Wildcard") : "Kế hoạch hiện tại không dùng Wildcard trong 5 GW tới.";
  if (want === "fh" || want === "freehit") return cp.freehit_squad ? draftText(cp.freehit_squad, "🃏 Đội Free Hit") : "Kế hoạch hiện tại không dùng Free Hit trong 5 GW tới.";
  const hz = cp.horizon || [];
  const lines = [
    `🃏 <b>Kế hoạch chip</b> GW${hz[0]}–${hz[hz.length - 1]}`,
    `Đề xuất: <b>${schedText(cp.best.schedule)}</b> · +${num(cp.best.gain)} xP so với không dùng chip`,
  ];
  if (cp.best_raw_gain > cp.best.gain + 0.05) {
    lines.push(`<i>Có lịch cao hơn ${num(cp.best_raw_gain - cp.best.gain)} xP nhưng chênh dưới ${cp.tie_xp ?? 1} xP, nên ưu tiên giữ Free Hit/BB/TC muộn để linh hoạt.</i>`);
  }
  if (cp.pre_wildcard) {
    const pw = cp.pre_wildcard;
    lines.push(`Trước Wildcard: GW${pw.gw} dùng FT ${pw.out.map((o, i) => `${esc(o)} → ${esc(pw.in[i])}`).join(", ")} (+${num(pw.gain)}).`);
  }
  lines.push("");
  const later = {};
  for (const c of cp.chips) {
    if (!c.expiring && c.planned_gw == null) { (later[c.start_event] ||= []).push(c.label); continue; }
    lines.push(`• <b>${esc(c.label)}</b> (hết sau GW${c.stop_event}, còn ${c.gws_left} GW): <b>${esc(c.verdict)}</b>`);
    lines.push("  " + Object.entries(c.by_gw).map(([g, v]) => `GW${g} +${num(v)}`).join(" · "));
  }
  for (const [st, names] of Object.entries(later)) lines.push(`• Giữ cho sau${+st > hz[0] ? ` (có từ GW${st})` : ""}: ${esc(names.join(", "))}`);
  if (cp.alternatives?.length) {
    lines.push("", "<b>Lịch khác</b>");
    for (const a of cp.alternatives.slice(0, 4)) lines.push(`• ${schedText(a.schedule)} (${a.delta >= 0 ? "+" : ""}${num(a.delta)})`);
  }
  const wc = cp.wildcard_squad;
  if (wc?.out?.length) lines.push("", `<b>Wildcard GW${wc.gw}</b>: bán ${esc(wc.out.join(", "))}; mua ${esc(wc.in.join(", "))}`);
  lines.push("", `<i>Đội nháp đầy đủ: ${cp.wildcard_squad ? "/chip wc" : ""}${cp.wildcard_squad && cp.freehit_squad ? " · " : ""}${cp.freehit_squad ? "/chip fh" : ""}. Con số là ước lượng xP (có trọng số), chưa tính FT các tuần sau.</i>`);
  return lines.join("\n");
}

export function respond(text, data, now = new Date()) {
  const parsed = parseCommand(text);
  if (!parsed) return cmdHelp();
  const { brief, players } = data;
  let out;
  switch (parsed.cmd) {
    case "help": out = cmdHelp(); break;
    case "deadline": out = cmdDeadline(brief, now); break;
    case "doi": out = cmdDoi(brief, players); break;
    case "goiy": out = cmdGoiy(brief); break;
    case "cauthu": out = cmdCauthu(brief, players, parsed.args); break;
    case "top": out = cmdTop(brief, players, parsed.args); break;
    case "lich": out = cmdLich(brief, parsed.args); break;
    case "chip": out = cmdChip(brief, parsed.args); break;
    default: out = "Không hiểu lệnh. Gõ /help để xem danh sách.";
  }
  if (brief.generated_at && parsed.cmd !== "help") out += `\n\n<i>Dữ liệu: ${localTime(brief.generated_at)}</i>`;
  if (out.length <= MAX_LEN) return out;
  const cut = out.lastIndexOf("\n", MAX_LEN);
  return out.slice(0, cut > 0 ? cut : MAX_LEN) + "\n…";
}
