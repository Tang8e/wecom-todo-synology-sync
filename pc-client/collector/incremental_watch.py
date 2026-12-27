# -*- coding: utf-8 -*-
"""增量采集常驻监听：每 5 秒轻量检查企业微信数据库目录变化，有变化才跑增量采集链。

- 只统计 .db 文件的 mtime/size（约 20 个文件，<1ms），空闲 CPU 接近 0；
- 增量链：增量解密 → 直接读解密 SQLite 入队（基准日下推到 SQL）→ client.py --sync-only 上报服务端；
- 服务端整理完成后通过 SSE 即时推送到电脑端与手机端；
- 每 30 分钟由 daemon 做一次全量兜底校对，防止目录变化被遗漏；
- 复用 client.run_step（pythonw 无黑窗 + 文件重定向），日志写 pc-client/log/。
"""
import os
import sys
import time
from pathlib import Path

BASE = Path(__file__).resolve().parent.parent
for p in (BASE, BASE / "todo"):
    if str(p) not in sys.path:
        sys.path.insert(0, str(p))
import client
import config as app_config
import pc_log

POLL_SEC = 5.0


def _current_sig(db_dir: str) -> dict:
    sig = {}
    for root, dirs, files in os.walk(db_dir):
        dirs[:] = [d for d in dirs if d not in ("-journal",)]
        for name in files:
            if not name.endswith(".db"):
                continue
            p = os.path.join(root, name)
            try:
                st = os.stat(p)
                sig[os.path.relpath(p, db_dir)] = (st.st_mtime, st.st_size)
            except OSError:
                pass
    return sig


def _incremental_cycle() -> bool:
    steps = [
        (["collector/tools/decrypt_wxwork_db.py", "--incremental"], "inc_decrypt"),
        (["collector/sync_db_to_inbox.py"], "db_inbox"),
    ]
    ok = True
    for args, label in steps:
        ok &= bool(client.run_step(args, label))
    if ok:
        ok &= bool(client.run_step(["client.py", "--sync-only"], "inc_sync"))
    return bool(ok)


def main() -> None:
    pc_log.install_excepthook()
    import process_lock
    if not process_lock.acquire("WeComTodoIncrementalWatch"):
        return
    app_config.sync_tools_config()
    collect = app_config.get_collect()
    db_dir = app_config.resolve_wxwork_db_dir(collect.get("wxwork_db_dir", "auto"))
    if not db_dir or not os.path.isdir(db_dir):
        pc_log.log_error("incremental_watch", detail="未找到企业微信数据库目录，增量监听退出")
        return
    client.log("增量采集监听启动：每 %ss 检查 %s" % (POLL_SEC, db_dir))
    prev = _current_sig(db_dir)
    last_run = 0.0
    backoff = POLL_SEC
    while True:
        try:
            time.sleep(POLL_SEC)
            sig = _current_sig(db_dir)
            now = time.time()
            if sig != prev and now - last_run >= backoff:
                last_run = now
                ok = _incremental_cycle()
                prev = _current_sig(db_dir)
                # 服务端不可达等失败时指数退避（最高 60s），避免每 5 秒反复超时探测
                backoff = POLL_SEC if ok else min(backoff * 2, 60.0)
        except Exception as e:
            pc_log.log_error("incremental_watch_loop", e)
            backoff = min(backoff * 2, 60.0)
            time.sleep(POLL_SEC)


if __name__ == "__main__":
    main()
