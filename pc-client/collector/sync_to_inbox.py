# -*- coding: utf-8 -*-
"""把企业微信本地导出目录里的新消息，规整成供 WorkBuddy 分析的 inbox.json。

用法：
    python sync_to_inbox.py --source-dir "C:\\path\\to\\data\\wxwork_export"

行为：
  1. 扫描 source-dir 下所有 *.json（兼容 export_wxwork_messages.py / wecom-reader 等导出格式）；
  2. 按消息 ID 去重，只把没进过队列的消息追加到 inbox.json 的 pending；
  3. 按 config.json 的 collect.ignore_self_messages（默认 true）忽略本账号发出的消息，
     包括群聊发言、群内回复与单聊回复（加 --include-self 可强制保留）；
  4. **只保留文本消息**：按 content_type 过滤（0 文本/混合、2 文本），并剔除图片路径占位、
     乱码转发和纯 URL；文件、图片、语音、通话、会议通知等非文本消息不入队（加 --include-all 可关闭）；
     同时按 config.json 的 base_date 只入队基准日及之后的消息（加 --ignore-base-date 可关闭）；
  5. 去重状态保存在 .sync_state.json，WorkBuddy 处理完 inbox.json 后清空 pending 即可；
  6. 不修改 source-dir 里的原始导出；raw 字段仅保留元信息，不含原始正文。
"""

import argparse
import hashlib
import json
import os
import re
import sys
import tempfile
from datetime import datetime
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent
if str(BASE_DIR) not in sys.path:
    sys.path.insert(0, str(BASE_DIR))
import config as app_config
import marker
import pc_db
import todo_state

STATE_DIR = BASE_DIR / "state"
INBOX_FILE = STATE_DIR / "inbox.json"
STATE_FILE = STATE_DIR / ".sync_state.json"
MAX_SEEN = 30000

# 企业微信导出中的纯文本消息类型：0 文本/混合，2 文本
TEXT_CONTENT_TYPES = {0, 2}
# 图片/文件消息常见的路径占位符
PATH_NOISE_RE = re.compile(
    r"(/storage/emulated/|/data/storage/|uploadTemp|thumbimage|midimage|_compress\.jpg)", re.I
)
URL_ONLY_RE = re.compile(r"^(https?://\S+\s*)+$", re.I)
# 错位解码/乱码转发常含韩文音节、兼容字母等字符
GARBLED_RE = re.compile(r"[\uac00-\ud7af\u3130-\u318f\u3100-\u312f\u1100-\u11ff]")
RAW_CONTENT_KEYS = {"content", "display_content", "text", "msg", "message", "extra_content", "local_extra_content", "raw"}


def is_readable_text(content: str) -> bool:
    """剔除图片路径占位、乱码转发与纯 URL，只保留可读文本。"""
    if not content or PATH_NOISE_RE.search(content) or URL_ONLY_RE.match(content.strip()):
        return False
    if GARBLED_RE.search(content):
        return False
    if len(content) > 60:
        cjk = sum(1 for c in content if "\u4e00" <= c <= "\u9fff")
        ascii_print = sum(1 for c in content if 32 <= ord(c) < 127)
        if cjk / len(content) < 0.25 and ascii_print / len(content) < 0.8:
            return False
    return True


atomic_write_json = pc_db.write_json
read_json = pc_db.read_json


def first(d: dict, *keys, default=""):
    for k in keys:
        if k in d and d[k] is not None and d[k] != "":
            return d[k]
    return default


def iter_records(obj):
    """从各种导出结构中递归找出消息记录字典。"""
    if isinstance(obj, dict):
        if any(k in obj for k in ("content", "text", "msg", "message", "display_content")):
            yield obj
            return
        for v in obj.values():
            yield from iter_records(v)
    elif isinstance(obj, list):
        for item in obj:
            yield from iter_records(item)


def _sender_value(rec: dict, *keys):
    val = first(rec, *keys, default="")
    if isinstance(val, dict):
        val = first(val, "name", "userid", "id", "nickname")
    return str(val or "").strip()


