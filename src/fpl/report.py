"""Tin nhắn Telegram dạng mẫu (tiếng Việt, HTML). Không cần Claude: luôn có bản tin dự phòng."""

from __future__ import annotations

import sqlite3

from .pipeline import Context
from .telegram import esc
from .timeutil import fmt_local, hours_until, parse_utc

STATUS_ICON = {"a": "✅", "d": "⚠️", "i": "🚑", "s": "🟥", "u": "❌", "n": "❌"}
POS_ORDER = ["GKP", "DEF", "MID", "FWD"]


def money(x) -> str:
    return f"£{float(x) / 10:.1f}m"


def _p(ctx: Context, pid: int, xp_col: str | None = None) -> str:
    r = ctx.table.loc[pid]
    s = f"{esc(r['web_name'])} ({r['team']})"
    if xp_col:
        s += f" {r[xp_col]:.1f}"
    return s


def _status_note(r) -> str:
    st = r.get("status") or "a"
    if st == "a" and (r.get("chance") is None or r.get("chance") != r.get("chance") or r.get("chance") >= 100):
        return ""
    ch = r.get("chance")
    ch_txt = f" {int(ch)}%" if ch == ch and ch is not None else ""
    news = f": {esc(r.get('news'))}" if r.get("news") else ""
    return f"{STATUS_ICON.get(st, '❔')}{ch_txt}{news}"


def _schedule_text(sched: dict) -> str:
    from .optimizer import CHIP_LABEL
    return " → ".join(f"{CHIP_LABEL.get(c, c)} GW{g}" for c, g in sorted(sched.items(), key=lambda x: x[1])) or "không dùng"


def chip_section(ctx: Context, full: bool = True) -> list[str]:
    """Mục kế hoạch chip cho bản tin (full) hoặc tin ngắn."""
    a = ctx.advice
    cp = (a.chip_plan if a else None) or {}
    if not cp.get("chips"):
        return []
    hz = cp["horizon"]
    best = cp["best"]
    L = [f"<b>🃏 Kế hoạch chip</b> (GW{hz[0]}–{hz[-1]})",
         f"Đề xuất: <b>{_schedule_text(best['schedule'])}</b> · +{best['gain']:.1f} xP so với không dùng chip"]
    if not full:
        return L
    if cp.get("best_raw_gain", best["gain"]) > best["gain"] + 0.05:
        L.append(f"<i>Có lịch cao hơn {cp['best_raw_gain'] - best['gain']:.1f} xP nhưng chênh dưới {cp.get('tie_xp', 1):.0f} xP"
                 " nên ưu tiên giữ Free Hit/BB/TC muộn để linh hoạt (chấn thương, DGW/BGW).</i>")
    pw = cp.get("pre_wildcard")
    if pw:
        moves = ", ".join(f"{esc(ctx.name(o))}→{esc(ctx.name(i))}" for o, i in zip(pw["out"], pw["in"]))
        L.append(f"Trước Wildcard: GW{pw['gw']} dùng FT {moves} (+{pw['gain']:.1f}), không nhận hit.")
    later = []
    for c in cp["chips"]:
        if not c["expiring"] and c["planned_gw"] is None:
            later.append((c["start_event"], c["label"]))
            continue
        cells = " · ".join(f"{g} +{v:.1f}" for g, v in c["by_gw"].items())
        L.append(f"• <b>{c['label']}</b> (hết sau GW{c['stop_event']}, còn {c['gws_left']} GW): <b>{c['verdict']}</b>")
        L.append(f"  theo GW: {cells}")
    for start in sorted({st for st, _ in later}):
        names = ", ".join(lb for st, lb in later if st == start)
        when = f" (có từ GW{start})" if start > hz[0] else ""
        L.append(f"• Giữ cho sau{when}: {names}")
    wc = cp.get("wildcard_squad")
    if wc:
        L.append(f"Đội Wildcard GW{wc['gw']} (gợi ý): bán {', '.join(esc(ctx.name(x)) for x in wc['out'])}")
        L.append(f"  mua {', '.join(esc(ctx.name(x)) for x in wc['in'])} · captain {esc(ctx.name(wc['captain']))}"
                 f" · còn {money(wc['bank_left'])}")
    alts = cp.get("alternatives") or []
    if alts:
        L.append("<i>Lịch khác:</i> " + "; ".join(f"{_schedule_text(x['schedule'])} {x['delta']:+.1f}" for x in alts[:3]))
    L.append("<i>Chi tiết + đội nháp: /chip trên bot hoặc tab Đội tôi.</i>")
    return L


