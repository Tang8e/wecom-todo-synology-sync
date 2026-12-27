# -*- coding: utf-8 -*-
"""服务端持久化：所有记录只写在映射目录 server/data/todo.db（SQLite），事务安全、跨进程安全。"""
import json
import os
import tempfile
import threading
import time
from datetime import datetime
from pathlib import Path

from . import config as cfg
from . import db, marker

RAW_FILE = db.RAW_FILE
TODOS_FILE = db.TODOS_FILE
STATE_FILE = db.STATE_FILE
LOG_FILE = cfg.DATA_DIR / "server.log"

_LOCK = db._LOCK
_EVENT_HOOK = None
init_db = db.init_db
migrate_if_needed = db.migrate_if_needed
backup_to = db.backup_to
read_json = db.read_json
atomic_write_json = db.atomic_write_json
load_raw = db.load_raw
load_todos = db.load_todos
load_state = db.load_state


def set_event_hook(cb) -> None:
    """由 server.py 注入 SSE 广播回调（避免模块循环依赖）。"""
    global _EVENT_HOOK
    _EVENT_HOOK = cb


def _emit(kind: str, seq: int) -> None:
    if _EVENT_HOOK is not None:
        try:
            _EVENT_HOOK(kind, seq)
        except Exception:
            pass


def now_str() -> str:
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S")


def log(msg: str) -> None:
    """只记时间、条数、状态与错误码，绝不记录聊天正文、标记或密钥。"""
    line = "[%s] %s\n" % (now_str(), msg)
    try:
        cfg.DATA_DIR.mkdir(parents=True, exist_ok=True)
        if LOG_FILE.exists() and LOG_FILE.stat().st_size > 1024 * 1024:
            tail = LOG_FILE.read_text(encoding="utf-8", errors="replace")[-256 * 1024:]
            LOG_FILE.write_text(tail, encoding="utf-8")
        with open(LOG_FILE, "a", encoding="utf-8") as f:
            f.write(line)
    except OSError:
        pass
    try:
        print(line.strip(), flush=True)
    except UnicodeEncodeError:
        pass


def due_time_of(item: dict) -> str:
    return str(item.get("due_time") or "").strip()[:19]


def sort_key(item: dict) -> tuple:
    """待办排序：先按待完成时间降序，没有待完成时间的按采集时间降序（三端一致）。"""
    due = due_time_of(item)
    return (1 if due else 0, due, str(item.get("time") or ""), str(item.get("date") or ""))


def display_text(item: dict) -> str:
    """显示格式：完成时间 事项（未设置时间时仅显示事项）。"""
    due = due_time_of(item)
    text = str(item.get("text") or "").strip()
    return (due + " " + text).strip() if due else text


def suppressed_entry(mark: str, cm: str = "", suppressed: dict | None = None) -> dict | None:
    """按 mark 或 content_mark 查询「已编辑/已删除」抑制表。"""
    s = suppressed if suppressed is not None else load_state().get("suppressed_marks", {})
    if mark and mark in s:
        return s[mark]
    if cm:
        for entry in s.values():
            if isinstance(entry, dict) and entry.get("content_mark") and entry["content_mark"] == cm:
                return entry
    return None


def next_seq(state: dict) -> int:
    state["seq"] = int(state.get("seq", 0)) + 1
    return state["seq"]


def update_seen_seq(seq: int, base_date: str = "") -> int:
    """记录「已查看」进度（只增不减）；按基准日分组，避免不同基准日的端互相误清提示。"""
    seq = max(0, int(seq or 0))
    with _LOCK:
        state = load_state()
        # 已查看进度不能超过服务端当前最大 seq，否则重置后的新待办会被误判为已查看
        seq = min(seq, int(state.get("seq", 0)))
        if base_date:
            grouped = dict(state.get("seen_by_base_date") or {})
            prev = int(grouped.get(base_date, 0))
            seen = max(prev, seq)
            if seen > prev:
                grouped[base_date] = seen
                state["seen_by_base_date"] = grouped
                atomic_write_json(STATE_FILE, state)
        else:
            prev = int(state.get("seen_seq", 0))
            seen = max(prev, seq)
            if seen > prev:
                state["seen_seq"] = seen
                atomic_write_json(STATE_FILE, state)
        _emit("seen", seen)
        return seen


