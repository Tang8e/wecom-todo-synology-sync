# -*- coding: utf-8 -*-
"""电脑端统一入口：采集 → 本地算标记 → 在线发群晖 / 离线本机整理 → 待办同步。

方案 a（能连上群晖）：
    只采集聊天记录并附本地标记发往群晖，由群晖端统一 DeepSeek 整理；
    随后从群晖拉取分发结果，按标记检测合并（相同标记不合并）写入本地 todos.json。
方案 b（连不上群晖）：
    本机调用 DeepSeek 整理，生成的待办同样带本地标记；未上传的原始记录暂存
    state/outbox.json，待群晖恢复后自动补传，服务端按标记去重，不会重复合并。

用法：
    py -3 client.py --once        # 跑一轮
    py -3 client.py --daemon      # 后台常驻（由 fetch_all.bat 无黑窗拉起）
    py -3 client.py --status      # 查看当前模式与连通性
    py -3 client.py --refresh-keys --once   # 手动强制刷新密钥后跑一轮
"""
import argparse
import datetime as dt
import json
import os
import subprocess
import sys
import time
from pathlib import Path

BASE = Path(__file__).resolve().parent
if str(BASE) not in sys.path:
    sys.path.insert(0, str(BASE))
import config as app_config
import manual_todo
import marker
import pc_db
import pc_log
import sync_client
import todo_state

STATE = BASE / "state"
INBOX = STATE / "inbox.json"
TODOS = STATE / "todos.json"
OUTBOX = STATE / "outbox.json"
KNOWN_MARKS = STATE / ".known_marks.json"
LOCAL_DONE = STATE / ".local_done.json"
LOCAL_UPDATES = STATE / ".local_updates.json"
LAST_DONE = STATE / ".last_done.json"
MODE_FILE = STATE / "mode.json"
LOG_FILE = STATE / "client.log"
NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)
MAX_KNOWN = 30000
MAX_OUTBOX = 2000


def log(msg: str) -> None:
    STATE.mkdir(parents=True, exist_ok=True)
    line = "[%s] %s\n" % (dt.datetime.now().strftime("%Y-%m-%d %H:%M:%S"), msg)
    try:
        if LOG_FILE.exists() and LOG_FILE.stat().st_size > 1024 * 1024:
            tail = LOG_FILE.read_text(encoding="utf-8", errors="replace")[-256 * 1024:]
            LOG_FILE.write_text(tail, encoding="utf-8")
        with open(LOG_FILE, "a", encoding="utf-8") as f:
            f.write(line)
    except OSError:
        pass
    try:
        print(line.strip())
    except UnicodeEncodeError:
        pass


def read_json(path, default):
    return pc_db.read_json(path, default)


def write_json(path, data) -> None:
    pc_db.write_json(path, data)


def set_mode(mode: str, detail: str) -> None:
    write_json(MODE_FILE, {"mode": mode, "detail": detail, "updated_at": dt.datetime.now().strftime("%Y-%m-%d %H:%M:%S")})