def _deadline_line(ctx: Context) -> str:
    h = hours_until(ctx.deadline, ctx.now)
    return f"⏰ Deadline GW{ctx.next_gw}: <b>{fmt_local(ctx.deadline, ctx.settings.timezone)}</b> (còn {h:.0f} giờ)"


def _fixture_cells(ctx: Context, team_id: int, kind: str = "fdr_attack") -> str:
    f = ctx.fixtures[ctx.fixtures.team_id == team_id]
    cells = []
    for g in ctx.gws:
        fx = f[f.gw == g]
        if fx.empty:
            cells.append("—")
        else:
            cells.append("+".join(f"{ctx.teams[o]}{'(H)' if h else '(a)'}{v:.0f}"
                                  for o, h, v in zip(fx.opponent_id, fx.was_home, fx[kind])))
    return " · ".join(cells)


def _transfer_lines(ctx: Context, plan) -> list[str]:
    lines = []
    for o, i in zip(plan.transfers_out, plan.transfers_in):
        ro, ri = ctx.table.loc[o], ctx.table.loc[i]
        sell = ctx.squad.selling.get(o, ro["now_cost"])
        lines.append(f"❌ {esc(ro['web_name'])} ({ro['team']}, bán {money(sell)}, xP5 {ro['xp_h']:.1f})"
                     f" → ✅ <b>{esc(ri['web_name'])}</b> ({ri['team']}, {money(ri['now_cost'])}, xP5 {ri['xp_h']:.1f})")
    return lines


