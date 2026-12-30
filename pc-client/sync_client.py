# -*- coding: utf-8 -*-
"""电脑端 ↔ 群晖服务端 mTLS HTTPS 同步客户端（仅用标准库）。

双向证书认证：
  - 客户端用 ca.crt 校验服务端证书（含主机名/SAN 校验）；
  - 客户端携带 pc-client.crt / pc-client.key 供服务端校验；
  - 全部数据经 TLS 1.2+ 加密传输。
"""
import datetime as dt
import json
import os
import ssl
import sys
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

BASE = Path(__file__).resolve().parent
if str(BASE) not in sys.path:
    sys.path.insert(0, str(BASE))
import config as app_config
import marker
import pc_db
import todo_state

STATE = BASE / "state"
CURSOR_FILE = STATE / ".sync_cursor.json"
LOG_FILE = STATE / "sync_client.log"


def log(msg: str) -> None:
    STATE.mkdir(parents=True, exist_ok=True)
    line = "[%s] %s\n" % (dt.datetime.now().strftime("%Y-%m-%d %H:%M:%S"), msg)
    try:
        with open(LOG_FILE, "a", encoding="utf-8") as f:
            f.write(line)
    except OSError:
        pass
    try:
        print(line.strip())
    except UnicodeEncodeError:
        pass


def load_cursor() -> dict:
    return pc_db.read_json(CURSOR_FILE, {"since_seq": 0, "since_ts": 0.0})


def save_cursor(cursor: dict) -> None:
    pc_db.write_json(CURSOR_FILE, cursor)


def server_config() -> dict:
    s = app_config.get_server()
    cert_dir = BASE / str(s.get("cert_dir") or "certs")
    return {
        "enabled": bool(s.get("enabled", True)),
        "base_url": str(s.get("base_url") or "").strip().rstrip("/"),
        "client_id": str(s.get("client_id") or "pc-client")[:80],
        "connect_timeout": float(s.get("connect_timeout", 2.5)),
        "timeout": float(s.get("timeout", 12)),
        "ca": str(cert_dir / str(s.get("ca_file") or "ca.crt")),
        "cert": str(cert_dir / str(s.get("cert_file") or "pc-client.crt")),
        "key": str(cert_dir / str(s.get("key_file") or "pc-client.key")),
    }


def build_ssl_context(sc: dict) -> ssl.SSLContext:
    for k in ("ca", "cert", "key"):
        if not Path(sc[k]).is_file():
            raise FileNotFoundError("证书缺失：%s（先运行 server/tools/gen_certs.py）" % sc[k])
    ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
    ctx.minimum_version = ssl.TLSVersion.TLSv1_2
    ctx.check_hostname = True
    ctx.verify_mode = ssl.CERT_REQUIRED
    ctx.load_verify_locations(cafile=sc["ca"])
    ctx.load_cert_chain(certfile=sc["cert"], keyfile=sc["key"])
    return ctx


def call_api(sc: dict, method: str, path: str, body: dict | None = None,
             timeout: float | None = None) -> dict:
    url = sc["base_url"] + path
    if not url.startswith("https://"):
        raise ValueError("群晖服务端地址必须以 https:// 开头")
    ctx = build_ssl_context(sc)
    data = json.dumps(body, ensure_ascii=False).encode("utf-8") if body is not None else None
    headers = {"Content-Type": "application/json; charset=utf-8"} if data else {}
    req = urllib.request.Request(url, data=data, headers=headers, method=method)
    with urllib.request.urlopen(req, timeout=timeout or sc["timeout"], context=ctx) as resp:
        return json.loads(resp.read().decode("utf-8", errors="replace"))


def probe(timeout: float | None = None) -> tuple[bool, str]:
    sc = server_config()
    if not sc["enabled"] or not sc["base_url"]:
        return False, "服务端连接未启用"
    try:
        r = call_api(sc, "GET", "/api/health", timeout=timeout or sc["connect_timeout"])
        return bool(r.get("ok")), "群晖在线（seq=%s）" % r.get("seq", 0)
    except (ssl.SSLError, urllib.error.URLError, TimeoutError, OSError, ValueError) as e:
        return False, "%s: %s" % (type(e).__name__, str(e)[:120])


def push_messages(messages: list) -> dict:
    sc = server_config()
    base_date = app_config.get_base_date()
    if base_date:
        messages = [m for m in messages
                    if str(m.get("date") or str(m.get("time") or "")[:10]) >= base_date]
    return call_api(sc, "POST", "/api/messages", {
        "client_id": sc["client_id"], "base_date": base_date, "messages": messages,
    })


