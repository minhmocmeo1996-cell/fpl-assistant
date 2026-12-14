"""Lập kế hoạch chip: thử mọi cách xếp chip còn lại vào các GW trong tầm nhìn, chọn lịch có tổng xP cao nhất.

Mô hình hoá (ước lượng, cùng thước đo với optimizer: Σ trọng_số × xP đội hình tối ưu):
- Không Wildcard: đi theo phương án transfer được gợi ý (trừ hit nếu có).
- Wildcard ở GW đầu: không transfer, không hit; từ GW đó dùng đội Wildcard tối ưu cho các GW còn lại.
- Wildcard ở GW sau: trước đó chỉ dùng phương án transfer không hit tốt nhất; từ GW Wildcard dùng đội Wildcard.
- Free Hit: chỉ GW đó dùng đội tối ưu riêng cho GW đó; đội gốc giữ nguyên.
- Bench Boost: cộng xP 4 dự bị. Triple Captain: cộng thêm xP captain một lần nữa.
- Mỗi GW tối đa 1 chip. Chip hết hạn trong tầm nhìn luôn được xếp (dùng còn hơn mất);
  chip còn hạn sau tầm nhìn chỉ được xếp khi lợi ích ≥ ngưỡng trong config (không thì để dành).
Chưa tính transfer miễn phí ở các GW sau (cả hai phía đều bỏ qua), nên con số là ước lượng để so sánh.
"""

from __future__ import annotations

import itertools
from dataclasses import dataclass

import pandas as pd

from .optimizer import CHIP_LABEL, Evaluator, Plan, build_squad
from .squad import Squad

ORDER = ["wildcard", "freehit", "bboost", "3xc"]


@dataclass(frozen=True)
class Slot:
    name: str
    start: int
    stop: int


def available_slots(sq: Squad, chip_rules: list[dict], gws: list[int]) -> list[Slot]:
    used = list(sq.chips_used)
    out = []
    for r in chip_rules:
        s = Slot(r["name"], int(r["start_event"]), int(r["stop_event"]))
        if s.stop < gws[0] or s.start > gws[-1]:
            continue
        if any(n == s.name and s.start <= g <= s.stop for n, g in used):
            continue
        out.append(s)
    return sorted(out, key=lambda s: (s.start, ORDER.index(s.name) if s.name in ORDER else 9))


