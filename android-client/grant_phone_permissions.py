# -*- coding: utf-8 -*-
"""通过 ADB 为「企微待办·手机端」开启无障碍、通知使用权与电池白名单。

手机端同时启用屏幕文字采集与通知采集：
时间取「采集时间 + 通知时间对比」，有通知时间用通知时间，无通知时间按采集时间。
不 Root、不改系统文件，保留手机上已开启的其他无障碍/通知监听服务，不覆盖。
"""
import os
import pathlib
import subprocess
import sys

PKG = "com.example.wecomcapture"
A11Y = PKG + "/.WeComAccessibilityService"
NOTIFY = PKG + "/.WeComNotificationListener"


def find_adb() -> str:
    candidates = [
        os.path.expandvars(r"%LOCALAPPDATA%\WorkBuddyAndroidBuild\sdk\platform-tools\adb.exe"),
        r"C:\Users\Administrator\AppData\Local\WorkBuddyAndroidBuild\sdk\platform-tools\adb.exe",
    ]
    for c in candidates:
        if c and os.path.isfile(c):
            return c
    return "adb"


def run(adb: str, *args: str) -> str:
    p = subprocess.run([adb, *args], capture_output=True, text=True, encoding="utf-8", errors="replace")
    return (p.stdout + p.stderr).strip()


def sh(adb: str, cmd: str) -> str:
    return run(adb, "shell", cmd)


def append_item(adb: str, key: str, value: str) -> str:
    cur = sh(adb, "settings get secure " + key).strip()
    if cur in ("null", "", "None"):
        cur = value
    elif value not in cur.split(":"):
        cur = cur.rstrip(":") + ":" + value
    sh(adb, 'settings put secure %s "%s"' % (key, cur))
    return sh(adb, "settings get secure " + key).strip()


def main() -> int:
    adb = find_adb()
    print("使用 ADB:", adb)

    devices = run(adb, "devices")
    if not any("\tdevice" in line for line in devices.splitlines()):
        print("\n未检测到已连接的安卓手机。")
        print("请在手机：设置 → 更多设置 → 开发者选项 → 打开「USB 调试」，")
        print("用数据线连接电脑，并在手机弹窗点「允许 USB 调试」，然后重新运行本脚本。")
        print("\nADB 输出:\n" + devices)
        return 1

    print("\n[1/5] 解除 Android 13+ 受限设置...")
    print("  ", sh(adb, "appops set %s ACCESS_RESTRICTED_SETTINGS allow" % PKG) or "OK")

    print("[2/5] 开启无障碍服务（保留已有服务）...")
    a11y = append_item(adb, "enabled_accessibility_services", A11Y)
    sh(adb, "settings put secure accessibility_enabled 1")
    print("   enabled_accessibility_services =", a11y)

    print("[3/5] 开启通知使用权（保留已有服务）...")
    notif = append_item(adb, "enabled_notification_listeners", NOTIFY)
    print("   enabled_notification_listeners =", notif)

    print("[4/5] 加入电池优化白名单...")
    print("  ", sh(adb, "cmd deviceidle whitelist +%s" % PKG) or "OK")

    print("[5/5] 回读校验...")
    ok_a11y = A11Y in a11y
    ok_notif = NOTIFY in notif
    print("   无障碍已开启:", ok_a11y, "｜通知使用权已开启:", ok_notif)
    if ok_a11y and ok_notif:
        print("\n完成！打开手机上的「企微待办·手机端」，设置页顶部应显示「已开 · 已开」。")
        print("若省电策略仍显示限制，再到 应用信息 → 省电策略 选「无限制」。")
        return 0
    print("\n部分权限未生效，请确认手机上已安装本 App，且系统未拦截 ADB 设置。")
    return 2


if __name__ == "__main__":
    sys.exit(main())
