# -*- coding: utf-8 -*-
"""电脑端手动添加待办（浮窗「＋」或命令行 --add）。

手动待办没有对应的原始聊天记录，因此本地生成独立的 manual: 标记，
与聊天记录标记 mk1: 分开；合并时同样执行「相同标记不合并」。
在线时写入群晖并分发到其他客户端；离线时立即写入本机 todos.json，
并暂存 state/manual_outbox.json，恢复在线后按原标记补传、不会重复。
"""
import datetime as dt
import json
import os
import sys
import tempfile
from pathlib import Path

BASE = Path(__file__).resolve().parent
if str(BASE) not in sys.path:
    sys.path.insert(0, str(BASE))
import marker
import pc_db
import sync_client
import todo_state

STATE = BASE / "state"
TODOS = STATE / "todos.json"
OUTBOX = STATE / "manual_outbox.json"
MAX_OUTBOX = 500


def now_str() -> str:
    return dt.datetime.now().strftime("%Y-%m-%d %H:%M:%S")


def read_json(path, default):
    return pc_db.read_json(path, default)


def write_json(path, data) -> None:
    pc_db.write_json(path, data)


def build_todo(text: str, source: str = "手动添加", due_time: str = "") -> dict:
    text = " ".join(marker.clean_content(text).split()).strip()[:120]
    if not text:
        raise ValueError("待办内容不能为空")
    now = now_str()
    client_id = sync_client.server_config()["client_id"]
    mark = marker.make_manual_mark(client_id, text, now)
    return {
        "id": mark,
        "mark": mark,
        "source_msg_id": "",
        "text": text,
        "source": source or "手动添加",
        "time": now,
        "date": now[:10],
        "due_time": marker.normalize_due_time(due_time) or now[:16],
        "done": False,
        "deleted": False,
        "origin": "manual",
        "client_id": client_id,
        "seq": 0,
        "updated_at": now,
    }


def merge_local(todo: dict) -> bool:
    """按标记写入本机 todos.json；相同标记不合并，返回是否新增。"""
    data = read_json(TODOS, {"items": []})
    items = data.get("items", []) if isinstance(data, dict) else []
    mark = todo["mark"]
    if any(str(x.get("mark")) == mark for x in items):
        return False
    items.append(todo)
    items.sort(key=todo_state.sort_key, reverse=True)
    write_json(TODOS, {"items": items})
    return True


def flush_outbox() -> int:
    """把离线期间创建的手动待办按原标记补传到群晖。"""
    outbox = read_json(OUTBOX, [])
    if not isinstance(outbox, list) or not outbox:
        return 0
    ok = 0
    keep = []
    for todo in outbox:
        try:
            sync_client.post_manual_todo(todo)
            ok += 1
        except Exception:
            keep.append(todo)
    write_json(OUTBOX, keep[-MAX_OUTBOX:])
    return ok


def add_todo(text: str, source: str = "手动添加",
             due_time: str = "") -> tuple[bool, str, dict | None]:
    todo = build_todo(text, source, due_time)
    created = merge_local(todo)
    online, detail = sync_client.probe()
    if online:
        try:
            flush_outbox()
            sync_client.post_manual_todo(todo)
            # 顺带拉取其他客户端的待办分发（按标记合并，不重复）
            sync = sync_client.sync_todos(full=False)
            known = set(read_json(STATE / ".known_marks.json", []))
            known.update(str(x.get("mark")) for x in sync.get("todos", []) if isinstance(x, dict))
            known.update(str(x.get("mark")) for x in read_json(TODOS, {"items": []}).get("items", []))
            merged, stats = sync_client.merge_todos_by_mark(
                read_json(TODOS, {"items": []}).get("items", []),
                sync.get("todos", []), known, sync.get("done_overrides", {})
            )
            write_json(TODOS, {"items": merged})
            return True, ("已添加并同步到群晖" if created else "该待办已存在（相同标记未重复合并）"), todo
        except Exception as e:
            msg = "已写入本机，群晖同步失败：%s（将自动补传）" % str(e)[:100]
    else:
        msg = "已写入本机（群晖离线，恢复后自动补传）"
    outbox = read_json(OUTBOX, [])
    if not isinstance(outbox, list):
        outbox = []
    if not any(x.get("mark") == todo["mark"] for x in outbox):
        outbox.append(todo)
    write_json(OUTBOX, outbox[-MAX_OUTBOX:])
    return True, msg, todo
