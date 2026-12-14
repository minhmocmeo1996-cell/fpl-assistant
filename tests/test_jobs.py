from datetime import datetime, timezone

from conftest import MANAGER_ID, FakeClient, make_bootstrap

from fpl import db
from fpl.ingest.bootstrap import season_from_bootstrap
from fpl.jobs import pending_gws, run_daily, run_gw, status

NOW = datetime(2026, 8, 23, 2, 15, tzinfo=timezone.utc)


def one(conn, sql, *args):
    return conn.execute(sql, args).fetchone()


def test_season_from_bootstrap():
    assert season_from_bootstrap(make_bootstrap()) == "2026-27"


def test_daily_ingests_everything(conn):
    res, _ = run_daily(FakeClient(), conn, MANAGER_ID, now=NOW)
    assert res.season == "2026-27" and res.gw == 2
    assert one(conn, "SELECT COUNT(*) FROM player_daily")[0] == 3
    saka = one(conn, "SELECT * FROM player_daily WHERE player_id = 1")
    assert saka["snapshot_date"] == "2026-08-23"
    assert saka["now_cost"] == 100
    assert isinstance(saka["expected_goals"], float) and saka["expected_goals"] == 0.85
    assert saka["selected_by_percent"] == 12.5
    assert one(conn, "SELECT position FROM players WHERE player_id = 2")[0] == "FWD"
    assert one(conn, "SELECT COUNT(*) FROM fixtures")[0] == 2
    assert one(conn, "SELECT COUNT(*) FROM chip_rules")[0] == 2
    assert one(conn, "SELECT team_name FROM my_entry_daily")[0] == "Minhmy"
    assert one(conn, "SELECT active_chip FROM my_gw WHERE gw = 2")[0] == "wildcard"
    assert one(conn, "SELECT is_captain FROM my_picks WHERE gw = 2 AND player_id = 1")[0] == 1
    assert one(conn, "SELECT COUNT(*) FROM my_transfers")[0] == 1
    assert db.get_meta(conn, "tracking_start_gw:2026-27") == "2"


def test_daily_is_idempotent_same_day(conn):
    run_daily(FakeClient(), conn, MANAGER_ID, now=NOW)
    run_daily(FakeClient(), conn, MANAGER_ID, now=NOW)
    assert one(conn, "SELECT COUNT(*) FROM player_daily")[0] == 3
    assert one(conn, "SELECT COUNT(*) FROM my_picks")[0] == 2


def test_daily_next_day_adds_snapshot_keeps_tracking_start(conn):
    run_daily(FakeClient(), conn, MANAGER_ID, now=NOW)
    later = FakeClient(make_bootstrap(current=3, finished_upto=2))
    run_daily(later, conn, MANAGER_ID, now=NOW.replace(day=24))
    assert one(conn, "SELECT COUNT(DISTINCT snapshot_date) FROM player_daily")[0] == 2
    assert db.get_meta(conn, "tracking_start_gw:2026-27") == "2"


def test_daily_without_manager(conn):
    res, _ = run_daily(FakeClient(), conn, None, now=NOW)
    assert "manager" in res.detail
    assert one(conn, "SELECT COUNT(*) FROM my_entry_daily")[0] == 0


def test_gw_first_run_backfills_then_noop(conn):
    client = FakeClient()
    _, boot = run_daily(client, conn, MANAGER_ID, now=NOW)
    assert pending_gws(conn, boot) == [1]

    res = run_gw(client, conn, boot, MANAGER_ID)
    assert res.detail["fixture_rows"] == 3
    assert one(conn, "SELECT COUNT(*) FROM player_gw_live WHERE gw = 1")[0] == 1
    assert one(conn, "SELECT COUNT(*) FROM player_past_season")[0] == 1
    # GW1 < tracking_start (GW2) → không lấy picks quá khứ (requirement: không backfill tracking)
    assert "picks:1" not in client.calls
    assert pending_gws(conn, boot) == []

    calls_before = len(client.calls)
    res2 = run_gw(client, conn, boot, MANAGER_ID)
    assert res2.detail["action"] == "không có GW mới"
    assert len(client.calls) == calls_before


def test_gw_new_finished_gw_fetches_picks(conn):
    client = FakeClient()
    _, boot = run_daily(client, conn, MANAGER_ID, now=NOW)
    run_gw(client, conn, boot, MANAGER_ID)
    boot2 = make_bootstrap(current=3, finished_upto=2)
    res = run_gw(client, conn, boot2, MANAGER_ID)
    assert res.detail["pending"] == [2]
    assert "picks:2" in client.calls and "live:2" in client.calls


def test_gw_skips_missing_players(conn):
    boot = make_bootstrap()
    boot["elements"].append({**boot["elements"][0], "id": 77})
    client = FakeClient(boot)
    res = run_gw(client, conn, boot, None)
    assert res.detail["missing"] == 1


def test_team_fixture_xg_view(conn):
    client = FakeClient()
    _, boot = run_daily(client, conn, MANAGER_ID, now=NOW)
    run_gw(client, conn, boot, MANAGER_ID)
    rows = {r["team_id"]: r for r in conn.execute("SELECT * FROM team_fixture_xg WHERE fixture_id = 10")}
    # Đội nhà (ARS) = Saka 0.90 + Saliba 0.30; đội khách (AVL) = Watkins 0.70
    assert round(rows[1]["xg_for"], 2) == 1.20 and round(rows[1]["xg_against"], 2) == 0.70
    assert rows[1]["goals_for"] == 2 and rows[2]["goals_for"] == 1
    assert rows[2]["opponent_id"] == 1


def test_status(conn):
    run_daily(FakeClient(), conn, MANAGER_ID, now=NOW)
    s = status(conn)
    assert s["counts"]["player_daily"] == 3 and s["snapshot_days"] == 1
