# -*- coding: utf-8 -*-
"""三端一致的待办显示、排序、软删除/编辑抑制与 DeepSeek 已发送账本（电脑端）。

新增可选字段（旧数据缺失时按默认值处理）：
  due_time          完成时间/待完成时间，格式 YYYY-MM-DD HH:MM，显示格式为「完成时间 事项」
  deleted           软删除标记，True 时进入「已删除」分区，可恢复回之前的位置
  deleted_at        删除时间
  pre_delete_done   删除前的勾选状态，恢复时还原
"""
import datetime as dt
import json
import os
import sys
import tempfile
import time
from pathlib import Path

BASE = Path(__file__).resolve().parent
if str(BASE) not in sys.path:
    sys.path.insert(0, str(BASE))
import marker
import pc_db

STATE = Path(__file__).resolve().parent / "state"
SUPPRESSED_FILE = STATE / ".suppressed_marks.json"
SENT_FILE = ".deepseek_sent.json"
MAX_LEDGER = 50000


def now_str() -> str:
    return dt.datetime.now().strftime("%Y-%m-%d %H:%M:%S")


def epoch_of(value) -> float:
    """把 epoch 秒/毫秒或 YYYY-MM-DD HH:MM:SS 转成 epoch 秒，失败返回 0。"""
    if value is None or value == "":
        return 0.0
    try:
        num = float(value)
        return num / 1000.0 if num > 1e12 else num
    except (TypeError, ValueError):
        pass
    try:
        return dt.datetime.strptime(str(value).strip()[:19], "%Y-%m-%d %H:%M:%S").timestamp()
    except ValueError:
        return 0.0


def bump_state_changed_at(item: dict) -> float:
    """本地状态变动时推进最后状态变动时间（严格递增，避免同秒重复仲裁失败）。"""
    old = epoch_of(item.get("state_changed_at"))
    val = max(time.time(), old + 0.001)
    item["state_changed_at"] = val
    item["updated_at"] = now_str()
    return val


def read_json(path, default):
    return pc_db.read_json(path, default)


def write_json(path, data) -> None:
    pc_db.write_json(path, data)


def normalize_due_time(raw) -> str:
    """把用户填写的完成时间规范成 YYYY-MM-DD HH:MM；留空返回空串。"""
    s = " ".join(str(raw or "").split()).strip()
    if not s:
        return ""
    today = dt.datetime.now().strftime("%Y-%m-%d")
    for fmt in ("%Y-%m-%d %H:%M:%S", "%Y-%m-%d %H:%M", "%Y/%m/%d %H:%M:%S",
                "%Y/%m/%d %H:%M", "%Y-%m-%d", "%Y/%m/%d"):
        try:
            return dt.datetime.strptime(s, fmt).strftime("%Y-%m-%d %H:%M")
        except ValueError:
            pass
    for fmt in ("%H:%M:%S", "%H:%M"):
        try:
            t = dt.datetime.strptime(s, fmt)
            return "%s %02d:%02d" % (today, t.hour, t.minute)
        except ValueError:
            pass
    return ""


def due_time_of(item: dict) -> str:
    return normalize_due_time(item.get("due_time")) or str(item.get("due_time") or "").strip()[:16]


def sort_key(item: dict) -> tuple:
    """先按待完成时间降序，没有待完成时间的按采集时间降序（与服务端/手机端一致）。"""
    due = due_time_of(item)
    return (1 if due else 0, due, str(item.get("time") or ""), str(item.get("date") or ""))


def display_text(item: dict) -> str:
    """显示格式：完成时间 事项；没有完成时间时只显示事项。"""
    due = due_time_of(item)
    text = str(item.get("text") or "").strip()
    return (due + " " + text).strip() if due else text


def split_items(items: list) -> tuple[list, list, list]:
    """分成待办、已完成、已删除三页，各页按统一规则排序。"""
    pending = [x for x in items if not x.get("deleted") and not x.get("done")]
    done = [x for x in items if not x.get("deleted") and x.get("done")]
    deleted = [x for x in items if x.get("deleted")]
    for group in (pending, done, deleted):
        group.sort(key=sort_key, reverse=True)
    return pending, done, deleted


def apply_overrides(items: list, overrides: dict) -> list:
    """把服务端下发的 done/text/due_time/deleted 覆盖逐条应用到待办列表。"""
    if not overrides:
        return items
    out = []
    for item in items:
        row = dict(item)
        mark = str(row.get("mark") or row.get("id") or "")
        ov = overrides.get(mark)
        if isinstance(ov, dict):
            local_at = epoch_of(row.get("state_changed_at"))
            ov_at = epoch_of(ov.get("state_changed_at"))
            if ov_at <= 0:
                ov_at = epoch_of(ov.get("ts"))  # 兼容旧账本
            if local_at > 0 and ov_at > 0 and ov_at <= local_at:
                out.append(row)
                continue
            row["state_changed_at"] = ov_at or local_at
            was_deleted = bool(row.get("deleted", False))
            if "done" in ov:
                row["done"] = bool(ov["done"])
            if "deleted" in ov:
                row["deleted"] = bool(ov["deleted"])
                if row["deleted"]:
                    if row.get("pre_delete_done") is None:
                        row["pre_delete_done"] = bool(row.get("done", False))
                    row["deleted_at"] = str(ov.get("deleted_at") or now_str())
                else:
                    row["deleted_at"] = ""
                    # 仅从「已删除」真正恢复且本批未下发 done 时才还原，避免覆盖同批 done 状态
                    if was_deleted and "done" not in ov and row.get("pre_delete_done") is not None:
                        row["done"] = bool(row["pre_delete_done"])
                    row.pop("pre_delete_done", None)
            if "text" in ov and ov["text"]:
                row["text"] = ov["text"]
            if "due_time" in ov and ov["due_time"]:
                row["due_time"] = ov["due_time"]
        out.append(row)
    return out