def add_raw_messages(messages: list) -> dict:
    """按 mark 与正文特征值 mc1 去重写入原始聊天记录。

    群晖端已有同正文特征值的聊天记录 → 视为同一条，不重复入库、不重复整理；
    返回 accepted / duplicates / rejected / pending。
    """
    with _LOCK:
        raw = load_raw()
        state = load_state()
        records = raw["records"]
        seen_content = {
            str(r.get("content_mark") or marker.content_mark_of_record(r))
            for r in records.values()
        }
        suppressed = state.get("suppressed_marks", {})
        deepseek_sent = state.get("deepseek_sent", {})
        sent_content = {
            str(v.get("cm") or "") for v in deepseek_sent.values()
            if isinstance(v, dict) and v.get("cm")
        }
        accepted = duplicates = rejected = suppressed_hits = 0
        for msg in messages:
            mark = str(msg.get("mark") or "").strip()
            cm = str(msg.get("content_mark") or "").strip() or marker.content_mark_of_record(msg)
            if not mark or mark in records or cm in seen_content:
                duplicates += 1
                continue
            entry = suppressed_entry(mark, cm, suppressed)
            # 编辑/删除过的聊天记录，或曾经发给 DeepSeek 的记录，再次采集时不再入库待整理
            no_triage = bool(
                (entry and entry.get("deleted"))
                or mark in deepseek_sent
                or (cm and cm in sent_content)
            )
            if no_triage:
                suppressed_hits += 1
            seq = next_seq(state)
            records[mark] = {
                "mark": mark,
                "content_mark": cm,
                "id": str(msg.get("id") or mark),
                "client_id": str(msg.get("client_id") or ""),
                "channel": str(msg.get("channel") or ""),
                "session": str(msg.get("session") or ""),
                "sender": str(msg.get("sender") or ""),
                "content": str(msg.get("content") or ""),
                "time": str(msg.get("time") or ""),
                "date": str(msg.get("date") or "")[:10],
                "triaged": no_triage,
                "sent_to_deepseek": no_triage,
                "received_at": now_str(),
                "seq": seq,
            }
            seen_content.add(cm)
            accepted += 1
        max_raw = cfg.get_merge_config()["max_raw_messages"]
        if len(records) > max_raw:
            keep = list(records.keys())[-max_raw:]
            records = {k: records[k] for k in keep}
            raw["records"] = records
        atomic_write_json(RAW_FILE, raw)
        atomic_write_json(STATE_FILE, state)
        pending = sum(1 for r in records.values() if not r.get("triaged"))
        return {
            "accepted": accepted,
            "duplicates": duplicates,
            "rejected": rejected,
            "suppressed": suppressed_hits,
            "pending": pending,
            "seq": state["seq"],
        }


def pending_messages(max_messages: int) -> list:
    """取最近（最新）的 max_messages 条未整理且未发送过 DeepSeek 的记录。"""
    with _LOCK:
        raw = load_raw()
        sent = load_state().get("deepseek_sent", {})
        out = []
        for rec in raw["records"].values():
            if (rec.get("triaged") or rec.get("sent_to_deepseek")
                    or str(rec.get("mark") or "") in sent):
                continue
            out.append(rec)
        return out[-max_messages:] if max_messages > 0 else out


def mark_sent_to_deepseek(marks: set) -> None:
    """写前账本：调用 DeepSeek 之前先持久化已发送标记，重启/重连后绝不重复发送。"""
    with _LOCK:
        raw = load_raw()
        state = load_state()
        ts = time.time()
        ledger = state["deepseek_sent"]
        for m in marks:
            rec = raw["records"].get(m)
            if rec:
                rec["sent_to_deepseek"] = True
                rec["sent_at"] = now_str()
            ledger[str(m)] = {"ts": ts, "cm": str(rec.get("content_mark") or "") if rec else ""}
        if len(ledger) > 50000:
            keys = sorted(ledger, key=lambda k: ledger[k].get("ts", 0))[-50000:]
            state["deepseek_sent"] = {k: ledger[k] for k in keys}
        atomic_write_json(RAW_FILE, raw)
        atomic_write_json(STATE_FILE, state)


def mark_triaged(marks: set) -> None:
    with _LOCK:
        raw = load_raw()
        for m in marks:
            if m in raw["records"]:
                raw["records"][m]["triaged"] = True
        atomic_write_json(RAW_FILE, raw)


def assign_seq_to_items(items: list) -> int:
    """为新增待办分配递增分发序号，返回当前最大 seq。"""
    with _LOCK:
        state = load_state()
        for item in items:
            if not item.get("seq"):
                item["seq"] = next_seq(state)
        atomic_write_json(STATE_FILE, state)
        _emit("todos", state["seq"])
        return state["seq"]


