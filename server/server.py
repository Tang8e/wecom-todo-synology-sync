# -*- coding: utf-8 -*-
"""群晖 Docker 服务端：双向证书认证（mTLS）+ HTTPS 加密传输 + 统一 DeepSeek 整理 + 分发。

启动：python /app/server.py
所有程序、配置、证书、记录都在 /app（群晖映射目录）内，容器镜像只提供 Python 运行环境。

接口（均为 HTTPS，必须携带由本 CA 签发的客户端证书）：
  GET  /api/health              健康检查
  POST /api/messages            客户端上报采集记录（含本地计算标记）
  GET  /api/sync?since_seq=N    获取待办分发与勾选状态同步
  GET  /api/events?since_seq=N  SSE 长连接：待办/状态/已查看变更即时推送（30秒心跳）
  POST /api/todos/manual        手动添加待办（manual: 标记，按标记去重并分发）
  POST /api/todos/sync          客户端上传待办内容与状态及最后变动时间，服务端按时间合并账本
  POST /api/todos/restore       兼容旧接口：回推本地待办（同 /api/todos/sync）
  POST /api/todos/state         同步某条待办的勾选（兼容旧接口）
  POST /api/todos/update        同步待办的勾选/编辑/完成时间/软删除与恢复
  POST /api/seen                上报已查看进度 seq（跨端清除新待办提示）
  POST /api/triage              手动触发一轮统一整理（需带 admin 证书）
  GET  /api/stats               运行统计（不含聊天正文）
"""
import collections
import datetime as dt
import hashlib
import json
import os
import queue
import socket
import ssl
import sys
import threading
import time
from datetime import datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

sys.path.insert(0, str(Path(__file__).resolve().parent))
from core import balance, config as cfg
from core import marker, merge, store, triage

_TRIAGE_LOCK = threading.Lock()
_RATE_LOCK = threading.Lock()
_RATE_HITS: dict[str, collections.deque] = {}
_EVENT_LOCK = threading.Lock()
_EVENT_QUEUES: set[queue.Queue] = set()
SSE_HEARTBEAT_SEC = 25.0
SSE_ALIVE_TTL_SEC = 150.0
SSE_CLEANUP_INTERVAL_SEC = 30.0
BACKUP_HOUR = 3
BACKUP_KEEP = 7
_SSE_ALIVE_LOCK = threading.Lock()
_SSE_ALIVE: dict = {}  # queue -> {"fp": str, "ts": float}


def touch_sse_alive(fp: str) -> None:
    """客户端任意合法请求（含每 60 秒的 /api/health 续命）刷新其 SSE 连接活跃时间。"""
    if not fp:
        return
    now = time.time()
    with _SSE_ALIVE_LOCK:
        for info in _SSE_ALIVE.values():
            if info["fp"] == fp:
                info["ts"] = now


def sse_cleanup_loop() -> None:
    """每 30 秒清理超过 150 秒无活动的半开 SSE 连接，避免僵尸线程堆积。"""
    while True:
        time.sleep(SSE_CLEANUP_INTERVAL_SEC)
        now = time.time()
        expired = []
        with _SSE_ALIVE_LOCK:
            for q, info in list(_SSE_ALIVE.items()):
                if now - info["ts"] > SSE_ALIVE_TTL_SEC:
                    expired.append((q, info["conn"]))
                    _SSE_ALIVE.pop(q, None)
        with _EVENT_LOCK:
            for q, _ in expired:
                _EVENT_QUEUES.discard(q)
        for _, conn in expired:
            try:
                conn.shutdown(socket.SHUT_RDWR)
            except OSError:
                pass
            try:
                conn.close()
            except OSError:
                pass
        if expired:
            store.log("清理无活动 SSE 连接 %d 个" % len(expired))


def broadcast_event(kind: str, seq: int) -> None:
    """向所有 SSE 订阅者广播轻量变更事件（只带 seq 与类型，不含聊天正文）。"""
    item = (str(kind or "change"), int(seq or 0))
    with _EVENT_LOCK:
        for q in list(_EVENT_QUEUES):
            try:
                q.put_nowait(item)
            except queue.Full:
                try:
                    q.get_nowait()
                    q.put_nowait(item)
                except queue.Empty:
                    pass