def sync_todos(full: bool = True) -> dict:
    sc = server_config()
    cur = {"since_seq": 0, "since_ts": 0.0} if full else load_cursor()
    q = urllib.parse.urlencode({
        "since_seq": cur.get("since_seq", 0),
        "since_ts": cur.get("since_ts", 0.0),
        "client_id": sc["client_id"],
        "base_date": app_config.get_base_date(),
    })
    r = call_api(sc, "GET", "/api/sync?" + q)
    if r.get("ok"):
        save_cursor({"since_seq": r.get("seq", 0), "since_ts": dt.datetime.now().timestamp()})
        pc_db.write_json(STATE / ".seen_seq.json", {"seen_seq": int(r.get("seen_seq", 0))})
    return r


def load_seen_seq() -> int:
    return int(pc_db.read_json(STATE / ".seen_seq.json", {}).get("seen_seq", 0))


def post_seen(seq: int) -> dict:
    """上报已查看进度：任一端查看后，另一端据此清除新待办提示。"""
    sc = server_config()
    return call_api(sc, "POST", "/api/seen", {
        "client_id": sc["client_id"], "seq": max(0, int(seq or 0)),
        "base_date": app_config.get_base_date(),
    })


def post_restore_todos(items: list) -> dict:
    """服务端重建后回推本地已有待办（按 mark 合并，保留勾选/编辑状态）。"""
    sc = server_config()
    return call_api(sc, "POST", "/api/todos/restore", {
        "client_id": sc["client_id"], "base_date": app_config.get_base_date(),
        "todos": items,
    })


def post_manual_todo(todo: dict) -> dict:
    sc = server_config()
    return call_api(sc, "POST", "/api/todos/manual", {
        "client_id": sc["client_id"],
        "mark": todo.get("mark", ""),
        "text": todo.get("text", ""),
        "source": todo.get("source", "手动添加"),
        "time": todo.get("time", ""),
        "date": todo.get("date", ""),
        "due_time": todo.get("due_time", ""),
    })


def post_done(mark: str, done: bool, state_changed_at=None) -> dict:
    sc = server_config()
    body = {"client_id": sc["client_id"], "mark": mark, "done": bool(done),
            "base_date": app_config.get_base_date()}
    if state_changed_at is not None:
        body["state_changed_at"] = float(state_changed_at)
    return call_api(sc, "POST", "/api/todos/state", body)


def post_todo_update(mark: str, fields: dict, state_changed_at=None) -> dict:
    """统一推送勾选/编辑/完成时间/软删除与恢复到群晖。"""
    sc = server_config()
    body = {"client_id": sc["client_id"], "mark": mark,
            "base_date": app_config.get_base_date()}
    body.update(fields)
    if state_changed_at is not None:
        body["state_changed_at"] = float(state_changed_at)
    return call_api(sc, "POST", "/api/todos/update", body)


def post_todos_sync(items: list) -> dict:
    """同步前上传本机全部待办内容、状态及最后状态变动时间，由服务端按时间合并账本。"""
    sc = server_config()
    base_date = app_config.get_base_date()
    rows = []
    for x in items:
        if not isinstance(x, dict) or not str(x.get("text") or "").strip():
            continue
        d = str(x.get("date") or str(x.get("time") or "")[:10])[:10]
        if base_date and d and d < base_date:
            continue
        rows.append({
            "id": str(x.get("id") or x.get("mark") or ""),
            "mark": str(x.get("mark") or x.get("id") or ""),
            "content_mark": str(x.get("content_mark") or ""),
            "source_msg_id": str(x.get("source_msg_id") or ""),
            "text": str(x.get("text") or "").strip()[:120],
            "source": str(x.get("source") or ""),
            "time": str(x.get("time") or ""),
            "date": d,
            "due_time": str(x.get("due_time") or ""),
            "done": bool(x.get("done", False)),
            "deleted": bool(x.get("deleted", False)),
            "deleted_at": str(x.get("deleted_at") or ""),
            "pre_delete_done": x.get("pre_delete_done"),
            "origin": str(x.get("origin") or ""),
            "updated_at": str(x.get("updated_at") or ""),
            "state_changed_at": todo_state.epoch_of(x.get("state_changed_at"))
                                or todo_state.epoch_of(x.get("updated_at")),
        })
    return call_api(sc, "POST", "/api/todos/sync", {
        "client_id": sc["client_id"], "base_date": base_date, "todos": rows,
    })


