# -*- coding: utf-8 -*-
"""fetch_all.bat 的模式总控：按 config.json 的 api.enabled 与连通测试自动选择方案。

统一不使用 Windows 定时任务，改由后台常驻 collector/auto_watch.py 按
config.json 的 collect.interval_min 固定间隔拉取；collector/watchdog.py
作为轻量守护进程，每 20 秒保活 auto_watch.py 与浮窗 desktop_todo.py。

三种结果（退出码供 bat 分支）：
  0  api           : 已启用大模型且连通测试通过 → 禁用 Windows 定时任务、启动后台常驻
                     collector/auto_watch.py（固定间隔抓取 + API 整理 + 浮窗保活），
                     bat 无需再跑手动抓取。
  1  workbuddy     : 未启用大模型 → 禁用 Windows 定时任务、启动后台常驻
                     collector/auto_watch.py（固定间隔抓取 + 浮窗保活），
                     由 WorkBuddy 自动化「WeCom Todo AI Triage」负责语义整理；bat 跑一轮抓取。
  2  connect_failed: 已启用大模型但连通测试没通过 → 明确提示，不改动任何任务或进程。

用法：
    py -3 todo/start_controller.py           # 实际执行模式切换
    py -3 todo/start_controller.py --dry-run # 只检测并打印决策，不改动任务/进程
    py -3 todo/start_controller.py --stop    # 停止守护进程、常驻抓取与浮窗
"""
import argparse
import datetime as dt
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

BASE = Path(__file__).resolve().parent.parent
if str(BASE) not in sys.path:
    sys.path.insert(0, str(BASE))
import config as app_config
import pc_db

TASK_NAME = "WeComTodoAutoWatch"
MODE_FILE = app_config.STATE_DIR / "mode.json"
NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)  # 由 pythonw 启动时禁止闪出 cmd 窗口


def run_ps(script: str, timeout: int = 60):
    return subprocess.run(
        ["powershell", "-NoProfile", "-Command", script],
        capture_output=True, text=True, timeout=timeout,
        encoding="utf-8", errors="replace", creationflags=NO_WINDOW,
    )


def api_connectivity_test():
    """只发固定测试句，不含聊天记录、不动待办。"""
    env = dict(os.environ)
    env["PYTHONIOENCODING"] = "utf-8"
    try:
        r = subprocess.run(
            [sys.executable, "todo/ai_triage_api.py", "--test"],
            cwd=str(BASE), capture_output=True, text=True, timeout=90,
            encoding="utf-8", errors="replace", env=env, creationflags=NO_WINDOW,
        )
        out = (r.stdout or "") + (r.stderr or "")
        ok = r.returncode == 0 and "连通性测试 OK" in out
        lines = [x.strip() for x in out.splitlines() if x.strip()]
        return ok, lines[-1] if lines else "(无输出)"
    except Exception as e:
        return False, "连通测试异常：%s" % e


def task_exists() -> bool:
    try:
        r = run_ps("(Get-ScheduledTask -TaskName '%s' -ErrorAction SilentlyContinue | Measure-Object).Count" % TASK_NAME)
        return r.stdout.strip() == "1"
    except Exception:
        return False


def register_task() -> bool:
    pyw = Path(sys.executable).with_name("pythonw.exe")
    if not pyw.exists():
        found = shutil.which("pythonw.exe")
        if not found:
            return False
        pyw = Path(found)
    script = (
        "$pyw = '%s'\n"
        "$dir = '%s'\n"
        "$action = New-ScheduledTaskAction -Execute $pyw "
        "-Argument ('\"' + $dir + '\\collector\\auto_watch.py\"') -WorkingDirectory $dir\n"
        "$trigger = New-ScheduledTaskTrigger -AtLogOn -User \"$env:USERDOMAIN\\$env:USERNAME\"\n"
        "$settings = New-ScheduledTaskSettingsSet -AllowStartIfOnBatteries "
        "-DontStopIfGoingOnBatteries -StartWhenAvailable -MultipleInstances IgnoreNew "
        "-ExecutionTimeLimit ([TimeSpan]::Zero)\n"
        "$principal = New-ScheduledTaskPrincipal -UserId \"$env:USERDOMAIN\\$env:USERNAME\" "
        "-LogonType Interactive -RunLevel Limited\n"
        "Register-ScheduledTask -TaskName '%s' -Action $action -Trigger $trigger "
        "-Settings $settings -Principal $principal "
        "-Description '企业微信待办：定时抓取并按配置整理' -Force -ErrorAction Stop | Out-Null\n"
        "'REGISTER_OK'"
    ) % (str(pyw), str(BASE), TASK_NAME)
    try:
        return "REGISTER_OK" in run_ps(script, timeout=90).stdout
    except Exception:
        return False


def stop_watch_processes():
    """停止守护进程、常驻抓取与浮窗（watchdog --stop 负责全部）。"""
    try:
        subprocess.run(
            [sys.executable, "collector/watchdog.py", "--stop"],
            cwd=str(BASE), capture_output=True, text=True, timeout=90,
            creationflags=NO_WINDOW,
        )
    except Exception:
        pass


def _daemon_running(pattern: str) -> bool:
    ps = (
        "(Get-CimInstance Win32_Process | Where-Object { "
        "$_.Name -like 'pythonw*' -and $_.CommandLine -like '*%s*' } "
        "| Measure-Object).Count" % pattern
    )
    try:
        return run_ps(ps).stdout.strip() != "0"
    except Exception:
        return False


