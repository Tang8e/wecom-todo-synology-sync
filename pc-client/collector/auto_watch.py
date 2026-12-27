# -*- coding: utf-8 -*-
"""定时抓取企业微信消息 → 入队 state/inbox.json → 保障浮窗常驻（后台无声运行）。

默认每 5 分钟一轮（间隔可在 config.json 的 collect.interval_min 修改）：
  1. 由根 config.json 同步 collector/tools/config.json 兼容副本；
  2. 检查 todo/desktop_todo.py 浮窗是否在跑，不在则拉起；
  3. 依次执行 decrypt_wxwork_db.py → export_wxwork_messages.py → sync_to_inbox.py；
  4. 若 config.json 的 api.enabled=true，按 batch 阈值调用 todo/ai_triage_api.py --auto
     做语义整理并写回 state/todos.json；否则由 WorkBuddy / 任意 AI 按「AI 整理协议」完成；
  5. 把每轮结果追加写入 state/auto_watch.log。

用法：
    py -3w collector/auto_watch.py                  # 后台常驻（无黑窗）
    py -3 collector/auto_watch.py --once            # 只跑一轮，便于测试
    py -3 collector/auto_watch.py --interval 10     # 自定义间隔（分钟）
"""
import argparse
import json
import os
import subprocess
import sys
import time
from datetime import datetime
from pathlib import Path

BASE = Path(__file__).resolve().parent.parent
if str(BASE) not in sys.path:
    sys.path.insert(0, str(BASE))
import config as app_config
import pc_db
import pc_log

LOG = app_config.STATE_DIR / "auto_watch.log"
DEFAULT_INTERVAL_MIN = 5
NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)  # 由 pythonw 启动时禁止闪出 cmd 窗口


def log(msg: str) -> None:
    line = "[%s] %s\n" % (datetime.now().strftime("%Y-%m-%d %H:%M:%S"), msg)
    try:
        app_config.STATE_DIR.mkdir(parents=True, exist_ok=True)
        if LOG.exists() and LOG.stat().st_size > 1024 * 1024:
            tail = LOG.read_text(encoding="utf-8", errors="replace")[-200 * 1024:]
            LOG.write_text(tail, encoding="utf-8")
        with open(LOG, "a", encoding="utf-8") as f:
            f.write(line)
    except OSError:
        pass


def ensure_todo_window() -> bool:
    """检测 desktop_todo.py 是否在运行，未运行则以脱离进程方式无黑窗拉起。"""
    ps = (
        "(Get-CimInstance Win32_Process | Where-Object { "
        "$_.Name -like 'pythonw*' -and $_.CommandLine -like '*desktop_todo.py*' } "
        "| Measure-Object).Count"
    )
    try:
        r = subprocess.run(
            ["powershell", "-NoProfile", "-Command", ps],
            capture_output=True, text=True, timeout=30, creationflags=NO_WINDOW,
        )
        if r.stdout.strip() != "0":
            return True
    except Exception as e:
        log("浮窗检测异常: %s" % e)
    pyw = Path(sys.executable).with_name("pythonw.exe")
    cmd = [str(pyw), "todo\\desktop_todo.py"] if pyw.exists() else ["py.exe", "-3w", "todo\\desktop_todo.py"]
    flags = 0x00000008 | 0x00000200  # DETACHED_PROCESS | CREATE_NEW_PROCESS_GROUP
    try:
        subprocess.Popen(
            cmd, cwd=str(BASE), creationflags=flags,
            stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
        )
        log("浮窗已拉起: %s" % " ".join(cmd))
        return True
    except Exception as e:
        log("浮窗启动失败: %s" % e)
        return False