def _similar_to_existing(item: dict, by_mark: dict) -> bool:
    """聊天待办近似正文去重（与服务端/手机端规则一致）。"""
    m = str(item.get("mark") or "")
    text = str(item.get("text") or "")
    t = str(item.get("time") or "")
    for old_m, old in by_mark.items():
        if old_m == m or not marker.is_chat_mark(old_m):
            continue
        if marker.similar_content(text, old.get("text", ""), t, old.get("time", "")):
            return True
    return False


def merge_todos_by_mark(local_items: list, incoming_items: list,
                        known_marks: set, done_overrides: dict | None = None,
                        known_content_marks: set | None = None) -> tuple[list, dict]:
    """按标记与正文特征值合并：相同 mk1 或相同 mc1 视为同一待办，不重复合并。

    与服务端 server/core/merge.py 规则一致。
    """
    # 先对本地已有聊天待办做一次近似正文去重，清理历史重复
    local_items = todo_state.merge_todo_items(local_items, [])
    by_mark = {}
    by_content = {}
    for item in local_items:
        if isinstance(item, dict) and item.get("mark"):
            m = str(item["mark"])
            row = dict(item)
            by_mark[m] = row
            cm = str(row.get("content_mark") or "")
            if cm:
                by_content[cm] = m
    stats = {"added": 0, "duplicate_mark": 0, "duplicate_content": 0,
             "unmatched_mark": 0, "suppressed_deleted": 0, "duplicate_similar": 0}
    suppressed = todo_state.load_suppressed()
    for item in incoming_items:
        if not isinstance(item, dict):
            continue
        m = str(item.get("mark") or "").strip()
        if not m:
            stats["unmatched_mark"] += 1
            continue
        # 聊天记录标记必须匹配本地原始记录；正文特征值匹配也视为同一条原始记录（跨端来源）
        cm = str(item.get("content_mark") or "") if marker.is_chat_mark(m) else ""
        if (marker.is_chat_mark(m) and m not in known_marks
                and not (cm and known_content_marks and cm in known_content_marks)):
            stats["unmatched_mark"] += 1
            continue
        # 本机已删除的标记/内容，即使服务端重推也不再恢复
        if todo_state.is_suppressed(m, cm, suppressed):
            sup_entry = suppressed.get(m) or next(
                (v for v in suppressed.values() if isinstance(v, dict)
                 and v.get("content_mark") and v["content_mark"] == cm), {}
            )
            if sup_entry.get("deleted"):
                stats["suppressed_deleted"] += 1
                continue
        if m in by_mark:
            # 相同标记：绝不合并、不覆盖正文
            stats["duplicate_mark"] += 1
            continue
        if cm and cm in by_content:
            # 相同消息内容特征值：视为同一待办
            stats["duplicate_content"] += 1
            continue
        if marker.is_chat_mark(m) and _similar_to_existing(item, by_mark):
            # 同一通知在不同群/相隔几秒转发，正文几乎一致 → 按一条消息算
            stats["duplicate_similar"] = stats.get("duplicate_similar", 0) + 1
            continue
        row = dict(item)
        row["id"] = m
        row["mark"] = m
        if cm:
            row["content_mark"] = cm
            by_content[cm] = m
        row.setdefault("done", False)
        row.setdefault("due_time", "")
        row.setdefault("deleted", False)
        row["state_changed_at"] = (todo_state.epoch_of(item.get("state_changed_at"))
                                   or todo_state.epoch_of(item.get("updated_at")))
        by_mark[m] = row
        stats["added"] += 1
    # 勾选/编辑/软删除状态同步（按最后状态变动时间仲裁，不参与待办内容合并）
    for m, ov in (done_overrides or {}).items():
        if not isinstance(ov, dict) or m not in by_mark:
            continue
        local_at = todo_state.epoch_of(by_mark[m].get("state_changed_at"))
        ov_at = todo_state.epoch_of(ov.get("state_changed_at"))
        if ov_at <= 0:
            ov_at = todo_state.epoch_of(ov.get("ts"))  # 兼容旧账本
        if local_at > 0 and ov_at > 0 and ov_at <= local_at:
            continue
        for key in ("done", "deleted", "text", "due_time", "deleted_at", "pre_delete_done"):
            if key in ov:
                # 勾选等非编辑操作带的空 text/due_time 覆盖，不得清空本地正文或完成时间
                if key in ("text", "due_time") and not str(ov[key] or "").strip():
                    continue
                by_mark[m][key] = ov[key]
        by_mark[m]["state_changed_at"] = ov_at or local_at
        if by_mark[m].get("deleted"):
            by_mark[m].setdefault("pre_delete_done", bool(by_mark[m].get("done", False)))
    return sorted(by_mark.values(), key=todo_state.sort_key, reverse=True), stats
