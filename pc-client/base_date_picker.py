# -*- coding: utf-8 -*-
"""新设备或重装首次运行时要求选择基准日，并写入 config.json。

基准日之前的内容不与服务端同步（服务端数据本身保留）；已确认过的设备
不会重复弹窗，可在电脑端浮窗右键菜单随时重新设置。
"""
import calendar
import datetime as dt
import json
import os
import sys
import tkinter as tk
from tkinter import font as tkfont, messagebox, ttk
from pathlib import Path

BASE = Path(__file__).resolve().parent
if str(BASE) not in sys.path:
    sys.path.insert(0, str(BASE))
import config as app_config

CONFIG_FILE = BASE / "config.json"
CONFIRM_FILE = BASE / "state" / ".base_date_confirmed.json"

BG = "#1f2430"
CARD = "#283042"
TEXT = "#eef2fa"
MUTED = "#93a0b8"
ACCENT = "#4c9aff"


def is_confirmed() -> bool:
    return CONFIRM_FILE.exists()


def save_base_date(value: str) -> str:
    """校验并写入 config.json 的 base_date，同时标记已确认；空串表示不限基准日。"""
    value = str(value or "").strip()
    if value:
        value = dt.datetime.strptime(value, "%Y-%m-%d").strftime("%Y-%m-%d")
    try:
        cfg = json.loads(CONFIG_FILE.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        cfg = {}
    cfg["base_date"] = value
    tmp = CONFIG_FILE.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(cfg, ensure_ascii=False, indent=4), encoding="utf-8")
    os.replace(tmp, CONFIG_FILE)
    CONFIRM_FILE.parent.mkdir(parents=True, exist_ok=True)
    CONFIRM_FILE.write_text(json.dumps({"base_date": value,
        "confirmed_at": dt.datetime.now().strftime("%Y-%m-%d %H:%M:%S")}, ensure_ascii=False),
        encoding="utf-8")
    return value


