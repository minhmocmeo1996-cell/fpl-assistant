import test from "node:test";
import assert from "node:assert/strict";
import { respond, parseCommand, fold } from "../src/bot.js";
import worker from "../src/index.js";

const P = (id, web_name, team, position, now_cost, xp, extra = {}) => ({
  id, web_name, team, position, now_cost, status: "a", chance: null, news: "", selected_by_percent: 10,
  xg90: 0.3, xa90: 0.1, p60_recent: 1, dc60: 0.2, xp_h: xp, xp_gw16: xp / 5, xp_gw17: xp / 5, ...extra,
});
const players = [
  P(1, "Haaland", "MCI", "FWD", 150, 26),
  P(2, "Saka", "ARS", "MID", 100, 20),
  P(3, "Ødegaard", "ARS", "MID", 85, 15, { status: "i", news: "Knee injury" }),
  P(4, "Gabriel", "ARS", "DEF", 60, 18),
  P(5, "Raya", "ARS", "GKP", 55, 14),
];
const fx = (team, gw, opponent, home, a, d) => ({ team, gw, opponent, home, fdr_attack: a, fdr_defence: d, fdr_fpl: 3 });
const brief = {
  generated_at: "2026-12-14T02:20:00+00:00", next_gw: 16, deadline_utc: "2026-12-19T11:00:00+00:00",
  horizon_gws: [16, 17], horizon_weights: [1, 0.9],
  fixtures: [fx("ARS", 16, "MCI", true, 3.5, 3.8), fx("ARS", 17, "BOU", false, 2, 2.2), fx("MCI", 16, "ARS", false, 3.7, 3.6)],
  my_team: { name: "Đội <Test>", bank: 20, free_transfers: 1, total_budget: 996, chips_used: [["3xc", 3]], players },
  advice: {
    roll_transfer: false,
    recommended: { out: ["Ødegaard"], in: ["Saka"], gain_xp_h: 5.2, hits: 0 },
    alternatives: [{ out: [], in: [], gain_xp_h: 0, hits: 0 }],
    lineup: { xi: ["Raya", "Gabriel", "Saka", "Haaland"], bench: ["Ødegaard"], captain: "Haaland", vice: "Saka", xi_xp_next_gw: 15.2 },
    chips: [{ label: "Wildcard", verdict: "chưa cần", best_gw: 17, gain: 3, stop_event: 19 }],
    chip_plan: {
      horizon: [16, 17], best: { schedule: { freehit: 17, wildcard: 16 }, gain: 12.3 }, best_raw_gain: 12.8, tie_xp: 1,
      alternatives: [{ schedule: { wildcard: 17, freehit: 16 }, gain: 12.8, delta: 0.5 }],
      chips: [
        { chip: "wildcard", label: "Wildcard", start_event: 2, stop_event: 19, gws_left: 4, expiring: true, planned_gw: 16, by_gw: { 16: 10.1, 17: 6.2 }, verdict: "dùng ngay GW16" },
        { chip: "bboost", label: "Bench Boost", start_event: 20, stop_event: 38, gws_left: 23, expiring: false, planned_gw: null, by_gw: {}, verdict: "giữ cho sau" },
      ],
      wildcard_squad: { gw: 16, xi_xp: 50, bank_left: 5, captain: "Haaland", vice: "Saka",
        xi: [{ name: "Haaland", position: "FWD", xp: 7 }, { name: "Saka", position: "MID", xp: 5 }],
        bench: [{ name: "Raya", position: "GKP", xp: 0 }], out: ["Ødegaard"], in: ["Saka"] },
    },
  },
};
const data = { brief, players };
const now = new Date("2026-12-18T02:00:00Z");

test("parse", () => {
  assert.deepEqual(parseCommand("/top@FPL_Minhbot mid 8"), { cmd: "top", args: ["mid", "8"] });
  assert.equal(parseCommand("hello"), null);
  assert.equal(parseCommand("/xyz").cmd, "unknown");
  assert.equal(fold("Ødegaard Đức Groß"), "odegaard duc gross");
});