def run_step(args: list, label: str) -> bool:
    env = dict(os.environ)
    env["PYTHONIOENCODING"] = "utf-8"
    # 后台常驻为 pythonw.exe（无控制台）：若改用 python.exe + 管道捕获，
    # 在受限窗口站下会直接以 rc=5 退出且无任何输出；保持 pythonw.exe 并把
    # stdout/stderr 重定向到临时文件，既稳定又能拿到子进程输出。
    exe = sys.executable
    out_file = STATE / ".step_out.tmp"
    err_file = STATE / ".step_err.tmp"
    STATE.mkdir(parents=True, exist_ok=True)
    try:
        for attempt in range(2):
            with open(out_file, "wb") as fo, open(err_file, "wb") as fe:
                r = subprocess.run([exe] + args, cwd=str(BASE),
                                   stdin=subprocess.DEVNULL,
                                   stdout=fo, stderr=fe, timeout=600,
                                   env=env, creationflags=NO_WINDOW)
            out = out_file.read_text(encoding="utf-8", errors="replace")
            err = err_file.read_text(encoding="utf-8", errors="replace")
            if r.returncode == 0:
                break
            if attempt == 0 and not out.strip() and not err.strip():
                continue
            break
        lines = [x for x in out.strip().splitlines() if x.strip()]
        summary = lines[-1] if lines else "(no output)"
        if r.returncode != 0:
            err_lines = [x for x in err.strip().splitlines() if x.strip()]
            pc_log.log_error(label, detail="子进程失败 rc=%s exe=%s args=%s out=%d err=%d" % (
                r.returncode, exe, " ".join(args), len(out), len(err)))
            log("%s FAILED: %s" % (label, err_lines[-1] if err_lines else summary))
            return False
        log("%s OK: %s" % (label, summary[:160]))
        return True
    except Exception as e:
        pc_log.log_error(label, e)
        log("%s ERROR: %s" % (label, e))
        return False


def refresh_keys() -> bool:
    """按需刷新：全量扫描企业微信进程内存更新 wxwork_keys.json（约 30~120 秒）。"""
    return run_step(["collector/tools/find_wxwork_keys.py"], "refresh_keys")


def collect(force_refresh_keys: bool = False) -> list:
    """执行采集链并返回 inbox.json 中待处理的新消息（含本地标记）。

    密钥按需刷新：默认直接用已有 data/wxwork_keys.json 解密；
    仅当 force_refresh_keys=True（手动 --refresh-keys）或解密失败时才全量扫描内存。
    """
    app_config.sync_tools_config()
    sys.path.insert(0, str(BASE / "collector"))
    try:
        import auto_watch
        auto_watch.ensure_todo_window()
    except Exception as e:
        log("浮窗保活跳过: %s" % e)
    if force_refresh_keys:
        refresh_keys()
    ok = run_step(["collector/tools/decrypt_wxwork_db.py", "--incremental"], "decrypt")
    if not ok:
        # 解密失败（密钥缺失或企业微信换密钥）：自动重扫一次并重试解密
        log("解密失败，按需刷新企业微信数据库密钥后重试")
        if refresh_keys():
            ok = run_step(["collector/tools/decrypt_wxwork_db.py", "--incremental"], "decrypt_retry")
    ok &= run_step(["collector/sync_db_to_inbox.py"], "db_inbox")
    inbox = read_json(INBOX, {"pending": []})
    pending = inbox.get("pending", []) if isinstance(inbox, dict) else []
    # 兜底：若历史数据缺少 mark，按原始字段在本地补算
    for m in pending:
        if not m.get("mark"):
            m["mark"] = marker.mark_of_record(m)
        if not m.get("content_mark"):
            m["content_mark"] = marker.content_mark_of_record(m)
    # 编辑/删除或已发给 DeepSeek 的消息，重采集时不再上报/整理
    suppressed = todo_state.load_suppressed()
    sent_ledger = todo_state.load_sent()
    before = len(pending)
    pending = [m for m in pending
               if not todo_state.is_suppressed(str(m.get("mark") or ""),
                                               str(m.get("content_mark") or ""), suppressed)
               and not todo_state.is_sent(str(m.get("mark") or ""),
                                          str(m.get("content_mark") or ""), sent_ledger)]
    if len(pending) != before:
        inbox["pending"] = pending
        write_json(INBOX, inbox)
    if not ok:
        log("采集链未完全成功，仍继续处理已获得的 %d 条消息" % len(pending))
    return pending


def remember_marks(messages: list, todos: list) -> set:
    known = set(read_json(KNOWN_MARKS, []))
    known.update(str(x.get("mark")) for x in messages if isinstance(x, dict) and x.get("mark"))
    known.update(str(x.get("mark")) for x in todos if isinstance(x, dict) and x.get("mark"))
    data = sorted(known)[-MAX_KNOWN:]
    write_json(KNOWN_MARKS, data)
    return set(data)