def bulletin(ctx: Context) -> str | None:
    if not ctx.squad or not ctx.advice:
        return None
    sq, a = ctx.squad, ctx.advice
    nxt = f"xp_gw{ctx.next_gw}"
    L = [f"<b>📋 Bản tin GW{ctx.next_gw}</b> · {esc(sq.team_name)}", _deadline_line(ctx),
         f"💰 Bank {money(sq.bank)} · FT: <b>{sq.free_transfers}</b> · Giá trị bán {money(sq.total_budget)}", ""]

    rec = a.recommended
    L.append("<b>🔁 Transfer đề xuất</b>")
    if a.roll or not rec.transfers_in:
        why = " (lợi ích transfer tốt nhất quá nhỏ)" if a.roll else ""
        L.append(f"Giữ FT, không transfer{why}.")
    else:
        L += _transfer_lines(ctx, rec)
        hit = f" · <b>nhận hit −{4 * rec.hits}</b>" if rec.hits else ""
        L.append(f"→ xP 5 GW +{rec.gain:.1f}{hit}")
        wc = next((c for c in a.chips if c["chip"] == "wildcard" and c.get("use_now")), None)
        if wc:
            L.append(f"💡 Kế hoạch chip khuyên <b>bật Wildcard GW này</b> thay cho transfer trên (xem mục Chip).")
    if a.alternatives:
        L.append("<i>Phương án khác:</i>")
        for p in a.alternatives[:4]:
            moves = ", ".join(f"{esc(ctx.name(o))}→{esc(ctx.name(i))}" for o, i in zip(p.transfers_out, p.transfers_in))
            hit = f", hit −{4 * p.hits}" if p.hits else ""
            L.append(f"• {moves}: +{p.gain:.1f}{hit}")
    L.append("")

    lu = a.lineup
    L.append(f"<b>⭐ Captain:</b> {_p(ctx, lu.captain, nxt)} · <b>Vice:</b> {_p(ctx, lu.vice, nxt)}")
    L.append(f"<b>🧩 Đội hình GW{ctx.next_gw}</b> (xP GW tới)")
    by_pos: dict[str, list[str]] = {p: [] for p in POS_ORDER}
    for pid in lu.xi:
        r = ctx.table.loc[pid]
        by_pos[r["position"]].append(f"{esc(r['web_name'])} {r[nxt]:.1f}{' ' + _status_note(r) if _status_note(r) else ''}")
    for p in POS_ORDER:
        L.append(f"{p}: " + ", ".join(by_pos[p]))
    L.append("Dự bị: " + ", ".join(f"{esc(ctx.name(b))} {ctx.table.at[b, nxt]:.1f}" for b in lu.bench))
    L.append(f"Tổng xP GW{ctx.next_gw} (gồm captain): <b>{lu.xi_xp:.1f}</b>")
    L.append("")

    chip_lines = chip_section(ctx, full=True)
    if chip_lines:
        L += chip_lines
        L.append("")

    risks = []
    for pid in sq.players:
        r = ctx.table.loc[pid]
        note = _status_note(r)
        if note or r["p60_recent"] < 0.6:
            mins = f"đá ≥60' ở {r['p60_recent'] * 100:.0f}% trận gần đây" if r["p60_recent"] < 0.6 else ""
            risks.append(f"• {esc(r['web_name'])}: " + "; ".join(x for x in (note, mins) if x))
    if risks:
        L.append("<b>⚠️ Rủi ro trong đội</b>")
        L += risks
        L.append("")

    L.append(f"<b>📅 Lịch GW{ctx.gws[0]}–{ctx.gws[-1]}</b> (FDR tấn công 1 dễ – 5 khó)")
    for t in sorted({int(ctx.table.at[p, 'team_id']) for p in sq.players}, key=lambda t: ctx.teams[t]):
        L.append(f"{ctx.teams[t]}: {_fixture_cells(ctx, t)}")
    L.append("")

    L.append("<b>🔎 Đáng chú ý ngoài đội</b> (xP 5 GW)")
    mine = set(sq.players)
    for pos in POS_ORDER:
        top = ctx.table[(ctx.table.position == pos) & ~ctx.table.index.isin(mine) & (ctx.table.status == "a")].head(3)
        L.append(f"{pos}: " + ", ".join(f"{esc(r.web_name)} {money(r.now_cost)} {r.xp_h:.1f}" for r in top.itertuples()))
    L.append("")
    L.append("<i>Bản tin tự động dạng mẫu. Transfer bạn đã làm cho GW này chưa hiện qua API công khai trước deadline.</i>")
    return "\n".join(L)


def deadline_alert(ctx: Context) -> str | None:
    L = [f"<b>🚨 Sắp deadline GW{ctx.next_gw}</b>", _deadline_line(ctx)]
    if ctx.squad and ctx.advice:
        nxt = f"xp_gw{ctx.next_gw}"
        a = ctx.advice
        L.append(f"⭐ Captain: <b>{_p(ctx, a.lineup.captain, nxt)}</b> · Vice: {_p(ctx, a.lineup.vice, nxt)}")
        if a.recommended.transfers_in and not a.roll:
            L += _transfer_lines(ctx, a.recommended)
            if a.recommended.hits:
                L.append(f"(nhận hit −{4 * a.recommended.hits})")
        else:
            L.append(f"🔁 Giữ FT (đang có {ctx.squad.free_transfers})")
        risky = [pid for pid in ctx.squad.players[:11] if _status_note(ctx.table.loc[pid])]
        if risky:
            L.append("⚠️ Trong 11 người đá chính hiện tại:")
            L += [f"• {esc(ctx.name(p))} {_status_note(ctx.table.loc[p])}" for p in risky]
        for c in a.chips:
            if c.get("use_now"):
                L.append(f"🃏 Kế hoạch: <b>bật {c['label']} GW này</b> (+{c['gain']:.1f} xP)")
            elif c["gws_left"] <= 1 and c["expiring"]:
                L.append(f"🃏 {c['label']} hết hạn sau GW này!")
    L.append("Nhớ kiểm tra đội hình và captain trên app FPL.")
    return "\n".join(L)


