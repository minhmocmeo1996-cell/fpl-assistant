// Cloudflare Worker: webhook của bot Telegram (giai đoạn 1.5).
// - Chỉ nhận request có header X-Telegram-Bot-Api-Secret-Token đúng WEBHOOK_SECRET.
// - Chỉ trả lời chat có id = CHAT_ID (của bạn); chat khác bị lờ đi.
// - Trả lời ngay trong phản hồi webhook (method sendMessage), nên Worker không cần token bot.
import { respond } from "./bot.js";

const CACHE_TTL = 300;

async function loadJson(env, name) {
  const res = await fetch(`${env.DATA_BASE}/${name}`, { cf: { cacheTtl: CACHE_TTL, cacheEverything: true } });
  if (!res.ok) throw new Error(`${name}: HTTP ${res.status}`);
  return res.json();
}

const ok = () => new Response("ok");

export default {
  async fetch(request, env) {
    if (request.method !== "POST") return new Response("FPL bot", { status: 200 });
    if (!env.WEBHOOK_SECRET || request.headers.get("x-telegram-bot-api-secret-token") !== env.WEBHOOK_SECRET) {
      return new Response("forbidden", { status: 403 });
    }
    let update;
    try {
      update = await request.json();
    } catch {
      return ok();
    }
    const msg = update.message || update.edited_message;
    if (!msg || !msg.chat || String(msg.chat.id) !== String(env.CHAT_ID) || typeof msg.text !== "string") return ok();

    let text;
    try {
      const [brief, players] = await Promise.all([loadJson(env, "brief.json"), loadJson(env, "players.json")]);
      text = respond(msg.text, { brief, players });
    } catch (e) {
      text = "⚠️ Không tải được dữ liệu dashboard, thử lại sau ít phút.";
      console.log("load error", String(e));
    }
    return Response.json({
      method: "sendMessage",
      chat_id: msg.chat.id,
      text,
      parse_mode: "HTML",
      disable_web_page_preview: true,
      reply_to_message_id: msg.message_id,
    });
  },
};