def save_todos(items: list) -> None:
    with _LOCK:
        max_items = cfg.get_merge_config()["max_todos"]
        # 不允许空正文待办：入库前统一剔除
        items = [x for x in items if isinstance(x, dict) and str(x.get("text") or "").strip()]
        items.sort(key=sort_key, reverse=True)
        if len(items) > max_items:
            active = [x for x in items if not x.get("deleted") and not x.get("done")]
            other = [x for x in items if x.get("deleted") or x.get("done")]
            items = active + other[:max(0, max_items - len(active))]
            items.sort(key=sort_key, reverse=True)
        atomic_write_json(TODOS_FILE, {"items": items})
        _emit("todos", max((int(x.get("seq") or 0) for x in items), default=0))


def update_todo(mark: str, fields: dict, client_id: str, base_date: str = "") -> dict:
    """统一待办变更：勾选、编辑正文/完成时间、软删除与恢复，并写入覆盖表广播给所有端。

    编辑或删除过的标记同步写入 suppressed_marks，后续再次采集不再生成待办；
    删除时把对应原始记录标为已整理，避免重复发送 DeepSeek。
    """
    mark = str(mark or "").strip()
    fields = {k: v for k, v in (fields or {}).items() if v is not None}
    if not mark or not fields:
        return {"ok": False, "found": False, "mark": mark, "error": "缺少 mark 或变更字段"}
    if "text" in fields and not str(fields.get("text") or "").strip():
        return {"ok": False, "found": False, "mark": mark, "error": "待办正文不能为空"}
    with _LOCK:
        todos = load_todos()
        if base_date:
            target = next((x for x in todos["items"] if x.get("mark") == mark), None)
            if target and str(target.get("date") or str(target.get("time") or "")[:10]) < base_date:
                return {"ok": False, "found": False, "mark": mark, "error": "待办早于基准日"}
        raw = load_raw()
        state = load_state()
        ts = time.time()
        now = now_str()
        target = next((x for x in todos["items"] if x.get("mark") == mark), None)
        rec = raw["records"].get(mark)
        target_date = str((target or {}).get("date") or (rec or {}).get("date")
                          or str((target or {}).get("time") or (rec or {}).get("time") or "")[:10]
                          or now[:10])
        ov = dict(state["done_overrides"].get(mark) or {})
        ov.update({k: (str(v).strip()[:120] if k == "text" else v) for k, v in fields.items()})
        ov["ts"] = ts
        ov["client_id"] = str(client_id or "")
        ov["date"] = target_date
        state["done_overrides"][mark] = ov
        if len(state["done_overrides"]) > 5000:
            keys = sorted(state["done_overrides"], key=lambda k: state["done_overrides"][k].get("ts", 0))[-5000:]
            state["done_overrides"] = {k: state["done_overrides"][k] for k in keys}

        if ov.get("deleted") or "text" in fields or "due_time" in fields:
            sup = state["suppressed_marks"]
            entry = dict(sup.get(mark) or {})
            entry.update({
                "deleted": bool(ov.get("deleted", False)),
                "text": str(ov.get("text") or ""),
                "due_time": str(ov.get("due_time") or ""),
                "content_mark": str((rec or {}).get("content_mark") or entry.get("content_mark") or ""),
                "date": target_date,
                "ts": ts,
            })
            sup[mark] = entry
            if len(sup) > 5000:
                keys = sorted(sup, key=lambda k: sup[k].get("ts", 0))[-5000:]
                state["suppressed_marks"] = {k: sup[k] for k in keys}

        hit = False
        for item in todos["items"]:
            if item.get("mark") == mark:
                for k, v in fields.items():
                    item[k] = v
                if "deleted" in fields:
                    if fields["deleted"]:
                        if item.get("pre_delete_done") is None:
                            item["pre_delete_done"] = bool(item.get("done", False))
                        item["deleted_at"] = now
                    else:
                        item["deleted_at"] = ""
                        if "done" not in fields and item.get("pre_delete_done") is not None:
                            item["done"] = bool(item["pre_delete_done"])
                        item.pop("pre_delete_done", None)
                item["updated_at"] = now
                item["seq"] = next_seq(state)
                hit = True
                break
        if not hit:
            # 待办尚不存在时也要推进游标，让其他客户端收到覆盖（含删除/编辑）
            next_seq(state)
        # 状态覆盖绑定全局 seq，客户端按 since_seq 拉取，彻底消除两端时钟差导致的漏同步
        ov["seq"] = state["seq"]
        if ov.get("deleted") and mark in raw["records"]:
            raw["records"][mark]["triaged"] = True
            raw["records"][mark]["sent_to_deepseek"] = True
            atomic_write_json(RAW_FILE, raw)
        save_todos(todos["items"])
        atomic_write_json(STATE_FILE, state)
        _emit("todos", state["seq"])
        return {"ok": True, "found": hit, "mark": mark, "done": bool(ov.get("done", False)),
                "deleted": bool(ov.get("deleted", False)), "seq": state["seq"]}