test("help + deadline", () => {
  assert.match(respond("/start", data, now), /\/cauthu/);
  const d = respond("/deadline", data, now);
  assert.match(d, /Thứ Bảy 19\/12 18:00/);
  assert.match(d, /còn 33 giờ 0 phút/);
});

test("doi escapes and marks captain", () => {
  const t = respond("/doi", data, now);
  assert.match(t, /Đội &lt;Test&gt;/);
  assert.match(t, /Haaland<\/b> \(C\)/);
  assert.match(t, /Ødegaard.*⛔/);
});

test("goiy", () => {
  const t = respond("/goiy", data, now);
  assert.match(t, /Ødegaard → <b>Saka<\/b>/);
  assert.match(t, /Wildcard: <b>chưa cần<\/b>/);
});

test("cauthu exact, partial, none", () => {
  assert.match(respond("/cauthu saka", data, now), /🔎 <b>Saka<\/b>/);
  assert.match(respond("/cauthu odegaard", data, now), /Knee injury/);
  assert.match(respond("/cauthu a", data, now), /cầu thủ khớp/);
  assert.match(respond("/cauthu zzz", data, now), /Không tìm thấy/);
});

test("top filters", () => {
  const t = respond("/top mid 9", data, now);
  assert.doesNotMatch(t, /Saka/);
  assert.doesNotMatch(t, /Ødegaard/);
  assert.match(respond("/top", data, now), /1\. <b>Haaland/);
});

test("lich", () => {
  assert.match(respond("/lich ars", data, now), /GW17 @ BOU \(A\)/);
  assert.match(respond("/lich", data, now), /Lịch dễ nhất/);
  assert.match(respond("/lich xyz", data, now), /Không thấy đội/);
});

test("no my_team", () => {
  assert.match(respond("/doi", { brief: { ...brief, my_team: null }, players }, now), /Chưa có dữ liệu đội/);
});

test("worker auth + chat filter", async () => {
  const env = { WEBHOOK_SECRET: "s3cret", CHAT_ID: "42", DATA_BASE: "https://example.invalid/data" };
  globalThis.fetch = async (url) => new Response(JSON.stringify(url.endsWith("brief.json") ? brief : players));
  const req = (secret, chatId, text = "/top") => new Request("https://w/", {
    method: "POST",
    headers: secret ? { "x-telegram-bot-api-secret-token": secret } : {},
    body: JSON.stringify({ message: { message_id: 7, chat: { id: chatId }, text } }),
  });
  assert.equal((await worker.fetch(req(null, 42), env)).status, 403);
  assert.equal((await worker.fetch(req("bad", 42), env)).status, 403);
  assert.equal(await (await worker.fetch(req("s3cret", 99), env)).text(), "ok");
  const body = await (await worker.fetch(req("s3cret", 42), env)).json();
  assert.equal(body.method, "sendMessage");
  assert.equal(body.chat_id, 42);
  assert.match(body.text, /Haaland/);
  globalThis.fetch = async () => new Response("x", { status: 500 });
  assert.match((await (await worker.fetch(req("s3cret", 42), env)).json()).text, /Không tải được/);
});

test("chip", () => {
  const t = respond("/chip", data, now);
  assert.match(t, /Wildcard GW16 → Free Hit GW17/);
  assert.match(t, /dùng ngay GW16/);
  assert.match(t, /Giữ cho sau \(có từ GW20\): Bench Boost/);
  assert.match(t, /chênh dưới 1 xP/);
  assert.match(respond("/chip wc", data, now), /Haaland \(C\) 7\.0/);
  assert.match(respond("/chip fh", data, now), /không dùng Free Hit/);
  assert.match(respond("/chip", { brief: { ...brief, advice: null }, players }, now), /Chưa có kế hoạch chip/);
});