def pick_base_date(force: bool = False, parent=None) -> str | None:
    """弹窗选择基准日；返回 YYYY-MM-DD，取消返回 None（强制模式下不返回 None）。

    parent 为浮窗根窗口时改用 Toplevel + wait_window，避免在一个 Tk 进程里
    嵌套第二个 Tk()/mainloop() 导致弹窗被遮挡或无法操作。
    """
    if not force and is_confirmed():
        return app_config.get_base_date()

    default = app_config.get_base_date() or dt.date.today().strftime("%Y-%m-%d")
    root = tk.Toplevel(parent) if parent is not None else tk.Tk()
    if parent is None:
        root.withdraw()
    root.title("设置基准日" if force else "首次运行：选择基准日")
    root.configure(bg=BG)
    root.resizable(False, False)
    root.attributes("-topmost", True)
    if parent is not None:
        root.transient(parent)
        root.grab_set()
    f_main = tkfont.Font(family="Microsoft YaHei UI", size=11)
    f_small = tkfont.Font(family="Microsoft YaHei UI", size=9)
    style = ttk.Style(root)
    try:
        style.theme_use("clam")
        style.configure("TCombobox", fieldbackground=CARD, background=CARD,
                        foreground=TEXT, selectbackground=ACCENT,
                        selectforeground="#FFFFFF", borderwidth=0)
    except tk.TclError:
        pass

    tk.Label(root, text="设置待办基准日" if force else "首次运行：请选择待办基准日",
             bg=BG, fg=TEXT, font=f_main, anchor="w").pack(fill="x", padx=18, pady=(16, 6))
    tk.Label(root, text="当前：%s。基准日之前的记录不同步（服务端数据保留）。" % (default or "不限"),
             bg=BG, fg=MUTED, font=f_small, anchor="w", wraplength=330,
             justify="left").pack(fill="x", padx=18, pady=(0, 12))

    today = dt.date.today()
    try:
        d0 = dt.datetime.strptime(default, "%Y-%m-%d").date()
    except ValueError:
        d0 = today

    years = [str(y) for y in range(2020, 2037)]
    months = [str(m) for m in range(1, 13)]
    var_y = tk.StringVar(value=str(d0.year))
    var_m = tk.StringVar(value=str(d0.month))
    var_d = tk.StringVar(value=str(d0.day))

    row = tk.Frame(root, bg=BG)
    row.pack(fill="x", padx=18, pady=(0, 8))
    cbs = {}
    for label, var, values, width in (
        ("年", var_y, years, 6), ("月", var_m, months, 4),
        ("日", var_d, [str(x) for x in range(1, 32)], 4),
    ):
        tk.Label(row, text=label, bg=BG, fg=MUTED, font=f_main).pack(side="left", padx=(0, 4))
        cb = ttk.Combobox(row, textvariable=var, values=values, width=width,
                          state="readonly", font=f_main)
        cb.pack(side="left", padx=(0, 12))
        cbs[label] = cb

    def refresh_days(*_):
        try:
            y, m = int(var_y.get()), int(var_m.get())
            max_day = calendar.monthrange(y, m)[1]
        except ValueError:
            max_day = 31
        days = [str(x) for x in range(1, max_day + 1)]
        cbs["日"]["values"] = days
        try:
            cur = int(var_d.get())
        except ValueError:
            cur = 1
        var_d.set(str(min(max(cur, 1), max_day)))

    cbs["年"].bind("<<ComboboxSelected>>", refresh_days)
    cbs["月"].bind("<<ComboboxSelected>>", refresh_days)
    refresh_days()

    def apply_date(value: str):
        d = dt.datetime.strptime(value, "%Y-%m-%d").date()
        var_y.set(str(d.year))
        var_m.set(str(d.month))
        var_d.set(str(d.day))
        refresh_days()

    quick = tk.Frame(root, bg=BG)
    quick.pack(padx=18, pady=(0, 10))
    for label, days in (("今天", 0), ("近 7 天", 7), ("近 30 天", 30)):
        d = (today - dt.timedelta(days=days)).strftime("%Y-%m-%d")
        tk.Button(quick, text=label, command=lambda v=d: apply_date(v),
                  bg=CARD, fg=TEXT, font=f_small, relief="flat",
                  padx=8, pady=4).pack(side="left", padx=(0, 6))

    result = {"value": None}

    def clear_date():
        result["value"] = save_base_date("")
        root.destroy()

    tk.Button(quick, text="全部（不限）", command=clear_date,
              bg=CARD, fg=ACCENT, font=f_small, relief="flat",
              padx=8, pady=4).pack(side="left", padx=(0, 6))

    def submit():
        try:
            value = "%s-%02d-%02d" % (var_y.get(), int(var_m.get()), int(var_d.get()))
            result["value"] = save_base_date(value)
            root.destroy()
        except (ValueError, TypeError):
            messagebox.showwarning("基准日", "请选择年、月、日")

    bar = tk.Frame(root, bg=BG)
    bar.pack(fill="x", padx=18, pady=(4, 16))
    tk.Button(bar, text="确定", command=submit, bg=ACCENT, fg="#FFFFFF",
              relief="flat", width=10, font=f_main).pack(side="right")
    if not force:
        tk.Button(bar, text="取消", command=root.destroy, bg=CARD, fg=TEXT,
                  relief="flat", width=10, font=f_main).pack(side="right", padx=8)

    root.update_idletasks()
    w, h = 380, 270
    x = (root.winfo_screenwidth() - w) // 2
    y = (root.winfo_screenheight() - h) // 2
    root.geometry(f"{w}x{h}+{x}+{y}")
    if parent is None:
        root.deiconify()
        root.mainloop()
    else:
        root.wait_window(root)
    return result["value"]


if __name__ == "__main__":
    import argparse
    ap = argparse.ArgumentParser()
    ap.add_argument("--force", action="store_true", help="无论是否确认过都重新选择")
    ap.add_argument("--set", default="", help="直接设置基准日 YYYY-MM-DD（无弹窗）")
    args = ap.parse_args()
    if args.set:
        print("基准日已设置:", save_base_date(args.set))
    else:
        chosen = pick_base_date(force=args.force)
        if chosen:
            print("基准日:", chosen)
        else:
            print("未选择基准日，已取消启动", file=sys.stderr)
            sys.exit(1)