def track_local_done(todos: list) -> None:
    """记录本机浮窗勾选变化，供恢复在线后同步到群晖与其他客户端。"""
    current = {str(x.get("mark")): bool(x.get("done")) for x in todos if isinstance(x, dict) and x.get("mark")}
    prev = read_json(LAST_DONE, {})
    pending = read_json(LOCAL_DONE, {})
    for m, done in current.items():
        if m in prev and prev[m] != done:
            pending[m] = done
    write_json(LAST_DONE, current)
    write_json(LOCAL_DONE, pending)


def record_done_change(mark: str, done: bool, state_changed_at: float = 0.0) -> None:
    """浮窗勾选时立即记录变更并推送到群晖；连不上则留待补传。"""
    if not mark:
        return
    prev = read_json(LAST_DONE, {})
    current = dict(prev) if isinstance(prev, dict) else {}
    current[mark] = bool(done)
    pending = read_json(LOCAL_DONE, {})
    if not isinstance(pending, dict):
        pending = {}
    pending[mark] = bool(done)
    write_json(LAST_DONE, current)
    write_json(LOCAL_DONE, pending)
    try:
        sync_client.post_done(mark, done, state_changed_at=state_changed_at or None)
        pending.pop(mark, None)
        write_json(LOCAL_DONE, pending)
    except Exception:
        pass


def flush_local_done() -> int:
    pending = read_json(LOCAL_DONE, {})
    if not pending:
        return 0
    ok = 0
    for mark, done in list(pending.items()):
        try:
            sync_client.post_done(mark, done)
            pending.pop(mark, None)
            ok += 1
        except Exception:
            break
    write_json(LOCAL_DONE, pending)
    return ok


def record_todo_update(mark: str, fields: dict, state_changed_at: float = 0.0) -> None:
    """浮窗编辑/删除/恢复时立即记录抑制标记并推送群晖；离线则留待补传。"""
    if not mark or not fields:
        return
    q = read_json(LOCAL_UPDATES, {})
    if not isinstance(q, dict):
        q = {}
    q[mark] = dict(fields)
    write_json(LOCAL_UPDATES, q)
    # 统一写入抑制表：编辑/删除过的标记再次采集时不会生成待办
    todo_state.save_suppressed_entry(mark, fields)
    try:
        sync_client.post_todo_update(mark, fields, state_changed_at=state_changed_at or None)
        q = read_json(LOCAL_UPDATES, {})
        q.pop(mark, None)
        write_json(LOCAL_UPDATES, q)
    except Exception:
        pass


def flush_local_updates() -> int:
    """恢复在线后补传离线期间产生的编辑/删除/恢复操作。"""
    q = read_json(LOCAL_UPDATES, {})
    if not isinstance(q, dict) or not q:
        return 0
    ok = 0
    for mark, fields in list(q.items()):
        try:
            sync_client.post_todo_update(mark, fields)
            q.pop(mark, None)
            ok += 1
        except Exception:
            break
    write_json(LOCAL_UPDATES, q)
    return ok


