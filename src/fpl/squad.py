"""Trạng thái đội của bạn: đội hình, bank, giá bán lại, số free transfer, chip đã dùng.

Giới hạn: API công khai chỉ thấy đội hình đã khóa ở deadline gần nhất. Transfer bạn làm cho GW tới
(trước deadline) chưa hiện ra cho tới khi deadline qua.
"""

from __future__ import annotations

import sqlite3
from dataclasses import dataclass, field


@dataclass
class Squad:
    season: str
    manager_id: int
    gw: int                          # GW của đội hình đã khóa
    players: list[int]               # theo pick_position 1..15
    captain: int | None
    vice: int | None
    bank: int                        # x10
    purchase: dict[int, int]
    selling: dict[int, int]
    now_cost: dict[int, int]
    free_transfers: int
    chips_used: list[tuple[str, int]] = field(default_factory=list)
    team_name: str = ""

    @property
    def total_budget(self) -> int:
        return self.bank + sum(self.selling.values())


def selling_price(purchase: int, now: int) -> int:
    """Luật FPL: tăng giá thì được hưởng một nửa phần tăng (làm tròn xuống), giảm giá thì chịu hết."""
    if now <= purchase:
        return now
    return purchase + (now - purchase) // 2


def compute_free_transfers(gw_rows: list[dict], max_ft: int = 5) -> int:
    """Số FT cho GW kế tiếp, suy từ lịch sử. gw_rows: [{gw, event_transfers, event_transfers_cost, active_chip}]."""
    ft = 1
    for r in sorted(gw_rows, key=lambda r: r["gw"]):
        if r["gw"] == 1:
            ft = 1
            continue
        if r.get("active_chip") in ("wildcard", "freehit"):
            ft = min(max_ft, ft + 1)
            continue
        paid = (r.get("event_transfers_cost") or 0) // 4
        free_used = max(0, (r.get("event_transfers") or 0) - paid)
        ft = min(max_ft, max(0, ft - free_used) + 1)
    return ft


def load_squad(conn: sqlite3.Connection, season: str, manager_id: int, cfg: dict | None = None) -> Squad | None:
    cfg = cfg or {}
    row = conn.execute(
        "SELECT MAX(gw) FROM my_picks WHERE season = ? AND manager_id = ?", (season, manager_id)
    ).fetchone()
    if not row or row[0] is None:
        return None
    gw = row[0]
    picks = conn.execute(
        "SELECT player_id, is_captain, is_vice_captain FROM my_picks WHERE season = ? AND manager_id = ? AND gw = ? "
        "ORDER BY pick_position", (season, manager_id, gw),
    ).fetchall()
    players = [p[0] for p in picks]

    latest = conn.execute(
        "SELECT player_id, now_cost, cost_change_start FROM player_daily WHERE season = ? "
        "AND snapshot_date = (SELECT MAX(snapshot_date) FROM player_daily WHERE season = ?)", (season, season),
    ).fetchall()
    now_cost = {r[0]: r[1] for r in latest}
    start_cost = {r[0]: r[1] - (r[2] or 0) for r in latest}

    fh_gws = {r[0] for r in conn.execute(
        "SELECT gw FROM my_gw WHERE season = ? AND manager_id = ? AND active_chip = 'freehit'", (season, manager_id))}
    purchase: dict[int, int] = {}
    for el_in, cost, tgw in conn.execute(
        "SELECT element_in, element_in_cost, gw FROM my_transfers WHERE season = ? AND manager_id = ? ORDER BY time",
        (season, manager_id),
    ):
        if tgw not in fh_gws:
            purchase[el_in] = cost
    purchase = {p: purchase.get(p, start_cost.get(p, now_cost.get(p, 0))) for p in players}
    selling = {p: selling_price(purchase[p], now_cost.get(p, purchase[p])) for p in players}

    cur = conn.execute(
        "SELECT gw, event_transfers, event_transfers_cost, active_chip, bank FROM my_gw "
        "WHERE season = ? AND manager_id = ? ORDER BY gw", (season, manager_id))
    cols = [d[0] for d in cur.description]
    gw_rows = [dict(zip(cols, r)) for r in cur.fetchall()]
    bank = gw_rows[-1]["bank"] if gw_rows else 0
    override = cfg.get("free_transfers_override")
    ft = int(override) if override is not None else compute_free_transfers(gw_rows, cfg.get("max_free_transfers", 5))

    chips = [(r[0], r[1]) for r in conn.execute(
        "SELECT name, gw FROM my_chips WHERE season = ? AND manager_id = ? ORDER BY gw", (season, manager_id))]
    name = conn.execute(
        "SELECT team_name FROM my_entry_daily WHERE season = ? AND manager_id = ? ORDER BY snapshot_date DESC LIMIT 1",
        (season, manager_id)).fetchone()

    return Squad(
        season=season, manager_id=manager_id, gw=gw, players=players,
        captain=next((p[0] for p in picks if p[1]), None), vice=next((p[0] for p in picks if p[2]), None),
        bank=bank, purchase=purchase, selling=selling, now_cost={p: now_cost.get(p, 0) for p in players},
        free_transfers=ft, chips_used=chips, team_name=name[0] if name else "",
    )