class ChipPlanner:
    def __init__(self, ev: Evaluator, sq: Squad, table: pd.DataFrame, chip_rules: list[dict],
                 rec: Plan, plans: list[Plan], cfg: dict):
        self.ev, self.sq, self.table, self.cfg = ev, sq, table, cfg
        self.n = len(ev.gws)
        self.rec = rec
        zero = [p for p in plans if p.hits == 0]
        self.safe = max(zero, key=lambda p: p.gain) if zero else rec
        self.slots = available_slots(sq, chip_rules, ev.gws)
        self.budget = sq.total_budget
        self._wc: dict[int, list[int]] = {}
        self._fh: dict[tuple, list[int]] = {}

    # ---- đội ----
    def wc_squad(self, gi: int) -> list[int]:
        if gi not in self._wc:
            start = self.rec.squad if gi == 0 else self.safe.squad
            self._wc[gi] = build_squad(self.ev, self.table, self.budget, start, gis=list(range(gi, self.n)),
                                       weighted=True)
        return self._wc[gi]

    def fh_squad(self, base: list[int], gi: int) -> list[int]:
        key = (tuple(sorted(base)), gi)
        if key not in self._fh:
            self._fh[key] = build_squad(self.ev, self.table, self.budget, base, gis=[gi], max_iter=25)
        return self._fh[key]

    @staticmethod
    def gi_of(sched: dict[Slot, int], name: str) -> int | None:
        return next((gi for s, gi in sched.items() if s.name == name), None)

    def path(self, sched: dict[Slot, int]) -> tuple[list[int], int, Plan | None]:
        """(đội gốc trước Wildcard, số hit, phương án transfer GW đầu)."""
        wc = self.gi_of(sched, "wildcard")
        if wc is None:
            return self.rec.squad, self.rec.hits, self.rec
        if wc == 0 or self.gi_of(sched, "freehit") == 0:
            # Wildcard ngay, hoặc Free Hit GW đầu (transfer tuần Free Hit bị hoàn lại) rồi Wildcard sau
            return list(self.sq.players), 0, None
        return self.safe.squad, 0, self.safe

    def squad_at(self, sched: dict[Slot, int], gi: int) -> list[int]:
        wc = self.gi_of(sched, "wildcard")
        pre, _, _ = self.path(sched)
        return self.wc_squad(wc) if wc is not None and gi >= wc else pre

    def total(self, sched: dict[Slot, int]) -> float:
        _, hits, _ = self.path(sched)
        by_gi = {gi: s.name for s, gi in sched.items()}
        tot = 0.0
        for gi in range(self.n):
            base = self.squad_at(sched, gi)
            chip = by_gi.get(gi)
            if chip == "freehit":
                pts = self.ev.lineup(self.fh_squad(base, gi), gi).xi_xp
            else:
                lu = self.ev.lineup(base, gi)
                pts = lu.xi_xp
                if chip == "bboost":
                    pts += lu.bench_xp
                elif chip == "3xc":
                    pts += self.ev.xp[lu.captain][gi]
            tot += self.ev.w[gi] * pts
        return tot - 4 * hits

    # ---- lập kế hoạch ----
    def window(self, s: Slot) -> list[int]:
        return [gi for gi, g in enumerate(self.ev.gws) if s.start <= g <= s.stop]

    def expiring(self, s: Slot) -> bool:
        return s.stop <= self.ev.gws[-1]

    def plan(self) -> dict:
        thr = self.cfg.get("chip_thresholds") or {}
        base_total = self.total({})
        singles: dict[Slot, dict[int, float]] = {}
        for s in self.slots:
            singles[s] = {gi: self.total({s: gi}) - base_total for gi in self.window(s)}

        options: list[list[int | None]] = []
        for s in self.slots:
            allowed = list(self.window(s))
            if not self.expiring(s):
                allowed = [gi for gi in allowed if singles[s][gi] >= float(thr.get(s.name, 10))]
            options.append([None, *allowed])

        scored = []
        for combo in itertools.product(*options):
            used = [gi for gi in combo if gi is not None]
            if len(used) != len(set(used)):
                continue
            # cùng loại chip (2 nửa mùa) không cùng nằm trong lịch nếu trùng tên → giữ khoá theo tên
            names = [s.name for s, gi in zip(self.slots, combo) if gi is not None]
            if len(names) != len(set(names)):
                continue
            sched = {s: gi for s, gi in zip(self.slots, combo) if gi is not None}
            scored.append((self.total(sched) - base_total, sched))
        scored.sort(key=lambda x: (-x[0], len(x[1])))
        # Chip hết hạn trong tầm nhìn: bắt buộc có trong lịch được chọn
        must = {s for s in self.slots if self.expiring(s)}
        valid = [(g, sc) for g, sc in scored if must <= set(sc)] or scored
        # Các lịch chênh nhau < tie xP coi như ngang nhau: ưu tiên dùng Free Hit/BB/TC muộn hơn (linh hoạt
        # với chấn thương, DGW/BGW), rồi tới xP cao hơn.
        tie = float(self.cfg.get("chip_tie_xp", 1.0))
        top = valid[0][0]
        flex = lambda sc: sum(gi for s, gi in sc.items() if s.name != "wildcard")  # noqa: E731
        best_gain, best = max((x for x in valid if x[0] >= top - tie), key=lambda x: (flex(x[1]), x[0]))

        gws = self.ev.gws
        chips = []
        for s in self.slots:
            gi = best.get(s)
            by_gw = {gws[k]: round(float(v), 1) for k, v in singles[s].items()}
            top_gi = max(singles[s], key=singles[s].get) if singles[s] else None
            if gi is not None:
                verdict = f"dùng ngay GW{gws[gi]}" if gi == 0 else f"để dành tới GW{gws[gi]}"
            else:
                verdict = "giữ cho sau" if not self.expiring(s) else "chưa cần"
            use_gi = gi if gi is not None else top_gi
            chips.append({
                "chip": s.name, "label": CHIP_LABEL.get(s.name, s.name), "start_event": s.start,
                "stop_event": s.stop, "gws_left": s.stop - gws[0] + 1, "expiring": self.expiring(s),
                "planned_gw": gws[gi] if gi is not None else None,
                "best_gw": gws[use_gi] if use_gi is not None else None,
                "gain": round(float(singles[s].get(use_gi, 0.0)), 1) if use_gi is not None else 0.0,
                "by_gw": by_gw, "use_now": gi == 0, "verdict": verdict,
                "metric": "xP 5 GW (có trọng số) tăng thêm so với không dùng chip",
            })

        alt = []
        seen = {tuple(sorted(self.named(best).items()))}
        for g, sc in scored:
            key = tuple(sorted(self.named(sc).items()))
            if key in seen or not (must <= set(sc)):
                continue
            seen.add(key)
            alt.append({"schedule": self.named(sc), "gain": round(float(g), 1),
                        "delta": round(float(g - best_gain), 1)})
            if len(alt) >= 4:
                break

        out = {
            "horizon": gws,
            "baseline_xp": round(float(base_total), 1),
            "best": {"schedule": self.named(best), "gain": round(float(best_gain), 1)},
            "best_raw_gain": round(float(top), 1), "tie_xp": tie,
            "alternatives": alt,
            "chips": chips,
        }
        wc = self.gi_of(best, "wildcard")
        _, _, pre = self.path(best)
        if wc is not None and wc > 0 and pre is not None and pre.transfers_in:
            out["pre_wildcard"] = {"gw": gws[0], "out": pre.transfers_out, "in": pre.transfers_in,
                                   "gain": round(float(pre.gain), 1)}
        if wc is not None:
            out["wildcard_squad"] = self.draft(self.wc_squad(wc), wc, compare=list(self.sq.players))
        fh = self.gi_of(best, "freehit")
        if fh is not None:
            out["freehit_squad"] = self.draft(self.fh_squad(self.squad_at(best, fh), fh), fh,
                                              compare=self.squad_at(best, fh))
        return out

    def named(self, sched: dict[Slot, int]) -> dict[str, int]:
        return {s.name: self.ev.gws[gi] for s, gi in sorted(sched.items(), key=lambda x: x[1])}

    def draft(self, squad: list[int], gi: int, compare: list[int]) -> dict:
        lu = self.ev.lineup(squad, gi)
        cost = sum(self.ev.cost[p] for p in squad)
        return {
            "gw": self.ev.gws[gi], "squad": squad, "xi": lu.xi, "bench": lu.bench, "captain": lu.captain,
            "vice": lu.vice, "xi_xp": round(lu.xi_xp, 1), "cost": int(cost), "bank_left": int(self.budget - cost),
            "out": [p for p in compare if p not in squad], "in": [p for p in squad if p not in compare],
        }


def chip_plan(ev: Evaluator, sq: Squad, table: pd.DataFrame, chip_rules: list[dict], rec: Plan,
              plans: list[Plan], cfg: dict) -> dict:
    planner = ChipPlanner(ev, sq, table, chip_rules, rec, plans, cfg)
    if not planner.slots:
        return {"horizon": ev.gws, "best": {"schedule": {}, "gain": 0.0}, "alternatives": [], "chips": []}
    return planner.plan()
