"""Optimizer: đội hình ra sân, captain, transfer 0/1/2 (có xét hit), gợi ý chip.

Giá trị của một đội = Σ_gw trọng_số × (xP 11 người đá chính tối ưu + xP captain).
"""

from __future__ import annotations

import itertools
from dataclasses import dataclass, field

import numpy as np
import pandas as pd

from .squad import Squad

SQUAD_SHAPE = {"GKP": 2, "DEF": 5, "MID": 5, "FWD": 3}
MIN_XI = {"GKP": 1, "DEF": 3, "MID": 2, "FWD": 1}
CHIP_LABEL = {"wildcard": "Wildcard", "freehit": "Free Hit", "bboost": "Bench Boost", "3xc": "Triple Captain"}


@dataclass
class Lineup:
    xi: list[int]
    bench: list[int]          # thứ tự dự bị: GK dự bị, rồi 3 cầu thủ theo xP giảm dần
    captain: int
    vice: int
    xi_xp: float              # gồm cả phần captain nhân đôi
    bench_xp: float


@dataclass
class Plan:
    transfers_out: list[int]
    transfers_in: list[int]
    squad: list[int]
    value: float
    gain: float
    hits: int
    score: float              # gain − hits × hit_threshold


@dataclass
class Advice:
    gw: int
    gws: list[int]
    free_transfers: int
    base_value: float
    recommended: Plan
    alternatives: list[Plan]
    roll: bool
    lineup: Lineup
    chips: list[dict] = field(default_factory=list)


class Evaluator:
    def __init__(self, table: pd.DataFrame, gws: list[int], weights: list[float]):
        self.gws = gws
        self.w = np.array([weights[min(i, len(weights) - 1)] for i in range(len(gws))])
        cols = [f"xp_gw{g}" for g in gws]
        self.xp = {pid: row for pid, row in zip(table.index, table[cols].to_numpy())}
        self.pos = table["position"].to_dict()
        self.team = table["team_id"].to_dict()
        self.cost = table["now_cost"].to_dict()
        self.cache: dict[tuple, float] = {}

    def lineup(self, squad: list[int], gi: int) -> Lineup:
        by_pos: dict[str, list[tuple[float, int]]] = {p: [] for p in SQUAD_SHAPE}
        for pid in squad:
            by_pos[self.pos[pid]].append((self.xp[pid][gi], pid))
        for v in by_pos.values():
            v.sort(reverse=True)
        xi = [by_pos["GKP"][0][1]] if by_pos["GKP"] else []
        rest = []
        for p in ("DEF", "MID", "FWD"):
            xi += [pid for _, pid in by_pos[p][: MIN_XI[p]]]
            rest += by_pos[p][MIN_XI[p]:]
        rest.sort(reverse=True)
        n_extra = 11 - len(xi)
        xi += [pid for _, pid in rest[:n_extra]]
        bench = [pid for _, pid in by_pos["GKP"][1:]] + [pid for _, pid in rest[n_extra:]]
        ranked = sorted(xi, key=lambda pid: self.xp[pid][gi], reverse=True)
        cap, vice = ranked[0], ranked[1]
        xi_xp = sum(self.xp[pid][gi] for pid in xi) + self.xp[cap][gi]
        return Lineup(xi, bench, cap, vice, float(xi_xp), float(sum(self.xp[pid][gi] for pid in bench)))

    def value(self, squad: list[int]) -> float:
        key = tuple(sorted(squad))
        if key not in self.cache:
            self.cache[key] = float(sum(self.w[i] * self.lineup(squad, i).xi_xp for i in range(len(self.gws))))
        return self.cache[key]

    def valid(self, squad: list[int]) -> bool:
        teams: dict[int, int] = {}
        for pid in squad:
            teams[self.team[pid]] = teams.get(self.team[pid], 0) + 1
            if teams[self.team[pid]] > 3:
                return False
        return True


def candidates(table: pd.DataFrame, exclude: set[int], k: int) -> dict[str, list[int]]:
    ok = table[~table.index.isin(exclude) & (table["status"] != "u")]
    return {p: ok[ok["position"] == p].sort_values("xp_h", ascending=False).index[:k].tolist() for p in SQUAD_SHAPE}