def daily_backup_loop() -> None:
    """每天 03:00 做一次 VACUUM INTO 一致性备份，保留最近 7 份（仅记文件名与大小）。"""
    backup_dir = cfg.DATA_DIR / "backups"
    while True:
        now = dt.datetime.now()
        nxt = now.replace(hour=BACKUP_HOUR, minute=0, second=0, microsecond=0)
        if nxt <= now:
            nxt += dt.timedelta(days=1)
        time.sleep(max(60, (nxt - now).total_seconds()))
        try:
            backup_dir.mkdir(parents=True, exist_ok=True)
            dest = backup_dir / ("todo-%s.db" % dt.datetime.now().strftime("%Y-%m-%d"))
            store.backup_to(dest)
            if os.name != "nt":
                try:
                    os.chmod(dest, 0o600)
                except OSError:
                    pass
            all_bak = sorted(backup_dir.glob("todo-*.db"))
            for old in all_bak[:-BACKUP_KEEP]:
                try:
                    old.unlink()
                except OSError:
                    pass
            store.log("每日备份完成：%s（%.1f MB），保留最近 %d 份" % (
                dest.name, dest.stat().st_size / 1024 / 1024, BACKUP_KEEP))
        except Exception as e:
            store.log("每日备份失败：%s" % str(e)[:120])


def periodic_triage_loop() -> None:
    """每 5 分钟排空积压的待整理原始记录，避免没有新消息时旧消息一直不整理。"""
    while True:
        time.sleep(300)
        try:
            with _TRIAGE_LOCK:
                res = triage.run_triage(force=False)
            if res.get("ok") or res.get("error"):
                store.log("定时整理：%s" % str(res.get("candidates", res.get("error", "skipped")))[:120])
        except Exception as e:
            store.log("定时整理异常：%s" % str(e)[:120])


def rate_ok(fingerprint: str) -> bool:
    """按客户端证书指纹限制请求频率，防止公网异常刷接口。"""
    limit = cfg.get_security_config()["rate_limit_per_min"]
    if limit <= 0 or not fingerprint:
        return True
    now = time.time()
    with _RATE_LOCK:
        hits = _RATE_HITS.setdefault(fingerprint, collections.deque())
        while hits and now - hits[0] > 60.0:
            hits.popleft()
        if len(hits) >= limit:
            return False
        hits.append(now)
        if len(_RATE_HITS) > 200:
            for k in list(_RATE_HITS):
                if not _RATE_HITS[k] or now - _RATE_HITS[k][-1] > 300:
                    _RATE_HITS.pop(k, None)
        return True


def cert_fingerprint(conn) -> str:
    der = conn.getpeercert(binary_form=True)
    if not der:
        return ""
    return hashlib.sha256(der).hexdigest()


def authorized(fingerprint: str) -> tuple[bool, str]:
    clients = cfg.load_clients_config()
    allowed = clients.get("allowed_fingerprints", {})
    name = allowed.get(fingerprint, "")
    if not clients.get("enforce_allowlist", True):
        return True, name or "ca-trusted"
    return (bool(name), name)


class Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    server_version = "WeComTodoSynology/1.0"

    def log_message(self, fmt, *args):
        # 只记访问状态，不记请求体、不记聊天内容
        store.log("HTTP %s - %s" % (self.command, args[1] if len(args) > 1 else ""))

    def _send(self, code: int, payload: dict) -> None:
        body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.end_headers()
        try:
            self.wfile.write(body)
        except (BrokenPipeError, ConnectionResetError):
            pass

    def _read_json(self) -> dict:
        length = int(self.headers.get("Content-Length") or 0)
        tls = cfg.get_tls_config()
        if length <= 0 or length > tls["max_body_bytes"]:
            raise ValueError("请求体长度非法")
        raw = self.rfile.read(length)
        data = json.loads(raw.decode("utf-8"))
        if not isinstance(data, dict):
            raise ValueError("请求体必须是 JSON 对象")
        return data

    def _client_check(self) -> tuple[bool, str]:
        fp = cert_fingerprint(self.connection)
        ok, name = authorized(fp)
        if not ok:
            store.log("拒绝未登记的客户端证书指纹")
            self._send(403, {"ok": False, "error": "客户端证书未在允许名单中"})
        elif not rate_ok(fp):
            store.log("客户端请求超过速率限制，临时拒绝")
            self._send(429, {"ok": False, "error": "请求过于频繁，请稍后再试"})
            return False, name
        return ok, name

    def _sse(self, since_seq: int, fp: str) -> None:
        """SSE 长连接：25 秒注释心跳保活；有待办/状态/已查看变更时立即推送 seq。"""
        # 服务端重置后客户端游标可能超前，钳制到当前 seq，避免新事件被永久过滤
        current_seq = int(store.load_state().get("seq", 0))
        if since_seq > current_seq:
            since_seq = current_seq
        q: queue.Queue = queue.Queue(maxsize=16)
        with _EVENT_LOCK:
            _EVENT_QUEUES.add(q)
        with _SSE_ALIVE_LOCK:
            _SSE_ALIVE[q] = {"fp": fp, "ts": time.time(), "conn": self.connection}
        try:
            self.send_response(200)
            self.send_header("Content-Type", "text/event-stream; charset=utf-8")
            self.send_header("Cache-Control", "no-cache, no-transform")
            self.send_header("Connection", "keep-alive")
            self.send_header("X-Accel-Buffering", "no")
            self.end_headers()
            self.wfile.write(b": connected\n\n")
            self.wfile.flush()
            while True:
                try:
                    kind, seq = q.get(timeout=SSE_HEARTBEAT_SEC)
                except queue.Empty:
                    self.wfile.write(b": ping\n\n")
                    self.wfile.flush()
                    continue
                if seq <= since_seq:
                    continue
                since_seq = seq
                payload = json.dumps({"seq": seq, "kind": kind}, ensure_ascii=False)
                self.wfile.write(("event: change\ndata: %s\n\n" % payload).encode("utf-8"))
                self.wfile.flush()
        except (BrokenPipeError, ConnectionResetError, OSError, ValueError):
            pass
        finally:
            with _EVENT_LOCK:
                _EVENT_QUEUES.discard(q)
            with _SSE_ALIVE_LOCK:
                _SSE_ALIVE.pop(q, None)

    def do_GET(self):
        ok, _ = self._client_check()
        if not ok:
            return
        touch_sse_alive(cert_fingerprint(self.connection))
        parsed = urlparse(self.path)
        path = parsed.path
        qs = parse_qs(parsed.query)
        if path == "/api/events":
            try:
                since_seq = int((qs.get("since_seq") or ["0"])[0] or 0)
            except ValueError:
                since_seq = 0
            return self._sse(since_seq, cert_fingerprint(self.connection))
        if path == "/api/health":
            state = store.load_state()
            return self._send(200, {
                "ok": True, "service": "wecom-todo-server", "mode": "server_deepseek_triage",
                "seq": state["seq"], "server_time": store.now_str(),
            })
        if path == "/api/sync":
            try:
                since_seq = int((qs.get("since_seq") or ["0"])[0] or 0)
            except ValueError:
                since_seq = 0
            try:
                since_ts = float((qs.get("since_ts") or ["0"])[0] or 0)
            except ValueError:
                since_ts = 0.0
            client_id = (qs.get("client_id") or [""])[0]
            base_date = (qs.get("base_date") or [""])[0].strip()
            try:
                if base_date:
                    dt.datetime.strptime(base_date, "%Y-%m-%d")
                else:
                    base_date = ""
            except ValueError:
                base_date = ""
            return self._send(200, {"ok": True, **store.get_sync(since_seq, since_ts, client_id, base_date)})
        if path == "/api/stats":
            return self._send(200, {"ok": True, "stats": store.get_sync(0, 0)["stats"]})
        if path == "/api/balance":
            return self._send(200, {"ok": True, **balance.query_balance()})
        return self._send(404, {"ok": False, "error": "not found"})

    def do_POST(self):
        ok, cert_name = self._client_check()
        if not ok:
            return
        touch_sse_alive(cert_fingerprint(self.connection))
        path = urlparse(self.path).path
        try:
            data = self._read_json()
        except (ValueError, UnicodeDecodeError, OSError) as e:
            return self._send(400, {"ok": False, "error": "bad request: %s" % e})

        if path == "/api/messages":
            client_id = str(data.get("client_id") or cert_name or "")[:80]
            msgs = data.get("messages")
            if not isinstance(msgs, list) or len(msgs) > 500:
                return self._send(400, {"ok": False, "error": "messages 必须是长度 <= 500 的数组"})
            store.record_client_seen(client_id)
            # 服务端重新按原始记录字段校验每条 mark，不信任客户端伪造标记
            valid, rejected = [], 0
            base_date = str(data.get("base_date") or "").strip()[:10]
            try:
                if base_date:
                    dt.datetime.strptime(base_date, "%Y-%m-%d")
                else:
                    base_date = ""
            except ValueError:
                base_date = ""
            before_base = 0
            for m in msgs:
                if not isinstance(m, dict):
                    rejected += 1
                    continue
                if base_date and str(m.get("date") or str(m.get("time") or "")[:10]) < base_date:
                    before_base += 1
                    continue
                item = {
                    "id": str(m.get("id") or "")[:200],
                    "client_id": client_id,
                    "channel": str(m.get("channel") or "")[:40],
                    "channel_class": str(m.get("channel_class") or "wecom")[:40],
                    "session": str(m.get("session") or "")[:300],
                    "sender": str(m.get("sender") or "")[:200],
                    "content": marker.clean_content(m.get("content")),
                    "time": str(m.get("time") or "")[:40],
                    "date": str(m.get("date") or "")[:10],
                    "mark": str(m.get("mark") or "").strip()[:100],
                }
                # 正文特征值由服务端按原始内容重算，不信任客户端上报值
                item["content_mark"] = marker.content_mark_of_record(item)
                if not item["content"] or not marker.verify_record(item):
                    rejected += 1
                    continue
                valid.append(item)
            result = store.add_raw_messages(valid)
            result["rejected"] += rejected
            result["before_base"] = before_base
            result["ok"] = True
            ds = cfg.get_deepseek_config()
            if ds["batch"]["auto_on_receive"] and result["accepted"] > 0:
                # 收到新消息即按阈值触发服务端统一整理；整理结果由各客户端 /api/sync 拉取分发
                can_run, _ = triage.batch_ready(ds)
                if can_run:
                    with _TRIAGE_LOCK:
                        result["triage"] = triage.run_triage(force=False)
            return self._send(200, result)

        if path == "/api/todos/manual":
            text = " ".join(marker.clean_content(data.get("text")).split()).strip()
            if not text or len(text) > 120:
                return self._send(400, {"ok": False, "error": "待办内容不能为空且不超过 120 字"})
            client_id = str(data.get("client_id") or cert_name or "")[:80]
            now = store.now_str()
            time_str = str(data.get("time") or now)[:19]
            mark = str(data.get("mark") or "").strip()[:64]
            if not marker.is_manual_mark(mark):
                mark = marker.make_manual_mark(client_id, text, time_str)
            date_str = str(data.get("date") or "")[:10] or time_str[:10]
            due_time = marker.normalize_due_time(data.get("due_time"))
            if not due_time:
                # 没有明确完成时间时，服务端自动填写信息采集时间
                due_time = time_str[:16]
            item = {
                "id": marker.todo_id_of_mark(mark),
                "mark": mark,
                "source_msg_id": "",
                "text": text[:120],
                "source": str(data.get("source") or "手动添加")[:120],
                "time": time_str,
                "date": date_str,
                "due_time": due_time,
                "done": False,
                "deleted": False,
                "origin": "manual",
                "client_id": client_id,
                "seq": 0,
                "updated_at": now,
            }
            return self._send(200, {"ok": True, **store.add_manual_todo(item)})

        if path in ("/api/todos/sync", "/api/todos/restore"):
            items = data.get("todos")
            if not isinstance(items, list) or len(items) > 2000:
                return self._send(400, {"ok": False, "error": "todos 必须是长度 <= 2000 的数组"})
            base_date = str(data.get("base_date") or "").strip()[:10]
            try:
                if base_date:
                    dt.datetime.strptime(base_date, "%Y-%m-%d")
                else:
                    base_date = ""
            except ValueError:
                base_date = ""
            return self._send(200, store.restore_todos(
                items, str(data.get("client_id") or cert_name or ""), base_date))

        if path in ("/api/todos/state", "/api/todos/update"):
            mark = str(data.get("mark") or "").strip()
            if not mark:
                return self._send(400, {"ok": False, "error": "缺少 mark"})
            fields = {}
            if "done" in data:
                fields["done"] = bool(data.get("done"))
            if "deleted" in data:
                fields["deleted"] = bool(data.get("deleted"))
            if "restore" in data and bool(data.get("restore")):
                fields["deleted"] = False
            if "text" in data:
                txt = " ".join(str(data.get("text") or "").split()).strip()
                if not txt or len(txt) > 120:
                    return self._send(400, {"ok": False, "error": "待办内容不能为空且不超过 120 字"})
                fields["text"] = txt
            if "due_time" in data:
                fields["due_time"] = " ".join(str(data.get("due_time") or "").split())[:19]
            if not fields:
                return self._send(400, {"ok": False, "error": "缺少 done/text/due_time/deleted 变更字段"})
            base_date = str(data.get("base_date") or "").strip()[:10]
            try:
                if base_date:
                    dt.datetime.strptime(base_date, "%Y-%m-%d")
                else:
                    base_date = ""
            except ValueError:
                base_date = ""
            return self._send(200, store.update_todo(
                mark, fields, str(data.get("client_id") or cert_name or ""), base_date,
                state_changed_at=data.get("state_changed_at")
            ))

        if path == "/api/seen":
            try:
                seq = int(data.get("seq") or 0)
            except (TypeError, ValueError):
                return self._send(400, {"ok": False, "error": "seq 必须是整数"})
            base_date = str(data.get("base_date") or "").strip()[:10]
            try:
                if base_date:
                    dt.datetime.strptime(base_date, "%Y-%m-%d")
                else:
                    base_date = ""
            except ValueError:
                base_date = ""
            return self._send(200, {"ok": True, "seen_seq": store.update_seen_seq(seq, base_date)})

        if path == "/api/triage":
            # 仅登记为 admin 的客户端证书可手动触发
            clients = cfg.load_clients_config()
            fp = cert_fingerprint(self.connection)
            if clients.get("allowed_fingerprints", {}).get(fp) not in ("admin", "wecom-todo-admin"):
                return self._send(403, {"ok": False, "error": "需要 admin 证书"})
            with _TRIAGE_LOCK:
                return self._send(200, {"ok": True, "result": triage.run_triage(force=True)})

        return self._send(404, {"ok": False, "error": "not found"})