def restore_todos(items: list, client_id: str = "", base_date: str = "") -> dict:
    """服务端重建后由客户端回推本地待办：按 mark 合并，保留勾选/编辑/完成时间。"""
    if not isinstance(items, list):
        return {"ok": False, "restored": 0, "error": "todos 必须是数组"}
    with _LOCK:
        todos = load_todos()
        raw = load_raw()
        state = load_state()
        by_mark = {str(x.get("mark")): dict(x) for x in todos["items"]
                   if isinstance(x, dict) and x.get("mark")}
        ts = time.time()
        now = now_str()
        restored = 0
        for row in items:
            if not isinstance(row, dict):
                continue
            mark = str(row.get("mark") or "").strip()
            if not mark:
                continue
            date = str(row.get("date") or str(row.get("time") or "")[:10])[:10]
            if base_date and date and date < base_date:
                continue
            text = str(row.get("text") or "").strip()[:120]
            if not text:
                # 不允许空正文待办（含已完成/已删除）
                continue
            incoming = {
                "id": str(row.get("id") or mark)[:200],
                "mark": mark,
                "content_mark": str(row.get("content_mark") or "")[:100],
                "source_msg_id": str(row.get("source_msg_id") or "")[:200],
                "text": text,
                "source": str(row.get("source") or "")[:120],
                "time": str(row.get("time") or "")[:40],
                "date": date,
                "due_time": str(row.get("due_time") or "")[:19],
                "done": bool(row.get("done", False)),
                "deleted": bool(row.get("deleted", False)),
                "deleted_at": str(row.get("deleted_at") or "")[:40],
                "pre_delete_done": row.get("pre_delete_done"),
                "origin": str(row.get("origin") or "server")[:40],
                "client_id": str(row.get("client_id") or client_id or "")[:80],
                "updated_at": str(row.get("updated_at") or now)[:40],
            }
            old = by_mark.get(mark)
            if old is None:
                incoming["seq"] = next_seq(state)
                by_mark[mark] = incoming
                restored += 1
            elif str(incoming["updated_at"]) > str(old.get("updated_at") or ""):
                incoming["seq"] = next_seq(state)
                by_mark[mark] = incoming
            elif not str(old.get("text") or "").strip():
                old["text"] = text
                old["seq"] = next_seq(state)
                by_mark[mark] = old
            cur = by_mark[mark]
            ov = dict(state["done_overrides"].get(mark) or {})
            ov.update({"done": bool(cur.get("done")), "deleted": bool(cur.get("deleted")),
                       "text": cur.get("text", ""), "due_time": cur.get("due_time", ""),
                       "date": date, "ts": ts, "seq": int(cur.get("seq") or state["seq"]),
                       "client_id": client_id})
            state["done_overrides"][mark] = ov
            if cur.get("deleted") or "text" in row or "due_time" in row:
                sup = state["suppressed_marks"]
                entry = dict(sup.get(mark) or {})
                entry.update({"deleted": bool(cur.get("deleted")), "text": cur.get("text", ""),
                              "due_time": cur.get("due_time", ""),
                              "content_mark": cur.get("content_mark") or entry.get("content_mark") or "",
                              "date": date, "ts": ts})
                sup[mark] = entry
            rec = raw["records"].get(mark)
            if rec:
                rec["triaged"] = True
                rec["sent_to_deepseek"] = True
        merged = sorted(by_mark.values(), key=sort_key, reverse=True)
        save_todos(merged)
        atomic_write_json(STATE_FILE, state)
        atomic_write_json(RAW_FILE, raw)
        return {"ok": True, "restored": restored, "total": len(merged), "seq": state["seq"]}


def set_done(mark: str, done: bool, client_id: str) -> dict:
    """勾选状态同步：兼容旧接口，统一走 update_todo。"""
    return update_todo(mark, {"done": bool(done)}, client_id)


