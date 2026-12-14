-- Schema FPL Assistant. Mọi bảng dữ liệu giải đấu có cột season (vd '2026-27').
-- Cột số thực khai báo REAL: SQLite tự chuyển chuỗi số của FPL ("1.23") thành số.

CREATE TABLE IF NOT EXISTS meta (
  key   TEXT PRIMARY KEY,
  value TEXT
);

CREATE TABLE IF NOT EXISTS teams (
  season TEXT NOT NULL,
  team_id INTEGER NOT NULL,
  code INTEGER,
  name TEXT,
  short_name TEXT,
  strength INTEGER,
  strength_overall_home INTEGER,
  strength_overall_away INTEGER,
  strength_attack_home INTEGER,
  strength_attack_away INTEGER,
  strength_defence_home INTEGER,
  strength_defence_away INTEGER,
  PRIMARY KEY (season, team_id)
);

CREATE TABLE IF NOT EXISTS players (
  season TEXT NOT NULL,
  player_id INTEGER NOT NULL,
  code INTEGER,
  web_name TEXT,
  first_name TEXT,
  second_name TEXT,
  team_id INTEGER,
  position TEXT,             -- GK / DEF / MID / FWD
  element_type INTEGER,
  updated_at TEXT,
  PRIMARY KEY (season, player_id)
);

CREATE TABLE IF NOT EXISTS gameweeks (
  season TEXT NOT NULL,
  gw INTEGER NOT NULL,
  name TEXT,
  deadline_utc TEXT,
  finished INTEGER,
  data_checked INTEGER,
  is_previous INTEGER,
  is_current INTEGER,
  is_next INTEGER,
  average_entry_score INTEGER,
  highest_score INTEGER,
  most_captained INTEGER,
  chip_plays TEXT,           -- JSON
  PRIMARY KEY (season, gw)
);

CREATE TABLE IF NOT EXISTS chip_rules (
  season TEXT NOT NULL,
  chip_id INTEGER NOT NULL,
  name TEXT,
  start_event INTEGER,
  stop_event INTEGER,
  PRIMARY KEY (season, chip_id)
);

CREATE TABLE IF NOT EXISTS fixtures (
  season TEXT NOT NULL,
  fixture_id INTEGER NOT NULL,
  gw INTEGER,                -- NULL = chưa xếp lịch (hoãn)
  kickoff_utc TEXT,
  team_h INTEGER,
  team_a INTEGER,
  team_h_difficulty INTEGER,
  team_a_difficulty INTEGER,
  team_h_score INTEGER,
  team_a_score INTEGER,
  started INTEGER,
  finished INTEGER,
  finished_provisional INTEGER,
  updated_at TEXT,
  PRIMARY KEY (season, fixture_id)
);
CREATE INDEX IF NOT EXISTS ix_fixtures_gw ON fixtures (season, gw);

-- Snapshot hằng ngày từ bootstrap-static: giá, sở hữu, dòng chuyển nhượng, chấn thương, chỉ số cộng dồn.
CREATE TABLE IF NOT EXISTS player_daily (
  season TEXT NOT NULL,
  snapshot_date TEXT NOT NULL,   -- ngày UTC lúc chụp
  player_id INTEGER NOT NULL,
  captured_at TEXT,
  gw_current INTEGER,
  now_cost INTEGER,              -- x10, vd 105 = £10.5m
  cost_change_event INTEGER,
  cost_change_start INTEGER,
  selected_by_percent REAL,
  transfers_in_event INTEGER,
  transfers_out_event INTEGER,
  transfers_in INTEGER,
  transfers_out INTEGER,
  status TEXT,                   -- a / d / i / s / u / n
  chance_of_playing_this_round INTEGER,
  chance_of_playing_next_round INTEGER,
  news TEXT,
  news_added TEXT,
  form REAL,
  points_per_game REAL,
  ep_this REAL,
  ep_next REAL,
  total_points INTEGER,
  event_points INTEGER,
  minutes INTEGER,
  starts INTEGER,
  goals_scored INTEGER,
  assists INTEGER,
  clean_sheets INTEGER,
  goals_conceded INTEGER,
  saves INTEGER,
  bonus INTEGER,
  bps INTEGER,
  expected_goals REAL,
  expected_assists REAL,
  expected_goal_involvements REAL,
  expected_goals_conceded REAL,
  influence REAL,
  creativity REAL,
  threat REAL,
  ict_index REAL,
  defensive_contribution INTEGER,
  PRIMARY KEY (season, snapshot_date, player_id)
);
CREATE INDEX IF NOT EXISTS ix_player_daily_player ON player_daily (season, player_id, snapshot_date);

