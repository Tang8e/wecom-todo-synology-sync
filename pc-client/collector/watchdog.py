# -*- coding: utf-8 -*-
"""轻量守护进程：保活常驻抓取 auto_watch.py 与桌面浮窗 desktop_todo.py。

纯标准库、无黑窗常驻，每 20 秒检查一次目标进程是否存活，不在则以脱离进程方式重新拉起。
不使用 Windows 定时任务。

用法：
    py -3w collector/watchdog.py        # 启动守护（通常由 start_controller.py 自动拉起）
    py -3 collector/watchdog.py --once  # 只检查并拉起一次
    py -3 collector/watchdog.py --stop  # 停止守护进程、常驻抓取与浮窗
"""
import argparse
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

LOG = app_config.STATE_DIR / "watchdog.log"
CHECK_INTERVAL = 20  # 检查间隔（秒）
NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)  # 由 pythonw 启动时禁止闪出 cmd 窗口

TARGETS = [
    ("auto_watch", "auto_watch.py", "collector\\auto_watch.py", "collector/auto_watch.py"),
    ("todo_window", "desktop_todo.py", "todo\\desktop_todo.py", "todo/desktop_todo.py"),
]


def log(msg: str) -> None:
    line = "[%s] %s\n" % (datetime.now().strftime("%Y-%m-%d %H:%M:%S"), msg)
    try:
        app_config.STATE_DIR.mkdir(parents=True, exist_ok=True)
        if LOG.exists() and LOG.stat().st_size > 512 * 1024:
            LOG.write_text(LOG.read_text(encoding="utf-8", errors="replace")[-128 * 1024:], encoding="utf-8")
        with open(LOG, "a", encoding="utf-8") as f:
            f.write(line)
    except OSError:
        pass


def process_count(pattern: str) -> int:
    ps = (
        "(Get-CimInstance Win32_Process | Where-Object { "
        "$_.Name -like 'pythonw*' -and $_.CommandLine -like '*%s*' } "
        "| Measure-Object).Count" % pattern
    )
    try:
        r = subprocess.run(
            ["powershell", "-NoProfile", "-Command", ps],
            capture_output=True, text=True, timeout=30, creationflags=NO_WINDOW,
        )
        return int((r.stdout or "0").strip() or "0")
    except Exception as e:
        log("进程检测异常：%s" % e)
        return -1


def launch(rel_win: str, rel_posix: str) -> str:
    pyw = Path(sys.executable).with_name("pythonw.exe")
    cmd = [str(pyw), rel_win] if pyw.exists() else ["py.exe", "-3w", rel_posix]
    flags = 0x00000008 | 0x00000200  # DETACHED_PROCESS | CREATE_NEW_PROCESS_GROUP
    subprocess.Popen(
        cmd, cwd=str(BASE), creationflags=flags,
        stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
    )
    return " ".join(cmd)


def stop_all() -> None:
    ps = (
        "Get-CimInstance Win32_Process | Where-Object { $_.Name -like 'python*' "
        "-and $_.ProcessId -ne %d "
        "-and ($_.CommandLine -like '*watchdog.py*' "
        "-or $_.CommandLine -like '*auto_watch.py*' "
        "-or $_.CommandLine -like '*desktop_todo.py*') } | "
        "ForEach-Object { Stop-Process -Id $_.ProcessId -Force -ErrorAction SilentlyContinue }"
    ) % os.getpid()
    try:
        subprocess.run(["powershell", "-NoProfile", "-Command", ps],
                       capture_output=True, timeout=60, creationflags=NO_WINDOW)
    except Exception as e:
        print("停止异常：%s" % e)
        return
    print("已停止：守护进程 / 常驻抓取 / 待办浮窗")


def main():
    ap = argparse.ArgumentParser(description="企业微信待办进程保活")
    ap.add_argument("--stop", action="store_true", help="停止守护进程、常驻抓取与浮窗")
    ap.add_argument("--once", action="store_true", help="只检查并拉起一次")
    args = ap.parse_args()

    if args.stop:
        stop_all()
        return

    sys.path.insert(0, str(BASE / "todo"))
    import process_lock
    if not process_lock.acquire("WeComTodoWatchdog"):
        return

    log("watchdog 启动，检查间隔 %d 秒" % CHECK_INTERVAL)
    while True:
        for name, pattern, rel_win, rel_posix in TARGETS:
            if process_count(pattern) == 0:
                try:
                    cmd = launch(rel_win, rel_posix)
                    log("已拉起 %s: %s" % (name, cmd))
                except Exception as e:
                    log("拉起 %s 失败：%s" % (name, e))
        if args.once:
            return
        time.sleep(CHECK_INTERVAL)


if __name__ == "__main__":
    main()
