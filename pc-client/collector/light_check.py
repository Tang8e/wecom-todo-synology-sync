# -*- coding: utf-8 -*-
"""轻量校对：每 30 分钟只做 SQL 聚合（COUNT/MAX），仅在发现迟到消息时触发滑动窗口全量。

窗口严格取 max(基准日, 当前时间 - 30天)，绝不扫基准日之前的数据。
平时几毫秒；只有「消息数增加但最大 send_time 未推进」（说明有补录的旧消息）
才触发一次近 30 天滑动窗口内的全量入队，耗时封顶。
"""
import datetime
import importlib.util
import sqlite3
import sys
import time
from pathlib import Path

BASE = Path(__file__).resolve().parent.parent
TOOLS = BASE / "collector" / "tools"
# TOOLS 必须在 BASE 之前，确保工具链自身的 config.py 优先
for p in (str(BASE), str(TOOLS)):
    if p not in sys.path:
        sys.path.insert(0, p)

_spec = importlib.util.spec_from_file_location("root_app_config", BASE / "config.py")
app_config = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(app_config)

import client
import pc_db
from export_wxwork_messages import _MESSAGE_TABLES, _load_config

STATE_KEY = ".light_check.json"
WINDOW_DAYS = 30.0


def _aggregate(db_path: Path, window_start: float) -> tuple[int, int]:
    conn = sqlite3.connect(str(db_path))
    try:
        count, max_ts = 0, 0
        for table in _MESSAGE_TABLES:
            try:
                c, m = conn.execute(
                    'SELECT COUNT(*), MAX(send_time) FROM "%s" WHERE send_time >= ?' % table,
                    (window_start,),
                ).fetchone()
                count += int(c or 0)
                max_ts = max(max_ts, int(m or 0))
            except sqlite3.Error:
                continue
        return count, max_ts
    finally:
        conn.close()


def main() -> int:
    cfg = _load_config()
    db_path = Path(cfg["decrypted_dir"]) / "message.db"
    if not db_path.is_file():
        return 0
    base_date = app_config.get_base_date()
    base_ts = 0.0
    if base_date:
        try:
            base_ts = datetime.datetime.strptime(base_date, "%Y-%m-%d").timestamp()
        except ValueError:
            base_ts = 0.0
    window_start = max(base_ts, time.time() - WINDOW_DAYS * 86400)
    count, max_ts = _aggregate(db_path, window_start)

    prev = pc_db.read_json(Path(pc_db.STATE) / STATE_KEY, {}) or {}
    triggered = False
    if prev and count > int(prev.get("count", 0)) and max_ts <= int(prev.get("max_send_time", 0)):
        # 迟到/补录消息：仅扫描近 30 天 ∩ 基准日后的滑动窗口
        triggered = bool(client.run_step(
            ["collector/sync_db_to_inbox.py", "--full-window",
             "--window-days", str(int(WINDOW_DAYS))],
            "window_full",
        ))
        count, max_ts = _aggregate(db_path, window_start)

    pc_db.write_json(Path(pc_db.STATE) / STATE_KEY, {
        "count": count,
        "max_send_time": max_ts,
        "window_start": window_start,
        "base_date": base_date,
        "checked_at": time.strftime("%Y-%m-%d %H:%M:%S"),
    })
    print("轻量校对：窗口起点 %s，count=%d, max_send_time=%d，触发全量=%s" % (
        datetime.datetime.fromtimestamp(window_start).strftime("%Y-%m-%d %H:%M"),
        count, max_ts, triggered))
    return 0


if __name__ == "__main__":
    sys.exit(main())