def sync_only(status: str = "群晖在线（mTLS）", flushed: int = 0, merged: list | None = None) -> None:
    """仅做增量同步分发（不采集聊天记录）：供 SSE 事件和正常轮次共用。"""
    merged = merged or []
    try:
        # 先推送本机尚未同步的勾选/编辑/删除，避免随后下发的 done_overrides 把本地变更覆盖回去
        flushed += flush_local_done()
        flushed += flush_local_updates()
        # 补传离线期间手动添加的待办，再拉取群晖统一整理后分发的待办
        flushed_manual = manual_todo.flush_outbox()
        if flushed_manual:
            log("补传离线手动待办 %d 条" % flushed_manual)
        local_todos = read_json(TODOS, {"items": []})
        track_local_done(local_todos.get("items", []) if isinstance(local_todos, dict) else [])
        local_items = local_todos.get("items", []) if isinstance(local_todos, dict) else []
        # 同步第一步：先上传本机全部待办内容与状态及最后状态变动时间，由服务端按时间合并账本
        try:
            uploaded_state = sync_client.post_todos_sync(local_items)
            log("待办状态上传 %d 条 -> 服务端合并新增 %d, 更新 %d, 未变 %d" % (
                len(local_items), uploaded_state.get("restored", 0),
                uploaded_state.get("updated", 0), uploaded_state.get("unchanged", 0)))
        except Exception as e:
            log("待办状态上传失败：%s" % str(e)[:120])
        sync = sync_client.sync_todos(full=False)
        # 服务端重建为空库（stats.todos_total=0）才回推本地待办；增量拉取为空不代表空库
        srv_total = int((sync.get("stats") or {}).get("todos_total", -1))
        if srv_total == 0 and local_items:
            base_date = app_config.get_base_date()
            to_restore = [x for x in local_items
                          if isinstance(x, dict) and str(x.get("text") or "").strip()
                          and (not base_date or str(x.get("date") or str(x.get("time") or "")[:10]) >= base_date)]
            if to_restore:
                r = sync_client.post_restore_todos(to_restore)
                log("服务端待办为空，已回推本地待办 %d 条 -> 服务端共 %s 条" % (
                    len(to_restore), r.get("total", "?")))
                sync = sync_client.sync_todos(full=True)
        known = remember_marks(merged, local_items + sync.get("todos", []))
        known_content = {
            str(m.get("content_mark") or "") or marker.content_mark_of_record(m)
            for m in merged
        }
        known_content |= {str(x.get("content_mark") or "") for x in local_items if isinstance(x, dict)}
        new_items, stats = sync_client.merge_todos_by_mark(
            local_items, sync.get("todos", []), known, sync.get("done_overrides", {}),
            known_content
        )
        for mark, ov in (sync.get("done_overrides") or {}).items():
            if isinstance(ov, dict) and ("text" in ov or "due_time" in ov or ov.get("deleted")):
                todo_state.save_suppressed_entry(str(mark), ov)
        for mark, ov in (sync.get("suppressed_marks") or {}).items():
            if isinstance(ov, dict):
                todo_state.save_suppressed_entry(str(mark), ov)
        new_items = todo_state.apply_overrides(new_items, sync.get("done_overrides", {}))
        # 不允许空正文待办：合并后统一剔除（含本地历史残留）
        before_clean = len(new_items)
        new_items = [x for x in new_items if isinstance(x, dict) and str(x.get("text") or "").strip()]
        if len(new_items) != before_clean:
            log("已清除空正文待办 %d 条" % (before_clean - len(new_items)))
        new_items.sort(key=todo_state.sort_key, reverse=True)
        write_json(TODOS, {"items": new_items})
        set_mode("online", "%s；分发待办新增 %d，同标记跳过 %d，同内容跳过 %d，标记不匹配 %d，同步勾选 %d" % (
            status, stats["added"], stats["duplicate_mark"], stats["duplicate_content"],
            stats["unmatched_mark"], flushed))
        log("分发合并完成：新增 %d, 同标记不合并 %d, 同内容不合并 %d, 标记不匹配拒绝 %d, 本地待办共 %d" % (
            stats["added"], stats["duplicate_mark"], stats["duplicate_content"],
            stats["unmatched_mark"], len(new_items)))
    except Exception as e:
        pc_log.log_error("sync_only", e)
        log("即时同步异常：%s" % str(e)[:120])