def collect_self_markers(source_dir: Path) -> tuple[set[str], set[str]]:
    """从导出数据里 is_sent=True 的消息反查本账号 sender_id 与群昵称。

    这样即便某批导出因目录切换导致 is_sent 丢失，也能凭历史标记准确识别自己。
    """
    ids, names = set(), set()
    for path in sorted(source_dir.rglob("*.json")):
        if path.name.startswith((".", "_")):
            continue
        data = read_json(path)
        if data is None:
            continue
        for rec in iter_records(data):
            if not isinstance(rec, dict) or rec.get("is_sent") is not True:
                continue
            sid = str(first(rec, "sender_id", "from_user_id", "userid", default="") or "").strip()
            if sid and sid.isdigit():
                ids.add(sid)
            sender = _sender_value(rec, "sender", "from", "from_user", "sender_name")
            if sender and sender != "我":
                names.add(sender)
    return ids, names


def load_self_markers(source_dir: Path, incremental: bool = False) -> tuple[set[str], set[str]]:
    """增量模式缓存自身账号标记，避免每轮重扫全部历史导出文件。"""
    cache = STATE_DIR / ".self_markers.json"
    if incremental:
        data = pc_db.read_json(cache, None)
        if isinstance(data, dict):
            return set(data.get("ids", [])), set(data.get("names", []))
    ids, names = collect_self_markers(source_dir)
    if incremental:
        pc_db.write_json(cache, {"ids": sorted(ids), "names": sorted(names)})
    return ids, names


