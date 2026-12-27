# -*- coding: utf-8 -*-
"""直接从解密后的企业微信 SQLite 读取基准日之后的聊天记录并入队到 client.db。

与旧的「导出 JSON → 读 JSON」链路字段完全等价：
复用 export_wxwork_messages._build_message 与 sync_to_inbox.normalize，
mark / mc1 / id / sender / session / time 逐项一致，不会触发重复 DeepSeek 调用。
基准日通过 SQL WHERE send_time >= ? 下推，历史消息不进内存、不生成中间 JSON。
"""
import argparse
import datetime
import importlib.util
import os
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
import pc_db
import todo_state
from export_wxwork_messages import (
    _MESSAGE_TABLES, _build_message, _load_config, _load_group_member_names,
    _load_user_map, discover_conversations,
)
from sync_to_inbox import INBOX_FILE, MAX_SEEN, STATE_FILE, normalize

TEXT_CONTENT_TYPES = {0, 2}


def _table_exists(conn, table: str) -> bool:
    try:
        conn.execute('SELECT 1 FROM "%s" LIMIT 1' % table).fetchone()
        return True
    except sqlite3.Error:
        return False


def _self_markers() -> tuple[set[str], set[str]]:
    data = pc_db.read_json(STATE_FILE.parent / ".self_markers.json", {}) or {}
    return set(data.get("ids", [])), set(data.get("names", []))


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--ignore-base-date", action="store_true", help="忽略基准日，读取全部历史消息")
    ap.add_argument("--full-window", action="store_true",
                    help="忽略 last_send_time 游标，按滑动窗口全量扫描（供轻量校对异常时捞迟到消息）")
    ap.add_argument("--window-days", type=float, default=30.0,
                    help="--full-window 的滑动窗口天数（默认 30），与基准日取较晚者")
    args = ap.parse_args()

    cfg = _load_config()
    decrypted_dir = cfg["decrypted_dir"]
    message_db = os.path.join(decrypted_dir, "message.db")
    if not os.path.isfile(message_db):
        raise SystemExit("解密消息库不存在：%s" % message_db)

    base_date = "" if args.ignore_base_date else app_config.get_base_date()
    base_ts = 0
    if base_date:
        try:
            base_ts = datetime.datetime.strptime(base_date, "%Y-%m-%d").timestamp()
        except ValueError:
            base_ts = 0

    state = pc_db.read_json(STATE_FILE, {}) or {}
    last_send_time = int(state.get("last_send_time", 0))
    # 日常只处理上次之后的新增量（回退 60 秒防同秒/延迟写入）；
    # 全量校对只扫近 N 天滑动窗口；两种情况都绝不越过基准日
    if args.full_window:
        effective_ts = max(base_ts, time.time() - max(0.0, args.window_days) * 86400)
    else:
        effective_ts = max(base_ts, last_send_time - 60)
    seen = set(state.get("seen_ids", []))
    inbox = pc_db.read_json(INBOX_FILE, {"pending": [], "updated_at": ""}) or {"pending": []}
    pending = inbox.get("pending", [])
    pending_ids = {str(x.get("id")) for x in pending}
    suppressed = todo_state.load_suppressed()
    sent_ledger = todo_state.load_sent()

    text_only = bool(app_config.get_collect().get("text_only", True))
    ignore_self = bool(app_config.get_collect().get("ignore_self_messages", True))
    self_ids, self_names = set(), set()
    if ignore_self:
        identity = app_config.resolve_self_identity()
        self_ids = set(identity["ids"])
        self_names = set(identity["names"])
        cache_ids, cache_names = _self_markers()
        self_ids |= cache_ids
        self_names |= cache_names
        if cfg.get("self_id") is not None:
            self_ids.add(str(cfg["self_id"]))

    conv_map = {c["conversation_id"]: c for c in discover_conversations(decrypted_dir)}
    user_map = _load_user_map(decrypted_dir)
    member_names = _load_group_member_names(decrypted_dir)
    self_id = cfg.get("self_id")

    added = filtered = self_filtered = 0
    max_send_time = last_send_time
    conn = sqlite3.connect(message_db)
    conn.row_factory = sqlite3.Row
    try:
        for table in _MESSAGE_TABLES:
            if not _table_exists(conn, table):
                continue
            sql = (
                'SELECT "%s" AS source_table, message_id, server_id, sequence, '
                "sender_id, conversation_id, content_type, send_time, flag, "
                "content, extra_content, local_extra_content "
                'FROM "%s" WHERE send_time >= ? '
                "ORDER BY send_time, sequence, message_id"
            ) % (table, table)
            for row in conn.execute(sql, (effective_ts,)):
                max_send_time = max(max_send_time, int(row["send_time"] or 0))
                rec = _build_message(row, conv_map, user_map, member_names, self_id)
                msg = normalize(rec, not ignore_self, text_only, self_ids, self_names)
                if not msg:
                    if ignore_self and (
                        rec.get("is_sent") is True
                        or str(rec.get("sender_id") or "") in self_ids
                        or rec.get("sender") in self_names
                    ):
                        self_filtered += 1
                    elif text_only:
                        filtered += 1
                    continue
                if base_date and msg["date"] and msg["date"] < base_date:
                    filtered += 1
                    continue
                if msg["id"] in seen or msg["id"] in pending_ids:
                    continue
                if (todo_state.is_suppressed(msg["mark"], msg["content_mark"], suppressed)
                        or todo_state.is_sent(msg["mark"], msg["content_mark"], sent_ledger)):
                    filtered += 1
                    continue
                pending.append(msg)
                pending_ids.add(msg["id"])
                added += 1
    finally:
        conn.close()

    seen.update(pending_ids)
    state["seen_ids"] = list(seen)[-MAX_SEEN:]
    state["last_send_time"] = max_send_time
    pc_db.write_json(STATE_FILE, state)
    pc_db.write_json(INBOX_FILE, {
        "pending": pending,
        "added": added,
        "updated_at": datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
    })
    print("直接 SQL 入队：本次新增 %d 条，待整理 %d 条，基准日=%s" % (
        added, len(pending), base_date or "不限"))
    return 0


if __name__ == "__main__":
    sys.exit(main())