def online_cycle(pending: list, status: str) -> None:
    outbox = read_json(OUTBOX, [])
    if not isinstance(outbox, list):
        outbox = []
    # 合并未上传记录与本次新采集，按 mark 去重
    merged, seen = [], set()
    for m in outbox + pending:
        mk = str(m.get("mark") or "")
        if not mk or mk in seen:
            continue
        seen.add(mk)
        merged.append({
            "id": m.get("id", mk), "client_id": sync_client.server_config()["client_id"],
            "channel": m.get("channel", "pc_db"), "channel_class": m.get("channel_class", "wecom"),
            "session": m.get("session", ""), "sender": m.get("sender", ""),
            "content": m.get("content", ""), "time": m.get("time", ""),
            "date": m.get("date", ""), "mark": mk,
            "content_mark": str(m.get("content_mark") or "") or marker.content_mark_of_record(m),
        })
    try:
        # 先采集浮窗自上一轮以来新产生的勾选变化，再推送群晖
        local_before = read_json(TODOS, {"items": []})
        track_local_done(local_before.get("items", []) if isinstance(local_before, dict) else [])
        flushed = flush_local_done()
        flushed_updates = flush_local_updates()
        res = sync_client.push_messages(merged)
        accepted_marks = {str(m.get("mark")) for m in merged}
        log("方案 a 上传 %d 条 -> 接收 %d, 重复 %d, 拒绝 %d, 服务端待整理 %d%s" % (
            len(merged), res.get("accepted", 0), res.get("duplicates", 0),
            res.get("rejected", 0), res.get("pending", 0),
            ("；整理=%s" % res["triage"].get("candidates", res["triage"].get("error", "跳过")))
            if isinstance(res.get("triage"), dict) else "",
        ))
        # 上传成功的记录从 outbox 与 inbox.pending 中移除；被拒绝的伪造标记丢弃并记日志
        write_json(OUTBOX, [m for m in outbox if str(m.get("mark")) not in accepted_marks])
        inbox = read_json(INBOX, {"pending": []})
        if isinstance(inbox, dict):
            inbox["pending"] = [m for m in inbox.get("pending", []) if str(m.get("mark")) not in accepted_marks]
            inbox["updated_at"] = dt.datetime.now().strftime("%Y-%m-%d %H:%M:%S")
            write_json(INBOX, inbox)
        sync_only(status, flushed, merged)
    except Exception as e:
        log("方案 a 同步异常，转本地离线整理: %s" % e)
        set_mode("offline", "同步异常: %s" % str(e)[:120])
        offline_cycle(pending)


def offline_cycle(pending: list) -> None:
    """方案 b：本机 DeepSeek 整理，原始记录暂存 outbox 等待补传。"""
    outbox = read_json(OUTBOX, [])
    if not isinstance(outbox, list):
        outbox = []
    seen = {str(m.get("mark")) for m in outbox if isinstance(m, dict)}
    for m in pending:
        mk = str(m.get("mark") or "")
        if mk and mk not in seen:
            outbox.append(m)
            seen.add(mk)
    write_json(OUTBOX, outbox[-MAX_OUTBOX:])
    api = app_config.get_api()
    if api.get("enabled") and str(api.get("api_key") or "").strip():
        run_step(["todo/ai_triage_api.py", "--auto"], "local_deepseek_triage")
    else:
        log("离线本地整理未启用（api.enabled=false 或缺少 api_key），%d 条原始记录已暂存 outbox" % len(pending))
    todos = read_json(TODOS, {"items": []})
    items = todos.get("items", []) if isinstance(todos, dict) else []
    remember_marks(outbox, items)
    track_local_done(items)
    set_mode("offline", "本机 DeepSeek 整理；待补传 %d 条" % len(outbox))
    log("方案 b 完成：本地待办 %d 条，待补传原始记录 %d 条" % (len(items), len(outbox)))