def injury_alert(ctx: Context, changes: list[dict]) -> str:
    L = ["<b>🚑 Tin mới về cầu thủ trong đội</b>"]
    for c in changes:
        st, ch, news = c["cur"]
        pst = c["prev"][0]
        ch_txt = f" ({ch}%)" if ch is not None else ""
        L.append(f"• <b>{esc(c['web_name'])}</b>: {STATUS_ICON.get(pst, '')}→{STATUS_ICON.get(st, '❔')}{ch_txt}"
                 f"{': ' + esc(news) if news else ''}")
    L.append(_deadline_line(ctx))
    return "\n".join(L)


def digest(conn: sqlite3.Connection, ctx: Context) -> str:
    season = ctx.season
    dates = [r[0] for r in conn.execute(
        "SELECT DISTINCT snapshot_date FROM player_daily WHERE season = ? ORDER BY snapshot_date DESC LIMIT 2",
        (season,))]
    L = [f"<b>☀️ Tin tổng hợp {fmt_local(ctx.now, ctx.settings.timezone)}</b>", _deadline_line(ctx)]

    watch_names = {str(w).lower() for w in ctx.settings.watchlist}
    watch_ids = {int(w) for w in ctx.settings.watchlist if str(w).isdigit()}
    watch = set(ctx.table.index[ctx.table.web_name.str.lower().isin(watch_names)]) | watch_ids
    mine = set(ctx.squad.players) if ctx.squad else set()
    focus = mine | watch

    if len(dates) == 2:
        cur, prev = dates
        rows = conn.execute(
            """SELECT a.player_id, a.now_cost, b.now_cost FROM player_daily a JOIN player_daily b
               ON b.season = a.season AND b.player_id = a.player_id AND b.snapshot_date = ?
               WHERE a.season = ? AND a.snapshot_date = ? AND a.now_cost <> b.now_cost""", (prev, season, cur)).fetchall()
        changed = [(pid, new, old) for pid, new, old in rows if pid in focus]
        L.append("")
        L.append("<b>💷 Giá thay đổi (đội bạn + watchlist)</b>")
        if changed:
            for pid, new, old in changed:
                arrow = "📈" if new > old else "📉"
                tag = "" if pid in mine else " 👀"
                L.append(f"{arrow} {esc(ctx.name(pid))}{tag}: {money(old)} → {money(new)}")
        else:
            L.append("Không có thay đổi.")
        n_up = sum(1 for _, n, o in rows if n > o)
        L.append(f"<i>Toàn giải: {n_up} tăng, {len(rows) - n_up} giảm.</i>")

    total = conn.execute("SELECT value FROM meta WHERE key = ?", (f"total_players:{season}",)).fetchone()
    thr = float(ctx.settings.alerts.get("price_trend_threshold", 0.03))
    if total:
        total = float(total[0])
        tr = conn.execute(
            "SELECT player_id, transfers_in_event - transfers_out_event, selected_by_percent FROM player_daily "
            "WHERE season = ? AND snapshot_date = (SELECT MAX(snapshot_date) FROM player_daily WHERE season = ?)",
            (season, season)).fetchall()
        ratio = {pid: net / max(1.0, sel / 100 * total) for pid, net, sel in tr if sel}
        flags = [(pid, r) for pid, r in ratio.items() if pid in focus and abs(r) >= thr]
        L.append("")
        L.append("<b>📊 Chỉ báo xu hướng giá</b> (net transfers vòng này / số người sở hữu)")
        if flags:
            for pid, r in sorted(flags, key=lambda x: x[1]):
                L.append(f"{'⬆️ có thể tăng' if r > 0 else '⬇️ có thể giảm'}: {esc(ctx.name(pid))} ({r * 100:+.1f}%)")
        else:
            L.append("Đội bạn và watchlist: chưa có tín hiệu rõ.")
        hot = sorted(((pid, r) for pid, r in ratio.items() if pid in ctx.table.index
                      and ctx.table.at[pid, "selected_by_percent"] >= 1), key=lambda x: x[1])
        L.append("Toàn giải ⬆️: " + ", ".join(f"{esc(ctx.name(p))} {r * 100:+.0f}%" for p, r in hot[::-1][:5]))
        L.append("Toàn giải ⬇️: " + ", ".join(f"{esc(ctx.name(p))} {r * 100:+.0f}%" for p, r in hot[:5]))

    concerns = [pid for pid in sorted(focus) if pid in ctx.table.index and _status_note(ctx.table.loc[pid])]
    L.append("")
    L.append("<b>🩺 Chấn thương / tin tức</b>")
    if concerns:
        for pid in concerns:
            tag = "" if pid in mine else " 👀"
            L.append(f"• {esc(ctx.name(pid))}{tag} {_status_note(ctx.table.loc[pid])}")
    else:
        L.append("Đội bạn và watchlist đều khỏe.")

    if ctx.advice:
        exp = [c for c in ctx.advice.chips if c["expiring"] and c["gws_left"] <= 4]
        if exp:
            L.append("")
            L += chip_section(ctx, full=False)
            L.append("Sắp hết hạn: " + ", ".join(f"{c['label']} (còn {c['gws_left']} GW)" for c in exp))
    return "\n".join(L)


