"""Kiểm tra chất lượng dữ liệu trong DB. Thoát mã 1 nếu có kiểm tra FAIL.

Dùng: python scripts/db_report.py [đường_dẫn_db]
"""

from __future__ import annotations

import os
import sqlite3
import sys


def main(path: str) -> int:
    c = sqlite3.connect(path)
    q = lambda s: c.execute(s).fetchall()  # noqa: E731
    season = q("SELECT value FROM meta WHERE key='season_current'")[0][0]
    out: list[str] = []
    fails = 0

    def check(name: str, ok: bool, info: object = "") -> None:
        nonlocal fails
        fails += not ok
        out.append(f"{'PASS' if ok else 'FAIL'}  {name}  {info}")

    out.append(f"DB {os.path.getsize(path) / 1e6:.1f} MB, season {season}")

    types = q("SELECT DISTINCT typeof(expected_goals), typeof(selected_by_percent) FROM player_daily")
    check("Số thực lưu đúng kiểu REAL", all(t == ("real", "real") for t in types), types)

    fx = q(f"SELECT COUNT(*), SUM(finished), SUM(gw IS NULL) FROM fixtures WHERE season='{season}'")[0]
    check("Có đủ 380 trận", fx[0] == 380, f"tổng={fx[0]} đã đá={fx[1]} chưa xếp GW={fx[2]}")

    broken = q(f"""SELECT COUNT(*) FROM fixtures f WHERE season='{season}' AND finished=1
                  AND (SELECT COUNT(*) FROM team_fixture_xg v WHERE v.season=f.season
                       AND v.fixture_id=f.fixture_id) <> 2""")[0][0]
    check("Mỗi trận đã đá có xG cho cả 2 đội", broken == 0, f"thiếu={broken}")

    xg, goals = q("SELECT SUM(xg_for), SUM(goals_for) FROM team_fixture_xg")[0]
    ratio = (goals or 0) / xg if xg else 0
    check("Tổng bàn / tổng xG hợp lý (0.8–1.25)", 0.8 <= ratio <= 1.25, f"bàn={goals} xG={xg:.1f} tỉ lệ={ratio:.2f}")

    mismatch = q("""SELECT COUNT(*) FROM team_fixture_xg v
                    WHERE goals_for IS NOT NULL AND ABS(goals_for - (
                      SELECT SUM(pf.goals_scored) FROM player_fixture pf JOIN fixtures f
                        ON f.season=pf.season AND f.fixture_id=pf.fixture_id
                      WHERE pf.fixture_id=v.fixture_id AND pf.season=v.season
                        AND (CASE WHEN pf.was_home=1 THEN f.team_h ELSE f.team_a END)=v.team_id)) > 1""")[0][0]
    check("Bàn thắng cộng từ cầu thủ khớp tỉ số (lệch ≤1 do phản lưới)", mismatch == 0, f"trận lệch={mismatch}")

    out.append("")
    out.append("xG trung bình mỗi trận theo đội (công / thủ):")
    rows = q("""SELECT t.short_name, COUNT(*), ROUND(AVG(xg_for),2), ROUND(AVG(xg_against),2),
                       SUM(goals_for), SUM(goals_against)
                FROM team_fixture_xg v JOIN teams t ON t.season=v.season AND t.team_id=v.team_id
                GROUP BY v.team_id ORDER BY AVG(xg_for) - AVG(xg_against) DESC""")
    for r in rows:
        out.append(f"  {r[0]:<4} trận={r[1]:>2}  xG={r[2]:.2f}  xGA={r[3]:.2f}  BT={r[4]:>2}  BB={r[5]:>2}")

    out.append("")
    out.append("Chip: " + ", ".join(f"{n}(GW{a}-{b})" for n, a, b in
                                    q("SELECT name,start_event,stop_event FROM chip_rules ORDER BY start_event,name")))
    used = q("SELECT name, gw FROM my_chips ORDER BY gw")
    out.append("Chip bạn đã dùng: " + (", ".join(f"{n}@GW{g}" for n, g in used) or "chưa dùng chip nào"))
    last = q("SELECT gw, points, overall_rank, bank, value FROM my_gw ORDER BY gw DESC LIMIT 1")
    if last:
        gw, pts, rank, bank, value = last[0]
        out.append(f"Đội bạn GW{gw}: {pts} điểm, rank {rank:,}, bank £{bank / 10:.1f}m, giá trị £{value / 10:.1f}m")
    out.append("Status cầu thủ: " + ", ".join(f"{s}={n}" for s, n in q(
        "SELECT status, COUNT(*) FROM player_daily WHERE snapshot_date=(SELECT MAX(snapshot_date) FROM player_daily) GROUP BY status")))

    report = "\n".join(out)
    print(report)
    summary = os.environ.get("GITHUB_STEP_SUMMARY")
    if summary:
        with open(summary, "a", encoding="utf-8") as f:
            f.write("## Kiểm tra dữ liệu\n```\n" + report + "\n```\n")
    return 1 if fails else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1] if len(sys.argv) > 1 else "data/fpl.sqlite"))