def build_ssl_context() -> ssl.SSLContext:
    tls = cfg.get_tls_config()
    for key in ("ca", "cert", "key"):
        if not Path(tls[key]).is_file():
            raise SystemExit(
                "证书缺失：%s\n请先运行 python server/tools/gen_certs.py 生成双向证书。" % tls[key]
            )
    ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    min_ver = getattr(ssl.TLSVersion, tls["min_version"], ssl.TLSVersion.TLSv1_2)
    ctx.minimum_version = min_ver
    ctx.load_cert_chain(certfile=tls["cert"], keyfile=tls["key"])
    ctx.load_verify_locations(cafile=tls["ca"])
    ctx.verify_mode = ssl.CERT_REQUIRED  # 强制验证客户端证书（mTLS）
    ctx.check_hostname = False
    return ctx


def main():
    tls = cfg.get_tls_config()
    store.set_event_hook(broadcast_event)
    ctx = build_ssl_context()
    cfg.DATA_DIR.mkdir(parents=True, exist_ok=True)
    mig = store.migrate_if_needed()
    if mig.get("migrated"):
        store.log("SQLite 迁移完成：%s；旧文件已备份 %s" % (
            mig.get("counts"), ",".join(mig.get("files") or [])))
    backfilled = store.backfill_done_suppression()
    if backfilled:
        store.log("历史已完成待办抑制账本补齐：%d 条" % backfilled)
    # 启动时对已有待办做一次近似正文去重：不同群转发的同一通知按一条消息算
    try:
        existing = store.load_todos()["items"]
        cleaned, stats = merge.merge_todos([], existing, set(), strict_mark_match=False)
        if len(cleaned) != len(existing):
            store.assign_seq_to_items(cleaned)
            store.save_todos(cleaned)
            store.log("启动待办去重：保留 %d 条，合并 %d 条（近似内容 %d）" % (
                len(cleaned), len(existing) - len(cleaned), stats["duplicate_similar"]))
    except Exception as e:
        store.log("启动待办去重异常：%s" % str(e)[:120])
    httpd = ThreadingHTTPServer((tls["host"], tls["port"]), Handler)
    httpd.daemon_threads = True
    httpd.socket = ctx.wrap_socket(httpd.socket, server_side=True)
    store.log("群晖服务端启动：mTLS %s:%d, CA=%s, allowlist=%s" % (
        tls["host"], tls["port"], Path(tls["ca"]).name,
        cfg.load_clients_config().get("enforce_allowlist", True),
    ))
    threading.Thread(target=daily_backup_loop, daemon=True, name="daily-backup").start()
    threading.Thread(target=sse_cleanup_loop, daemon=True, name="sse-cleanup").start()
    threading.Thread(target=periodic_triage_loop, daemon=True, name="periodic-triage").start()
    try:
        httpd.serve_forever(poll_interval=0.5)
    except KeyboardInterrupt:
        pass
    finally:
        httpd.server_close()


if __name__ == "__main__":
    main()