def review(conn: sqlite3.Connection, ctx: Context, gw: int) -> str | None:
    mid = ctx.settings.manager_id
    if not mid:
        return None
    me = conn.execute("SELECT points, total_points, overall_rank, event_transfers_cost, active_chip FROM my_gw "
                      "WHERE season = ? AND manager_id = ? AND gw = ?", (ctx.season, mid, gw)).fetchone()
    if not me:
        return None
    prev = conn.execute("SELECT overall_rank FROM my_gw WHERE season = ? AND manager_id = ? AND gw = ?",
                        (ctx.season, mid, gw - 1)).fetchone()
    avg = conn.execute("SELECT average_entry_score FROM gameweeks WHERE season = ? AND gw = ?",
                       (ctx.season, gw)).fetchone()
    pts, total, rank, cost, chip = me
    L = [f"<b>🏁 Tổng kết GW{gw}</b>",
         f"Điểm: <b>{pts}</b> (TB toàn giải {avg[0] if avg else '?'}){f' · hit −{cost}' if cost else ''}"
         f"{f' · chip {chip}' if chip else ''}"]
    if prev and prev[0] and rank:
        delta = prev[0] - rank
        L.append(f"Rank: {rank:,} ({'🟢 +' if delta >= 0 else '🔴 '}{delta:,})".replace(",", "."))

    rows = conn.execute(
        """SELECT mp.player_id, mp.multiplier, mp.is_captain, l.total_points, x.xp, l.minutes
           FROM my_picks mp
           LEFT JOIN player_gw_live l ON l.season = mp.season AND l.gw = mp.gw AND l.player_id = mp.player_id
           LEFT JOIN model_xp x ON x.season = mp.season AND x.gw = mp.gw AND x.player_id = mp.player_id
           WHERE mp.season = ? AND mp.manager_id = ? AND mp.gw = ? ORDER BY mp.pick_position""",
        (ctx.season, mid, gw)).fetchall()
    if rows:
        cap = next((r for r in rows if r[2]), None)
        if cap:
            L.append(f"Captain {esc(ctx.name(cap[0]))}: {cap[3]} điểm × {cap[1]}"
                     f"{f' (dự đoán {cap[4]:.1f})' if cap[4] is not None else ''}")
        starters = [r for r in rows if r[1] > 0]
        with_pred = [r for r in starters if r[4] is not None and r[3] is not None]
        if with_pred:
            sx = sum(r[4] for r in with_pred)
            sa = sum(r[3] for r in with_pred)
            L.append(f"Đội hình ra sân: thực tế {sa} điểm, mô hình dự đoán {sx:.1f}")
            best = max(with_pred, key=lambda r: r[3] - r[4])
            worst = min(with_pred, key=lambda r: r[3] - r[4])
            L.append(f"Vượt kỳ vọng: {esc(ctx.name(best[0]))} {best[3]} (dự {best[4]:.1f})")
            L.append(f"Dưới kỳ vọng: {esc(ctx.name(worst[0]))} {worst[3]} (dự {worst[4]:.1f})")
        bench = [r for r in rows if r[1] == 0 and r[3]]
        if bench:
            L.append("Điểm trên ghế dự bị: " + ", ".join(f"{esc(ctx.name(r[0]))} {r[3]}" for r in bench))
    return "\n".join(L)
