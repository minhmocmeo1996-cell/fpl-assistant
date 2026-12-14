// Khoá toàn bộ dashboard bằng HTTP Basic Auth (Cloudflare Pages Functions, miễn phí).
// Mật khẩu đặt trong Cloudflare: Pages → fpl-assistant → Settings → Variables and Secrets,
// tên DASH_PASSWORD (kiểu Secret). Tên đăng nhập gõ gì cũng được.
// Chưa đặt mật khẩu thì trang bị khoá hẳn (fail closed).

const enc = new TextEncoder();

async function digest(s) {
  return new Uint8Array(await crypto.subtle.digest("SHA-256", enc.encode(s)));
}

async function safeEqual(a, b) {
  const [x, y] = await Promise.all([digest(a), digest(b)]);
  let diff = 0;
  for (let i = 0; i < x.length; i++) diff |= x[i] ^ y[i];
  return diff === 0;
}

function passwordFrom(header) {
  if (!header || !header.startsWith("Basic ")) return null;
  try {
    const raw = atob(header.slice(6).trim());
    const bytes = Uint8Array.from(raw, (c) => c.charCodeAt(0));
    const decoded = new TextDecoder().decode(bytes);
    const i = decoded.indexOf(":");
    return i < 0 ? null : decoded.slice(i + 1);
  } catch {
    return null;
  }
}

const deny = (status, text, extra = {}) =>
  new Response(text, {
    status,
    headers: { "content-type": "text/plain; charset=utf-8", "cache-control": "no-store", ...extra },
  });

export async function onRequest({ request, env, next }) {
  const secret = env.DASH_PASSWORD;
  if (!secret) return deny(503, "Dashboard đang khoá: chưa đặt DASH_PASSWORD trong Cloudflare Pages.");
  const given = passwordFrom(request.headers.get("authorization"));
  if (given === null || !(await safeEqual(given, secret))) {
    return deny(401, "Cần đăng nhập.", { "www-authenticate": 'Basic realm="FPL Assistant", charset="UTF-8"' });
  }
  const res = await next();
  const out = new Response(res.body, res);
  out.headers.set("cache-control", "private, no-store");
  out.headers.set("x-robots-tag", "noindex, nofollow");
  out.headers.set("referrer-policy", "no-referrer");
  return out;
}