-- Thống kê từng trận của từng cầu thủ (element-summary.history). Double GW = 2 dòng.
CREATE TABLE IF NOT EXISTS player_fixture (
  season TEXT NOT NULL,
  player_id INTEGER NOT NULL,
  fixture_id INTEGER NOT NULL,
  gw INTEGER,
  kickoff_utc TEXT,
  opponent_team INTEGER,
  was_home INTEGER,
  team_h_score INTEGER,
  team_a_score INTEGER,
  minutes INTEGER,
  starts INTEGER,
  total_points INTEGER,
  goals_scored INTEGER,
  assists INTEGER,
  clean_sheets INTEGER,
  goals_conceded INTEGER,
  own_goals INTEGER,
  penalties_saved INTEGER,
  penalties_missed INTEGER,
  yellow_cards INTEGER,
  red_cards INTEGER,
  saves INTEGER,
  bonus INTEGER,
  bps INTEGER,
  influence REAL,
  creativity REAL,
  threat REAL,
  ict_index REAL,
  clearances_blocks_interceptions INTEGER,
  recoveries INTEGER,
  tackles INTEGER,
  defensive_contribution INTEGER,
  expected_goals REAL,
  expected_assists REAL,
  expected_goal_involvements REAL,
  expected_goals_conceded REAL,
  value INTEGER,
  selected INTEGER,
  transfers_balance INTEGER,
  transfers_in INTEGER,
  transfers_out INTEGER,
  PRIMARY KEY (season, player_id, fixture_id)
);
CREATE INDEX IF NOT EXISTS ix_player_fixture_gw ON player_fixture (season, gw);
CREATE INDEX IF NOT EXISTS ix_player_fixture_fixture ON player_fixture (season, fixture_id);

-- Tổng điểm từng GW từ event/{gw}/live (đã cộng cả Double GW), kèm diễn giải điểm.
CREATE TABLE IF NOT EXISTS player_gw_live (
  season TEXT NOT NULL,
  gw INTEGER NOT NULL,
  player_id INTEGER NOT NULL,
  total_points INTEGER,
  minutes INTEGER,
  bonus INTEGER,
  bps INTEGER,
  expected_goals REAL,
  expected_assists REAL,
  defensive_contribution INTEGER,
  in_dreamteam INTEGER,
  explain TEXT,                  -- JSON
  PRIMARY KEY (season, gw, player_id)
);

-- Tổng kết các mùa trước của cầu thủ (element-summary.history_past). Khóa theo code vì id đổi mỗi mùa.
CREATE TABLE IF NOT EXISTS player_past_season (
  player_code INTEGER NOT NULL,
  season_name TEXT NOT NULL,     -- vd '2025/26'
  start_cost INTEGER,
  end_cost INTEGER,
  total_points INTEGER,
  minutes INTEGER,
  starts INTEGER,
  goals_scored INTEGER,
  assists INTEGER,
  clean_sheets INTEGER,
  bonus INTEGER,
  expected_goals REAL,
  expected_assists REAL,
  expected_goal_involvements REAL,
  expected_goals_conceded REAL,
  defensive_contribution INTEGER,
  PRIMARY KEY (player_code, season_name)
);

-- ---------- Đội của bạn ----------
CREATE TABLE IF NOT EXISTS my_entry_daily (
  season TEXT NOT NULL,
  manager_id INTEGER NOT NULL,
  snapshot_date TEXT NOT NULL,
  team_name TEXT,
  summary_overall_points INTEGER,
  summary_overall_rank INTEGER,
  summary_event_points INTEGER,
  summary_event_rank INTEGER,
  current_event INTEGER,
  last_deadline_bank INTEGER,
  last_deadline_value INTEGER,
  last_deadline_total_transfers INTEGER,
  PRIMARY KEY (season, manager_id, snapshot_date)
);

CREATE TABLE IF NOT EXISTS my_gw (
  season TEXT NOT NULL,
  manager_id INTEGER NOT NULL,
  gw INTEGER NOT NULL,
  points INTEGER,
  total_points INTEGER,
  rank INTEGER,
  overall_rank INTEGER,
  bank INTEGER,
  value INTEGER,
  event_transfers INTEGER,
  event_transfers_cost INTEGER,
  points_on_bench INTEGER,
  active_chip TEXT,
  PRIMARY KEY (season, manager_id, gw)
);

CREATE TABLE IF NOT EXISTS my_chips (
  season TEXT NOT NULL,
  manager_id INTEGER NOT NULL,
  name TEXT NOT NULL,
  gw INTEGER NOT NULL,
  played_at TEXT,
  PRIMARY KEY (season, manager_id, name, gw)
);