def get_sync(since_seq: int = 0, since_ts: float = 0.0, client_id: str = "",
             base_date: str = "") -> dict:
    with _LOCK:
        state = load_state()
        # 服务端被重置后客户端游标可能超前，自动回退为全量，避免永久失联
        max_seq = max(int(state.get("seq", 0)), db.query_max_todo_seq())
        if since_seq > max_seq:
            since_seq = 0
        # 直接 SQL 条件查询：只读取该端基准日与游标之后的待办，不加载全表
        all_allowed = db.query_todo_marks(base_date) if base_date else None
        items = db.query_todos(base_date, since_seq)
        def _keep_ledger(k, v) -> bool:
            if not isinstance(v, dict):
                return False
            # 删除/软删除覆盖必须下发到所有端，不受基准日过滤影响
            if v.get("deleted"):
                return True
            d = str(v.get("date") or "")
            # 账本条目自带 date 时按日期过滤；历史条目无 date 时回退 todos 表 mark 关联
            return (d >= base_date) if d else (all_allowed is not None and str(k) in all_allowed)

        overrides = state["done_overrides"]
        suppressed_marks = state.get("suppressed_marks", {})
        if base_date:
            overrides = {k: v for k, v in overrides.items() if _keep_ledger(k, v)}
            suppressed_marks = {k: v for k, v in suppressed_marks.items() if _keep_ledger(k, v)}
        # done_overrides 全量下发（上限 5000 条、幂等）：任何游标/时钟状态下都能拿到最新勾选、编辑与删除
        overrides = state["done_overrides"]
        if client_id:
            clients = state["clients"]
            c = clients.get(client_id, {})
            c["last_seen"] = now_str()
            c["last_sync_seq"] = state["seq"]
            clients[client_id] = c
            atomic_write_json(STATE_FILE, state)
        counts = db.stats()
        return {
            "seq": state["seq"],
            "seen_seq": (int((state.get("seen_by_base_date") or {}).get(base_date, 0))
                         if base_date else int(state.get("seen_seq", 0))),
            "full": since_seq <= 0,
            "todos": items,
            "done_overrides": overrides,
            "suppressed_marks": suppressed_marks,
            "stats": {
                "raw_total": counts["raw_total"],
                "raw_pending": counts["raw_pending"],
                "todos_total": counts["todos_total"],
                "last_triage": state.get("last_triage", ""),
                "calls": state.get("calls", 0),
                "errors": state.get("errors", 0),
            },
            "server_time": now_str(),
        }


def add_manual_todo(item: dict) -> dict:
    """按标记合并一条手动添加待办；返回 added / duplicate / seq / todo。"""
    from . import merge
    with _LOCK:
        state = load_state()
        overrides = state.get("done_overrides", {})
        item = dict(item)
        if not marker.normalize_due_time(item.get("due_time")):
            # 没有明确完成时间时，服务端自动填写信息采集时间
            item["due_time"] = str(item.get("time") or "")[:16]
        ov = overrides.get(item.get("mark"), {})
        if ov.get("deleted"):
            # 已被用户删除的同标记待办，采集/补传时不再恢复
            return {"added": 0, "duplicate": 1, "seq": state["seq"], "todo": None}
        if ov.get("text"):
            item["text"] = ov["text"]
        if "due_time" in ov:
            item["due_time"] = ov["due_time"]
        records = load_raw()["records"]
        existing = load_todos()["items"]
        merged, stats = merge.merge_todos(existing, [item], set(records.keys()), raw_records=records,
                                          overrides=overrides)
        seq = assign_seq_to_items(merged)
        save_todos(merged)
        target = next((x for x in merged if x.get("mark") == item.get("mark")), None)
        log("手动待办：新增 %d, 同标记跳过 %d, 同内容跳过 %d" % (
            stats["added"], stats["duplicate_mark"], stats["duplicate_content"]))
        _emit("todos", seq)
        return {"added": stats["added"], "duplicate": stats["duplicate_mark"] + stats["duplicate_content"],
                "seq": seq, "todo": target}


def record_client_seen(client_id: str) -> None:
    with _LOCK:
        state = load_state()
        c = state["clients"].get(client_id, {})
        c["last_seen"] = now_str()
        state["clients"][client_id] = c
        atomic_write_json(STATE_FILE, state)


def record_triage_result(calls_delta: int = 1, error: str = "") -> None:
    with _LOCK:
        state = load_state()
        state["calls"] = int(state.get("calls", 0)) + calls_delta
        state["last_triage"] = now_str()
        if error:
            state["errors"] = int(state.get("errors", 0)) + 1
            state["last_error"] = str(error)[:300]
        atomic_write_json(STATE_FILE, state)