def _launch_detached(rel_win: str, rel_posix: str) -> bool:
    pyw = Path(sys.executable).with_name("pythonw.exe")
    cmd = [str(pyw), rel_win] if pyw.exists() else ["py.exe", "-3w", rel_posix]
    flags = 0x00000008 | 0x00000200  # DETACHED_PROCESS | CREATE_NEW_PROCESS_GROUP
    try:
        subprocess.Popen(
            cmd, cwd=str(BASE), creationflags=flags,
            stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
        )
        return True
    except Exception:
        return False


def start_watch_daemon() -> bool:
    """启动守护进程与常驻抓取（已运行则跳过，不重复起）。"""
    ok_watchdog = _daemon_running("watchdog.py") or _launch_detached(
        "collector\\watchdog.py", "collector/watchdog.py"
    )
    ok_watch = _daemon_running("auto_watch.py") or _launch_detached(
        "collector\\auto_watch.py", "collector/auto_watch.py"
    )
    return bool(ok_watchdog and ok_watch)


def disable_windows_task(dry_run: bool) -> bool:
    """禁用并停止登录自启计划任务；常驻进程方案下始终调用。"""
    if dry_run:
        return True
    if task_exists():
        run_ps("Disable-ScheduledTask -TaskName '%s' -ErrorAction SilentlyContinue" % TASK_NAME)
        run_ps("Stop-ScheduledTask -TaskName '%s' -ErrorAction SilentlyContinue" % TASK_NAME)
    return True


def set_windows_task(enable: bool, dry_run: bool) -> bool:
    """保留兼容：仅 enable=True 时启用任务；常驻进程模式一律走 disable_windows_task。"""
    if not enable:
        stop_watch_processes()
        return disable_windows_task(dry_run)
    if dry_run:
        return True
    if not task_exists() and not register_task():
        return False
    run_ps("Enable-ScheduledTask -TaskName '%s' -ErrorAction SilentlyContinue" % TASK_NAME)
    return "Running" in run_ps("Start-ScheduledTask -TaskName '%s'; (Get-ScheduledTask -TaskName '%s').State" % (TASK_NAME, TASK_NAME)).stdout


def write_mode(mode: str, detail: str) -> None:
    try:
        pc_db.write_json(MODE_FILE, {
            "mode": mode,
            "detail": detail,
            "updated_at": dt.datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        })
    except (OSError, ValueError):
        pass


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--dry-run", action="store_true", help="只检测并输出决策，不改动定时任务或进程")
    ap.add_argument("--stop", action="store_true", help="停止守护进程、常驻抓取与浮窗")
    args = ap.parse_args()

    if args.stop:
        stop_watch_processes()
        print("[MODE] 已停止：守护进程 / 常驻抓取 / 待办浮窗")
        return 3

    api = app_config.get_api()
    enabled = bool(api.get("enabled"))
    app_config.sync_tools_config()

    interval = app_config.get_collect().get("interval_min", 5)
    if not enabled:
        print("[MODE] api.enabled=false -> 常驻进程方案（不用 Windows 定时任务）")
        disable_windows_task(args.dry_run)
        print("[MODE] Windows 定时任务 %s: 已禁用" % TASK_NAME)
        print("[MODE] WorkBuddy 自动化「WeCom Todo AI Triage」负责语义整理（api.enabled=true 时会自动让位）")
        if not args.dry_run:
            started = start_watch_daemon()
            print("[MODE] 后台常驻 collector/auto_watch.py: %s（每 %s 分钟固定拉取 + 浮窗保活）" % ("已启动" if started else "启动失败", interval))
        else:
            print("[MODE] (dry-run) 将启动后台常驻 collector/auto_watch.py（每 %s 分钟固定拉取）" % interval)
        write_mode("workbuddy", "API 未启用，常驻进程每 %s 分钟抓取 + WorkBuddy 语义整理（不用 Windows 定时任务）" % interval)
        return 1

    print("[MODE] api.enabled=true -> 正在做大模型连通性测试...")
    ok, detail = api_connectivity_test()
    print("[MODE] 连通测试: %s | %s" % ("通过" if ok else "没通过", detail))
    if not ok:
        print("[ERROR] 大模型连通性没通过，未改动任何常驻进程或定时任务。请检查 config.json 的 api.base_url / api_key / model。")
        write_mode("connect_failed", detail)
        return 2

    print("[MODE] 连通测试通过 -> 大模型方案（不用 Windows 定时任务）")
    disable_windows_task(args.dry_run)
    print("[MODE] Windows 定时任务 %s: 已禁用" % TASK_NAME)
    print("[MODE] WorkBuddy 自动化: api.enabled=true 时会自动让位，无需重复整理")
    if not args.dry_run:
        started = start_watch_daemon()
        print("[MODE] 后台常驻 collector/auto_watch.py: %s（每 %s 分钟固定拉取 + 整理 + 浮窗保活）" % ("已启动" if started else "启动失败", interval))
    else:
        print("[MODE] (dry-run) 将启动后台常驻 collector/auto_watch.py（每 %s 分钟固定拉取）" % interval)
    write_mode("api", "API 已启用且连通测试通过，后台常驻每 %s 分钟抓取并整理（不用 Windows 定时任务）" % interval)
    return 0


if __name__ == "__main__":
    sys.exit(main())