def load_suppressed() -> dict:
    data = read_json(SUPPRESSED_FILE, {})
    return data if isinstance(data, dict) else {}


def save_suppressed_entry(mark: str, fields: dict, content_mark: str = "") -> None:
    """记录用户编辑/删除过的标记，之后再次采集不生成待办。"""
    if not mark:
        return
    sup = load_suppressed()
    entry = dict(sup.get(mark) or {})
    entry.update({k: v for k, v in fields.items() if v is not None})
    entry["ts"] = dt.datetime.now().timestamp()
    if content_mark:
        entry["content_mark"] = content_mark
    sup[mark] = entry
    if len(sup) > MAX_LEDGER:
        keys = sorted(sup, key=lambda k: sup[k].get("ts", 0))[-MAX_LEDGER:]
        sup = {k: sup[k] for k in keys}
    write_json(SUPPRESSED_FILE, sup)


def is_suppressed(mark: str, content_mark: str = "", suppressed: dict | None = None) -> bool:
    sup = suppressed if suppressed is not None else load_suppressed()
    if mark and mark in sup:
        return True
    if content_mark:
        return any(str(v.get("content_mark") or "") == content_mark
                   for v in sup.values() if isinstance(v, dict))
    return False


def load_sent() -> dict:
    data = read_json(STATE / SENT_FILE, {})
    return data if isinstance(data, dict) else {}


def mark_sent(keys: list, content_marks: dict | None = None) -> None:
    """写前账本：发给 DeepSeek 之前先落盘，重启/重连后不重复发送。"""
    if not keys:
        return
    sent = load_sent()
    ts = dt.datetime.now().timestamp()
    for k in keys:
        if not k:
            continue
        sent[str(k)] = {"ts": ts, "cm": str((content_marks or {}).get(k, "") or "")}
    if len(sent) > MAX_LEDGER:
        keys_old = sorted(sent, key=lambda k: sent[k].get("ts", 0))[-MAX_LEDGER:]
        sent = {k: sent[k] for k in keys_old}
    write_json(STATE / SENT_FILE, sent)


def is_sent(mark: str, content_mark: str = "", sent: dict | None = None) -> bool:
    ledger = sent if sent is not None else load_sent()
    if mark and mark in ledger:
        return True
    if content_mark:
        return any(str(v.get("cm") or "") == content_mark
                   for v in ledger.values() if isinstance(v, dict))
    return False


def _similar_to_existing(item: dict, by_mark: dict) -> bool:
    """聊天待办近似正文去重（与服务端/手机端规则一致）。"""
    m = str(item.get("mark") or "")
    text = str(item.get("text") or "")
    t = str(item.get("time") or "")
    nx = marker.norm_text(text)
    if not nx:
        return False
    for old_m, old in by_mark.items():
        if old_m == m or not old_m.startswith("mk1:"):
            continue
        ny = marker.norm_text(old.get("text", ""))
        if not ny or abs(len(nx) - len(ny)) > max(4, int(0.25 * max(len(nx), len(ny)))):
            continue
        if nx == ny or marker.similar_content(text, old.get("text", ""), t, old.get("time", "")):
            return True
    return False


def merge_todo_items(current: list, incoming: list) -> list:
    """按 mark 合并待办：保留软删除与编辑字段；近似正文的聊天待办按一条消息算。"""
    by_mark = {}
    for row in list(current) + list(incoming):
        if not isinstance(row, dict):
            continue
        m = str(row.get("mark") or row.get("id") or "").strip()
        if not m:
            continue
        item = dict(row)
        item["mark"] = m
        item.setdefault("id", m)
        item.setdefault("due_time", "")
        item.setdefault("deleted", False)
        if m.startswith("mk1:") and _similar_to_existing(item, by_mark):
            continue
        old = by_mark.get(m)
        if old is None:
            by_mark[m] = item
            continue
        # 以最近更新的那一份为基准，但删除标记只在明确的较新变更中出现
        a = str(old.get("updated_at") or "")
        b = str(item.get("updated_at") or "")
        newer, older = (item, old) if b >= a else (old, item)
        merged = dict(older)
        for key, val in newer.items():
            if val not in ("", None) or key in ("due_time", "deleted", "deleted_at", "done"):
                merged[key] = val
        by_mark[m] = merged
    return sorted(by_mark.values(), key=sort_key, reverse=True)