def run_cycle(force_refresh_keys: bool = False) -> None:
    log("=== 开始一轮电脑端采集与同步 ===")
    try:
        pending = collect(force_refresh_keys)
        online, status = sync_client.probe()
        if online:
            log("群晖连接正常（mTLS）：%s" % status)
            online_cycle(pending, status)
        else:
            log("群晖不可达：%s -> 启用方案 b" % status)
            offline_cycle(pending)
    except Exception as e:
        pc_log.log_error("run_cycle", e)
        raise
    log("=== 本轮结束 ===")


def main():
    ap = argparse.ArgumentParser(description="企业微信待办 · 电脑端在线/离线协同客户端")
    ap.add_argument("--once", action="store_true", help="只跑一轮")
    ap.add_argument("--sync-only", action="store_true", help="只同步分发与状态，不采集聊天记录（供增量监听调用）")
    ap.add_argument("--daemon", action="store_true", help="后台常驻循环")
    ap.add_argument("--interval", type=float, default=None, help="间隔分钟数")
    ap.add_argument("--status", action="store_true", help="查看模式与连通性")
    ap.add_argument("--add", metavar="TEXT", help="手动添加一条待办")
    ap.add_argument("--due", default="", metavar="YYYY-MM-DD HH:MM", help="手动添加待办的完成时间")
    ap.add_argument("--refresh-keys", action="store_true",
                    help="强制全量扫描企微进程内存刷新数据库密钥（默认仅在解密失败时刷新）")
    args = ap.parse_args()
    pc_log.install_excepthook()
    if args.add is not None:
        ok, msg, _ = manual_todo.add_todo(args.add, due_time=args.due)
        print(msg)
        return
    if args.status:
        online, detail = sync_client.probe()
        print("群晖连接:", "在线" if online else "离线", "|", detail)
        print("当前模式:", read_json(MODE_FILE, {}))
        print("待补传:", len(read_json(OUTBOX, [])))
        return
    if args.daemon:
        sys.path.insert(0, str(BASE / "todo"))
        import process_lock
        if not process_lock.acquire("WeComTodoPcClient"):
            return
        try:
            import base_date_picker
            if not base_date_picker.is_confirmed():
                chosen = base_date_picker.pick_base_date()
                if not chosen or not base_date_picker.is_confirmed():
                    log("尚未选择基准日，后台守护退出；请重新运行 fetch_all.bat 选择基准日")
                    return
        except Exception as e:
            pc_log.log_error("base_date_picker", e)
            return
    collect_cfg = app_config.get_collect()
    interval = args.interval or float(collect_cfg.get("interval_min", 5))
    if args.once:
        run_cycle(force_refresh_keys=args.refresh_keys)
        return
    if args.sync_only:
        online, status = sync_client.probe()
        if online:
            sync_only("即时同步（%s）" % status)
        else:
            flush_local_done()
            flush_local_updates()
            offline_cycle([])
        return
    log("电脑端常驻启动：增量监听 5 秒触发，全量兜底每 %s 分钟" % max(interval, 30))
    try:
        import sse_client
        sse_client.start(lambda kind, seq: sync_only("SSE 即时同步（%s）" % kind))
        log("SSE 即时同步监听已启动")
    except Exception as e:
        pc_log.log_error("sse_start", e)
    try:
        pyw = Path(sys.executable).with_name("pythonw.exe")
        if pyw.exists():
            subprocess.Popen([str(pyw), "collector\\incremental_watch.py"], cwd=str(BASE),
                             creationflags=NO_WINDOW, stdin=subprocess.DEVNULL,
                             stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            log("增量采集监听已启动")
    except Exception as e:
        pc_log.log_error("incremental_start", e)
    interval = max(interval, 30)
    try:
        run_cycle(force_refresh_keys=args.refresh_keys)
    except Exception as e:
        pc_log.log_error("daemon_loop", e)
        log("主循环异常: %s" % e)
    while True:
        time.sleep(max(1, interval) * 60)
        try:
            run_step(["collector/light_check.py"], "light_check")
        except Exception as e:
            pc_log.log_error("light_check_daemon", e)


if __name__ == "__main__":
    main()