def normalize(rec: dict, include_self: bool = False, text_only: bool = True,
              self_ids: set[str] | None = None, self_names: set[str] | None = None) -> dict:
    if not include_self:
        self_ids = self_ids or set()
        self_names = self_names or set()
        if rec.get("is_sent") is True:
            return None
        sid = str(first(rec, "sender_id", "from_user_id", "userid", default="") or "").strip()
        if sid and sid in self_ids:
            return None
        sender_check = _sender_value(rec, "sender", "from", "from_user", "sender_name")
        if sender_check == "我" or (sender_check and sender_check in self_names):
            return None

    if text_only and "content_type" in rec:
        try:
            if int(rec.get("content_type") or 0) not in TEXT_CONTENT_TYPES:
                return None
        except (TypeError, ValueError):
            return None

    content = first(rec, "display_content", "content", "text", "msg", "message")
    if isinstance(content, dict):
        content = first(content, "content", "text", "title", default=json.dumps(content, ensure_ascii=False))
    content = " ".join(str(content).split()).strip()
    content = marker.clean_content(content)
    if not content:
        return None
    if text_only and not is_readable_text(content):
        return None

    ts = first(rec, "msgtime", "send_time", "timestamp", "create_time", "time")
    if isinstance(ts, (int, float)) and ts > 1e11:
        ts = ts / 1000.0
    if isinstance(ts, (int, float)):
        time_str = datetime.fromtimestamp(ts).strftime("%Y-%m-%d %H:%M:%S")
    else:
        time_str = str(ts)

    sender = first(rec, "sender", "from", "from_user", "userid", "user_id", "nickname", "sender_name")
    if isinstance(sender, dict):
        sender = first(sender, "name", "userid", "id", "nickname")
    session = first(rec, "conversation", "chat_name", "session", "chat", "roomid", "conversation_id", "session_id", "group_name")
    if isinstance(session, dict):
        session = first(session, "name", "id", "chatid")

    cid = str(first(rec, "conversation_id", "chatid", "roomid", default=""))
    mid = first(rec, "msgid", "id", "local_id", "msg_id", "srv_id", "message_id", "server_id")
    if mid:
        mid = f"{cid}:{mid}" if cid else str(mid)
    else:
        seed = f"{time_str}|{sender}|{session}|{content}".encode("utf-8")
        mid = "h-" + hashlib.md5(seed).hexdigest()[:16]

    clean_raw = {k: v for k, v in rec.items() if k not in RAW_CONTENT_KEYS} if text_only else rec
    msg = {
        "id": str(mid),
        "time": time_str,
        "date": time_str[:10] if len(time_str) >= 10 and time_str[4] == "-" else "",
        "sender": str(sender),
        "session": str(session),
        "content": content,
        "channel": "pc_db",
        "channel_class": "wecom",
        "raw": clean_raw,
    }
    # 本地对原始聊天记录计算标记（与群晖服务端和手机端算法完全一致）
    msg["mark"] = marker.mark_of_record(msg)
    msg["content_mark"] = marker.content_mark_of_record(msg)
    return msg


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--source-dir", required=True, help="企业微信本地导出目录")
    ap.add_argument("--include-self", action="store_true", help="保留自己发送的消息（默认过滤）")
    ap.add_argument("--include-all", action="store_true", help="关闭文本清洗，保留所有类型消息（默认只留文本）")
    ap.add_argument("--ignore-base-date", action="store_true", help="忽略 config.json 的基准日，入库全部历史消息")
    ap.add_argument("--changed-list", default="", help="增量模式：仅扫描指定清单内的会话目录")
    args = ap.parse_args()
    text_only = not args.include_all
    incremental = bool(args.changed_list)

    source_dir = Path(args.source_dir)
    if not source_dir.is_dir():
        raise SystemExit(f"导出目录不存在：{source_dir}")

    changed_dirs = []
    if incremental:
        cl = read_json(Path(args.changed_list))
        changed_dirs = [Path(d) for d in (cl.get("changed_dirs", []) if isinstance(cl, dict) else [])]
        files = [d / "messages.json" for d in changed_dirs if (d / "messages.json").is_file()]
    else:
        files = [p for p in sorted(source_dir.rglob("*.json")) if not p.name.startswith((".", "_"))]

    state = read_json(STATE_FILE) or {}
    seen = set(state.get("seen_ids", []))
    inbox = read_json(INBOX_FILE) or {"pending": [], "updated_at": ""}
    pending = inbox.get("pending", [])
    pending_ids = {x["id"] for x in pending}
    # 已编辑/删除或已发给 DeepSeek 的记录，重采集时不再入队
    suppressed = todo_state.load_suppressed()
    sent_ledger = todo_state.load_sent()

    base_date = "" if args.ignore_base_date else app_config.get_base_date()
    ignore_self = not args.include_self and app_config.get_ignore_self_messages()
    self_ids, self_names = set(), set()
    if ignore_self:
        identity = app_config.resolve_self_identity()
        self_ids = set(identity["ids"])
        self_names = set(identity["names"])
        exp_ids, exp_names = load_self_markers(source_dir, incremental=incremental)
        self_ids |= exp_ids
        self_names |= exp_names
        print(f"忽略自己发送的消息：已识别账号ID {sorted(self_ids) or '无'}，昵称 {sorted(self_names) or '无'}")

    added = 0
    filtered = 0
    self_filtered = 0
    for path in files:
        if path.name.startswith((".", "_")):
            continue
        data = read_json(path)
        if data is None:
            continue
        for rec in iter_records(data):
            if not isinstance(rec, dict):
                continue
            msg = normalize(rec, not ignore_self, text_only, self_ids, self_names)
            if not msg:
                if ignore_self and (
                    rec.get("is_sent") is True
                    or str(first(rec, "sender_id", "from_user_id", "userid", default="") or "").strip() in self_ids
                    or _sender_value(rec, "sender", "from", "from_user", "sender_name") in self_names
                    or _sender_value(rec, "sender", "from", "from_user", "sender_name") == "我"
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

    seen.update(pending_ids)
    state["seen_ids"] = list(seen)[-MAX_SEEN:]
    atomic_write_json(STATE_FILE, state)
    atomic_write_json(INBOX_FILE, {
        "pending": pending,
        "added": added,
        "updated_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
    })
    if ignore_self:
        print(f"已忽略自己发出的消息共 {self_filtered} 条")
    if text_only:
        print(f"文本清洗：过滤非文本/图片路径/乱码/纯URL 共 {filtered} 条")
    print(f"新增 {added} 条，待整理 {len(pending)} 条 -> {INBOX_FILE}")


if __name__ == "__main__":
    main()