def run_step(args: list, label: str) -> bool:
    env = dict(os.environ)
    env["PYTHONIOENCODING"] = "utf-8"
    exe = sys.executable
    out_file = app_config.STATE_DIR / ".step_out.tmp"
    err_file = app_config.STATE_DIR / ".step_err.tmp"
    app_config.STATE_DIR.mkdir(parents=True, exist_ok=True)
    try:
        for attempt in range(2):
            with open(out_file, "wb") as fo, open(err_file, "wb") as fe:
                r = subprocess.run(
                    [exe] + args,
                    stdin=subprocess.DEVNULL,
                    stdout=fo, stderr=fe,
                    cwd=str(BASE), timeout=600,
                    env=env, creationflags=NO_WINDOW,
                )
            out = out_file.read_text(encoding="utf-8", errors="replace")
            err = err_file.read_text(encoding="utf-8", errors="replace")
            if r.returncode == 0:
                break
            if attempt == 0 and not out.strip() and not err.strip():
                continue
            break
        last = [x for x in out.strip().splitlines() if x.strip()]
        summary = last[-1] if last else "(no output)"
        if r.returncode != 0:
            err_lines = [x for x in err.strip().splitlines() if x.strip()]
            pc_log.log_error(label, detail="子进程失败 rc=%d: %s" % (
                r.returncode, (err_lines[-1] if err_lines else summary)[:300]))
            log("%s FAILED (rc=%d): %s" % (label, r.returncode, err_lines[-1] if err_lines else summary))
            return False
        log("%s OK: %s" % (label, summary[:160]))
        return True
    except subprocess.TimeoutExpired as e:
        pc_log.log_error(label, e, "子进程超时")
        log("%s TIMEOUT" % label)
        return False
    except Exception as e:
        pc_log.log_error(label, e)
        log("%s ERROR: %s" % (label, e))
        return False


def run_cycle() -> None:
    log("=== 开始一轮自动抓取 ===")
    app_config.sync_tools_config()
    ensure_todo_window()
    ok = True
    ok &= run_step(["collector/tools/decrypt_wxwork_db.py"], "decrypt")
    ok &= run_step(["collector/tools/export_wxwork_messages.py", "--formats", "json"], "export")
    ok &= run_step(["collector/sync_to_inbox.py", "--source-dir", "data\\wxwork_export"], "sync")
    if ok:
        api = app_config.get_api()
        if bool(api.get("enabled")):
            run_step(["todo/ai_triage_api.py", "--auto"], "api_triage")
        else:
            try:
                inbox = pc_db.read_json(app_config.STATE_DIR / "inbox.json", {})
                pending = len(inbox.get("pending", [])) if isinstance(inbox, dict) else 0
            except (OSError, ValueError):
                pending = -1
            log("等待 AI 整理: inbox.json pending=%d 条（API 整理未启用，可在 config.json 开启）" % pending)
    else:
        log("本轮抓取未完整完成，详见 README.md")
    log("=== 本轮结束 ===")


def main():
    sys.path.insert(0, str(BASE / "todo"))
    import process_lock
    pc_log.install_excepthook()
    if not process_lock.acquire("WeComTodoAutoWatch"):
        return

    ap = argparse.ArgumentParser(description="企业微信待办定时抓取与整理")
    ap.add_argument("--once", action="store_true", help="只跑一轮")
    ap.add_argument("--interval", type=float, default=None, help="间隔分钟数（默认读 config.json）")
    args = ap.parse_args()
    collect = app_config.get_collect()
    try:
        interval = args.interval if args.interval is not None else float(collect.get("interval_min", DEFAULT_INTERVAL_MIN))
    except (TypeError, ValueError):
        interval = DEFAULT_INTERVAL_MIN
    if args.once:
        run_cycle()
        return
    log("auto_watch 启动，间隔 %s 分钟，基准日 %s" % (interval, app_config.get_base_date() or "(未设置)"))
    while True:
        try:
            run_cycle()
        except Exception as e:
            pc_log.log_error("auto_watch_loop", e)
            log("主循环异常: %s" % e)
        time.sleep(max(1, interval) * 60)


if __name__ == "__main__":
    main()
