#!/usr/bin/env bash
# Lưu/khôi phục DB SQLite qua nhánh git `data` (quyết định D2).
# Nhánh `data` chỉ có 1 commit chứa fpl.sqlite.gz, mỗi lần push ghi đè để repo không phình.
#   pull: tải DB mới nhất về $FPL_DB_PATH (chưa có nhánh data thì bắt đầu DB trống)
#   push: kiểm tra toàn vẹn rồi ghi đè nhánh data
set -euo pipefail

DB="${FPL_DB_PATH:-data/fpl.sqlite}"
BRANCH="data"
FILE="fpl.sqlite.gz"

case "${1:-}" in
  pull)
    mkdir -p "$(dirname "$DB")"
    if git fetch --quiet --depth=1 origin "$BRANCH" 2>/dev/null; then
      git show "FETCH_HEAD:$FILE" | gunzip -c > "$DB"
      echo "Đã tải DB từ nhánh $BRANCH ($(du -h "$DB" | cut -f1))"
    else
      echo "Chưa có nhánh $BRANCH - bắt đầu DB mới"
    fi
    ;;
  push)
    if [ ! -s "$DB" ]; then
      echo "Không có DB để lưu"; exit 1
    fi
    python3 - "$DB" <<'PY'
import sqlite3, sys
r = sqlite3.connect(sys.argv[1]).execute("PRAGMA integrity_check").fetchone()[0]
if r != "ok":
    sys.exit(f"DB lỗi toàn vẹn: {r}")
PY
    TMP="$(mktemp)"
    gzip -9 -c "$DB" > "$TMP"
    BLOB="$(git hash-object -w "$TMP")"
    TREE="$(printf '100644 blob %s\t%s\n' "$BLOB" "$FILE" | git mktree)"
    COMMIT="$(git -c user.name='fpl-bot' -c user.email='fpl-bot@users.noreply.github.com' \
      commit-tree "$TREE" -m "DB snapshot $(date -u +%Y-%m-%dT%H:%MZ)")"
    git push --quiet --force origin "$COMMIT:refs/heads/$BRANCH"
    echo "Đã lưu DB lên nhánh $BRANCH ($(du -h "$TMP" | cut -f1) nén)"
    rm -f "$TMP"
    ;;
  *)
    echo "Dùng: $0 pull|push"; exit 2
    ;;
esac