def search_transfers(ev: Evaluator, sq: Squad, table: pd.DataFrame, cfg: dict) -> list[Plan]:
    k = int(cfg.get("candidates_per_position", 20))
    cur = list(sq.players)
    cur_set = set(cur)
    cands = candidates(table, cur_set, k)
    base = ev.value(cur)
    plans = [Plan([], [], cur, base, 0.0, 0, 0.0)]

    def budget_ok(outs, ins):
        return sq.bank + sum(sq.selling[o] for o in outs) - sum(ev.cost[i] for i in ins) >= 0

    for o in cur:
        for i in cands[ev.pos[o]]:
            if not budget_ok([o], [i]):
                continue
            new = [i if p == o else p for p in cur]
            if ev.valid(new):
                v = ev.value(new)
                plans.append(Plan([o], [i], new, v, v - base, 0, 0.0))

    k2 = max(6, k // 2)
    cands2 = {p: c[:k2] for p, c in cands.items()}
    for o1, o2 in itertools.combinations(cur, 2):
        for i1 in cands2[ev.pos[o1]]:
            for i2 in cands2[ev.pos[o2]]:
                if i1 == i2 or not budget_ok([o1, o2], [i1, i2]):
                    continue
                new = [i1 if p == o1 else i2 if p == o2 else p for p in cur]
                if ev.valid(new):
                    v = ev.value(new)
                    plans.append(Plan([o1, o2], [i1, i2], new, v, v - base, 0, 0.0))
    return plans


def choose_plan(plans: list[Plan], ft: int, cfg: dict) -> tuple[Plan, list[Plan], bool]:
    thr = float(cfg.get("hit_threshold", 6))
    roll_thr = float(cfg.get("roll_threshold", 1.5))
    max_ft = int(cfg.get("max_free_transfers", 5))
    for p in plans:
        p.hits = max(0, len(p.transfers_in) - ft)
        p.score = p.gain - p.hits * thr
    ranked = sorted(plans, key=lambda p: p.score, reverse=True)
    best = ranked[0]
    roll = False
    if 0 < len(best.transfers_in) <= ft and best.gain < roll_thr * len(best.transfers_in) and ft < max_ft:
        roll = True
        best = next(p for p in plans if not p.transfers_in)
    # Gợi ý thay thế: tốt nhất cho mỗi số transfer + vài phương án 1 transfer khác
    alts: list[Plan] = []
    seen = {tuple(best.transfers_in)}
    for n in (1, 2):
        for p in ranked:
            if len(p.transfers_in) == n and tuple(p.transfers_in) not in seen:
                alts.append(p)
                seen.add(tuple(p.transfers_in))
                if sum(len(a.transfers_in) == n for a in alts) >= (4 if n == 1 else 2):
                    break
    return best, alts, roll


def build_squad(ev: Evaluator, table: pd.DataFrame, budget: int, start: list[int], gis: list[int] | None = None,
                k: int = 30, max_iter: int = 40) -> list[int]:
    """Tìm đội 15 người tốt nhất (gần đúng) với ngân sách: leo đồi bằng hoán đổi 1 người."""
    def score(s):
        if gis is None:
            return ev.value(s)
        return float(sum(ev.lineup(s, gi).xi_xp for gi in gis))

    cands = candidates(table, set(), k)
    cur = list(start)
    cur_score = score(cur)
    for _ in range(max_iter):
        spent = sum(ev.cost[p] for p in cur)
        best_move, best_score = None, cur_score
        for o in cur:
            for i in cands[ev.pos[o]]:
                if i in cur or spent - ev.cost[o] + ev.cost[i] > budget:
                    continue
                new = [i if p == o else p for p in cur]
                if not ev.valid(new):
                    continue
                s = score(new)
                if s > best_score + 1e-9:
                    best_move, best_score = new, s
        if best_move is None:
            break
        cur, cur_score = best_move, best_score
    return cur


def chip_advice(ev: Evaluator, sq: Squad, table: pd.DataFrame, chip_rules: list[dict], plan: Plan,
                next_gw: int, cfg: dict) -> list[dict]:
    thr = cfg.get("chip_thresholds") or {}
    used = {(n, g) for n, g in sq.chips_used}
    out = []
    budget = sq.total_budget
    for rule in chip_rules:
        name, start, stop = rule["name"], rule["start_event"], rule["stop_event"]
        if not (start <= next_gw <= stop):
            continue
        if any(n == name and start <= g <= stop for n, g in used):
            continue
        window = [i for i, g in enumerate(ev.gws) if g <= stop]
        if not window:
            continue
        gws_left = stop - next_gw + 1
        best_gi, best_gain, note = None, 0.0, ""
        if name == "bboost":
            gains = [(ev.lineup(plan.squad, gi).bench_xp, gi) for gi in window]
            best_gain, best_gi = max(gains)
            note = "tổng xP 4 dự bị"
            good = best_gain >= thr.get("bboost", 10)
        elif name == "3xc":
            gains = [(ev.xp[ev.lineup(plan.squad, gi).captain][gi], gi) for gi in window]
            best_gain, best_gi = max(gains)
            note = "xP captain (được nhân 3 thay vì 2)"
            good = best_gain >= thr.get("3xc", 9)
        elif name == "freehit":
            gains = []
            for gi in window:
                fh = build_squad(ev, table, budget, plan.squad, gis=[gi], max_iter=25)
                gains.append((ev.lineup(fh, gi).xi_xp - ev.lineup(plan.squad, gi).xi_xp, gi))
            best_gain, best_gi = max(gains)
            note = "xP tăng thêm trong GW đó so với đội hiện tại"
            good = best_gain >= thr.get("freehit", 12)
        elif name == "wildcard":
            wc = build_squad(ev, table, budget, plan.squad)
            best_gain = ev.value(wc) - plan.value
            best_gi = 0
            note = "xP 5 GW tăng thêm so với phương án transfer được gợi ý"
            good = best_gain >= thr.get("wildcard", 15)
        else:
            continue
        must_use = gws_left <= len(ev.gws) and not good
        out.append({
            "chip": name, "label": CHIP_LABEL.get(name, name), "stop_event": stop, "gws_left": gws_left,
            "best_gw": ev.gws[best_gi], "gain": round(float(best_gain), 1), "metric": note,
            "verdict": "nên dùng" if good else ("dùng trước khi mất" if must_use else "chưa cần"),
        })
    return out


def advise(table: pd.DataFrame, sq: Squad, gws: list[int], weights: list[float], cfg: dict,
           chip_rules: list[dict]) -> Advice:
    # Cầu thủ trong đội luôn phải có mặt trong bảng
    ev = Evaluator(table, gws, weights)
    plans = search_transfers(ev, sq, table, cfg)
    best, alts, roll = choose_plan(plans, sq.free_transfers, cfg)
    lineup = ev.lineup(best.squad, 0)
    chips = chip_advice(ev, sq, table, chip_rules, best, gws[0], cfg)
    return Advice(gws[0], gws, sq.free_transfers, plans[0].value, best, alts, roll, lineup, chips)
