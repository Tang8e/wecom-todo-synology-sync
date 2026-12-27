# -*- coding: utf-8 -*-
"""电脑端 SSE 长连接监听：服务端待办/状态/已查看变更时即时触发增量同步。

- 复用 mTLS 证书与指纹白名单，不新增端口或依赖；
- 服务端每 25 秒发注释心跳，读超时 75 秒，超时/断线 2 秒后自动重连；
- 每次连接（含重连）先触发一次补同步，避免断线期间漏掉事件。
"""
import json
import threading
import time
import urllib.request

import sync_client

READ_TIMEOUT = 75.0
RECONNECT_DELAY = 2.0
KEEPALIVE_SEC = 60.0


def _keepalive() -> None:
    """每 60 秒主动请求 /api/health 证明本端存活，供服务端清理半开 SSE 连接。"""
    while True:
        time.sleep(KEEPALIVE_SEC)
        try:
            sync_client.probe()
        except Exception:
            pass


def _listen(on_event) -> None:
    while True:
        try:
            sc = sync_client.server_config()
            if not sc["enabled"] or not sc["base_url"]:
                time.sleep(RECONNECT_DELAY)
                continue
            ctx = sync_client.build_ssl_context(sc)
            cur = sync_client.load_cursor()
            url = "%s/api/events?since_seq=%d" % (sc["base_url"].rstrip("/"), int(cur.get("since_seq", 0)))
            req = urllib.request.Request(url)
            with urllib.request.urlopen(req, timeout=READ_TIMEOUT, context=ctx) as resp:
                # 新连接或重连后先补一次同步，保证断线期间不漏事件
                try:
                    on_event("connected", 0)
                except Exception:
                    pass
                for raw in resp:
                    line = raw.decode("utf-8", errors="replace").strip()
                    if line.startswith("data:"):
                        try:
                            ev = json.loads(line[5:].strip())
                            on_event(str(ev.get("kind") or "change"), int(ev.get("seq") or 0))
                        except (ValueError, TypeError):
                            pass
        except urllib.error.HTTPError as e:
            if e.code in (404, 501):
                sync_client.log("SSE 不可用：服务端缺少 /api/events，请更新群晖 server/ 并重启容器（5 分钟后重试）")
                time.sleep(300)
            else:
                sync_client.log("SSE HTTP %s，%ss 后重连" % (e.code, RECONNECT_DELAY))
                time.sleep(RECONNECT_DELAY)
        except Exception as e:
            sync_client.log("SSE 断开，%ss 后重连：%s" % (RECONNECT_DELAY, str(e)[:100]))
            time.sleep(RECONNECT_DELAY)


def start(on_event) -> threading.Thread:
    threading.Thread(target=_keepalive, daemon=True, name="wecom-sse-keepalive").start()
    t = threading.Thread(target=_listen, args=(on_event,), daemon=True, name="wecom-sse")
    t.start()
    return t