CREATE TABLE IF NOT EXISTS my_past_seasons (
  manager_id INTEGER NOT NULL,
  season_name TEXT NOT NULL,
  total_points INTEGER,
  rank INTEGER,
  PRIMARY KEY (manager_id, season_name)
);

CREATE TABLE IF NOT EXISTS my_picks (
  season TEXT NOT NULL,
  manager_id INTEGER NOT NULL,
  gw INTEGER NOT NULL,
  player_id INTEGER NOT NULL,
  pick_position INTEGER,         -- 1–11 đá chính, 12–15 dự bị
  multiplier INTEGER,
  is_captain INTEGER,
  is_vice_captain INTEGER,
  PRIMARY KEY (season, manager_id, gw, player_id)
);

CREATE TABLE IF NOT EXISTS my_transfers (
  season TEXT NOT NULL,
  manager_id INTEGER NOT NULL,
  time TEXT NOT NULL,
  gw INTEGER,
  element_in INTEGER NOT NULL,
  element_in_cost INTEGER,
  element_out INTEGER NOT NULL,
  element_out_cost INTEGER,
  PRIMARY KEY (season, manager_id, time, element_in, element_out)
);

-- Thay đổi status/news của cầu thủ (ghi mỗi lần tick, chỉ khi có thay đổi).
CREATE TABLE IF NOT EXISTS player_status_log (
  season TEXT NOT NULL,
  player_id INTEGER NOT NULL,
  captured_at TEXT NOT NULL,
  status TEXT,
  chance_of_playing_next_round INTEGER,
  news TEXT,
  PRIMARY KEY (season, player_id, captured_at)
);

-- Dự đoán xP mới nhất trước deadline cho từng GW (để so với điểm thật sau vòng).
CREATE TABLE IF NOT EXISTS model_xp (
  season TEXT NOT NULL,
  gw INTEGER NOT NULL,
  player_id INTEGER NOT NULL,
  xp REAL,
  p60 REAL,
  created_at TEXT,
  PRIMARY KEY (season, gw, player_id)
);

-- Hàng đợi tin Telegram: tạo ra bởi các job, gửi khi không ở giờ yên lặng (trừ priority = 1).
CREATE TABLE IF NOT EXISTS alert_outbox (
  key TEXT PRIMARY KEY,
  created_at TEXT,
  priority INTEGER DEFAULT 0,
  text TEXT,
  sent_at TEXT
);

-- Việc cho tác vụ Claude định kỳ (B7). Claude viết bản tin vào outbox/<task_id>.md trên nhánh claude/outbox.
CREATE TABLE IF NOT EXISTS claude_tasks (
  task_id TEXT PRIMARY KEY,      -- vd 2026-27-gw16-pre_deadline
  type TEXT,                     -- pre_deadline / post_gw / midweek
  gw INTEGER,
  created_at TEXT,
  expires_at TEXT,
  reason TEXT,
  done_at TEXT
);

-- ---------- Vận hành ----------
CREATE TABLE IF NOT EXISTS job_state (
  job TEXT NOT NULL,
  key TEXT NOT NULL,
  done_at TEXT,
  detail TEXT,
  PRIMARY KEY (job, key)
);

-- xG ghi được / để thủng theo từng đội từng trận, cộng từ cầu thủ. Nền cho FDR tự tính (B4).
CREATE VIEW IF NOT EXISTS team_fixture_xg AS
WITH per_side AS (
  SELECT pf.season, pf.fixture_id,
         CASE WHEN pf.was_home = 1 THEN f.team_h ELSE f.team_a END AS team_id,
         pf.was_home,
         SUM(pf.expected_goals) AS xg,
         SUM(pf.goals_scored) AS goals
  FROM player_fixture pf
  JOIN fixtures f ON f.season = pf.season AND f.fixture_id = pf.fixture_id
  GROUP BY pf.season, pf.fixture_id, pf.was_home
)
SELECT f.season, f.gw, f.fixture_id, f.kickoff_utc,
       s.team_id, s.was_home,
       CASE WHEN s.was_home = 1 THEN f.team_a ELSE f.team_h END AS opponent_id,
       s.xg AS xg_for, o.xg AS xg_against,
       CASE WHEN s.was_home = 1 THEN f.team_h_score ELSE f.team_a_score END AS goals_for,
       CASE WHEN s.was_home = 1 THEN f.team_a_score ELSE f.team_h_score END AS goals_against
FROM per_side s
JOIN per_side o ON o.season = s.season AND o.fixture_id = s.fixture_id AND o.was_home <> s.was_home
JOIN fixtures f ON f.season = s.season AND f.fixture_id = s.fixture_id
WHERE f.finished = 1;
