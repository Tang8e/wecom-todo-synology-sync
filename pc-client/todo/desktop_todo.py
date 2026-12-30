# -*- coding: utf-8 -*-
"""Windows 桌面置顶待办浮窗（零第三方依赖，Python 3.8+）。

与 WorkBuddy 的对接方式：
  WorkBuddy 负责把整理出的待办写入同目录 todos.json，格式：
  {
    "items": [
      {"id": "唯一ID", "text": "待办内容", "source": "来源会话", "time": "14:20", "done": false}
    ]
  }
  本程序每 2 秒检测一次文件变化；新增未完成项时自动置顶提醒。
  勾选/取消勾选会写回 todos.json，并保留用户已勾选状态（按 id 合并）。
"""

import calendar
import hashlib
import json
import os
import sys
import tempfile
import threading
import time
from pathlib import Path

import tkinter as tk
from tkinter import font as tkfont
from tkinter import ttk

BASE_DIR = Path(__file__).resolve().parent
ROOT = BASE_DIR.parent if (BASE_DIR.parent / "config.json").exists() else BASE_DIR
for _p in (str(BASE_DIR), str(ROOT)):
    if _p not in sys.path:
        sys.path.insert(0, _p)
import config as app_config
import pc_db
import pc_log
import todo_state
STATE_DIR = ROOT / "state"
DATA_FILE = STATE_DIR / "todos.json"
POS_FILE = STATE_DIR / ".window_pos.json"
POLL_MS = 2000
BALANCE_AUTO_INTERVAL = 30 * 60  # 余额自动查询间隔（秒），GET /user/balance 不计费
WIN_W, WIN_H = 330, 500
TAB_W, TAB_H = 30, 130
PAGE_BATCH = 30          # 首屏立即渲染条数，其余在主线程空闲帧分批预加载到内存
PRELOAD_CHUNK = 15       # 每个空闲帧预创建的控件行数
PRELOAD_DELAY_MS = 10
DOCK_GAP = 0  # 贴齐屏幕右边缘，与右侧其他窗口边框对齐

BG = "#1f2430"
HEADER = "#2a3142"
CARD = "#283042"
TEXT = "#eef2fa"
MUTED = "#93a0b8"
ACCENT = "#4c9aff"
DONE_BG = "#202632"
DONE_TEXT = "#78849a"
HIGHLIGHT = "#e0a33a"
LOW = "#ff6b6b"


atomic_write_json = pc_db.write_json


def normalize_items(raw) -> list:
    items = []
    seen = set()
    src = raw.get("items", []) if isinstance(raw, dict) else (raw if isinstance(raw, list) else [])
    for row in src:
        if not isinstance(row, dict):
            continue
        text = str(row.get("text") or "").strip()
        if not text:
            continue
        item_id = str(row.get("id") or hashlib.md5(text.encode("utf-8")).hexdigest()[:12])
        if item_id in seen:
            continue
        seen.add(item_id)
        date_val = str(row.get("date") or "").strip()
        if not date_val:
            t = str(row.get("time") or "")
            date_val = t[:10] if len(t) >= 10 and t[4] == "-" else ""
        items.append({
            "id": item_id,
            "mark": str(row.get("mark") or "").strip(),
            "content_mark": str(row.get("content_mark") or "").strip(),
            "text": text,
            "source": str(row.get("source") or ""),
            "time": str(row.get("time") or ""),
            "date": date_val,
            "due_time": todo_state.normalize_due_time(row.get("due_time")),
            "done": bool(row.get("done", False)),
            "deleted": bool(row.get("deleted", False)),
            "deleted_at": str(row.get("deleted_at") or ""),
            "pre_delete_done": row.get("pre_delete_done"),
            "updated_at": str(row.get("updated_at") or ""),
            "state_changed_at": todo_state.epoch_of(row.get("state_changed_at"))
                                or todo_state.epoch_of(row.get("updated_at")),
        })
    return items


def within_base_date(items: list, base_date: str) -> list:
    """只显示基准日及之后产生的待办；无日期的旧条目默认保留。"""
    if not base_date:
        return items
    return [x for x in items if not x.get("date") or x["date"] >= base_date]


def load_raw_items(path: Path | None = None) -> list:
    """读取全部条目（不按基准日过滤），用于写回时保护基准日之前的历史数据。

    注意：读取失败（如数据库被其他进程短暂锁住）时绝不能写入空列表，
    否则一次瞬时异常就会把整张 todos 表清空。
    """
    path = path or DATA_FILE
    data = pc_db.read_json(path, None)
    if data is None:
        return []
    if not isinstance(data, dict):
        return []
    return normalize_items(data)


def load_state(path: Path | None = None) -> list:
    return within_base_date(load_raw_items(path or DATA_FILE), app_config.get_base_date())


def merge_items(current: list, incoming: list) -> list:
    """按 mark 合并，保留编辑/软删除字段；双方都有时以较新的 updated_at 为准。"""
    return todo_state.merge_todo_items(current, incoming)


def save_items(items: list, path: Path | None = None) -> None:
    atomic_write_json(path or DATA_FILE, {"items": items})


class DueTimeSelector(tk.Frame):
    """完成时间下拉选择器：年/月/日/时/分全部点选，不手打；支持一键清除。"""

    def __init__(self, master, initial: str = ""):
        super().__init__(master, bg=BG)
        now = time.localtime()
        self.year = ttk.Combobox(self, state="readonly", width=5,
                                 values=[str(y) for y in range(now.tm_year, now.tm_year + 3)])
        self.month = ttk.Combobox(self, state="readonly", width=3,
                                  values=["%02d" % m for m in range(1, 13)])
        self.day = ttk.Combobox(self, state="readonly", width=3,
                                values=["%02d" % d for d in range(1, 32)])
        self.hour = ttk.Combobox(self, state="readonly", width=3,
                                 values=["%02d" % h for h in range(24)])
        self.minute = ttk.Combobox(self, state="readonly", width=3,
                                   values=["%02d" % m for m in range(60)])
        for w in (self.year, self.month, self.day, self.hour, self.minute):
            w.pack(side="left", padx=1)
        small_font = tkfont.Font(family="Microsoft YaHei UI", size=8)
        tk.Label(self, text="时", bg=BG, fg=MUTED, font=small_font).pack(side="left", padx=2)
        tk.Button(self, text="清除", command=self.clear, bg=CARD, fg=MUTED,
                  relief="flat", font=small_font, width=5).pack(side="left", padx=6)
        self.month.bind("<<ComboboxSelected>>", lambda e: self._fix_days())
        self.year.bind("<<ComboboxSelected>>", lambda e: self._fix_days())
        self.set(initial)

    def _fix_days(self):
        try:
            y, m = int(self.year.get()), int(self.month.get())
            max_day = calendar.monthrange(y, m)[1]
        except (ValueError, TypeError):
            max_day = 31
        self.day.configure(values=["%02d" % d for d in range(1, max_day + 1)])
        try:
            if int(self.day.get()) > max_day:
                self.day.set("%02d" % max_day)
        except (ValueError, TypeError):
            pass

    def set(self, value: str):
        v = todo_state.normalize_due_time(value)
        if not v:
            self.clear()
            return
        y, md = v.split(" ", 1)
        yyyy, mm, dd = y.split("-")
        hh, mi = md.split(":")
        self.year.set(yyyy)
        self.month.set(mm)
        self._fix_days()
        self.day.set(dd)
        self.hour.set(hh)
        self.minute.set(mi)

    def clear(self):
        for w in (self.year, self.month, self.day, self.hour, self.minute):
            w.set("")
        self._fix_days()

    def get(self) -> str:
        vals = [w.get() for w in (self.year, self.month, self.day, self.hour, self.minute)]
        if not all(vals):
            return ""
        return "%s-%s-%s %s:%s" % tuple(vals)


class TodoWindow:
    def __init__(self):
        self.root = tk.Tk()
        self.root.withdraw()
        self.root.overrideredirect(True)
        self.root.attributes("-topmost", True)
        self.root.configure(bg=BG)

        self.items = load_state()
        self.signature = self._sig(self.items)
        self.hidden = False
        self._drag = None
        self._highlight_until = 0
        self._balance_busy = False
        self._sync_busy = False
        self._balance_result = None
        self._last_balance_at = 0
        self._cache_sig = None
        self._today_sig = None
        self.todo_tab = 0          # 0=待办 1=已完成 2=已删除
        self.row_map = {}          # 当前页 item_id -> 行控件，勾选时只销毁单行
        self.pages = []            # 三页容器常驻，切换页面仅显示/隐藏，不销毁重建
        self.page_dirty = [True, True, True]
        self._write_pending = 0    # 后台写盘期间暂停轮询覆盖，避免勾选状态被旧数据回滚
        self._write_lock = threading.Lock()
        self._new_alert_count = 0  # 未查看的新待办条数（顶栏「+N 条新待办」）
        self._alert_seq = 0        # 触发提示时的服务端 seq，用于跨端已查看清除
        self._flash_job = None
        self._flash_step = 0
        self._pointer_inside = False
        self._leave_job = None
        self._last_sound_at = 0

        self.font_main = tkfont.Font(family="Microsoft YaHei UI", size=10)
        self.font_small = tkfont.Font(family="Microsoft YaHei UI", size=8)
        self.font_title = tkfont.Font(family="Microsoft YaHei UI", size=10, weight="bold")
        self.font_done = tkfont.Font(family="Microsoft YaHei UI", size=10, overstrike=1)

        self._build_main()
        self._build_tab()

        sw, sh = self.root.winfo_screenwidth(), self.root.winfo_screenheight()
        win_h = min(WIN_H, sh - 80)
        win_x = sw - WIN_W - DOCK_GAP
        win_y = 60
        self._win_size = (WIN_W, win_h)
        saved = pc_db.read_json(POS_FILE, {}) or {}
        saved = saved if isinstance(saved, dict) else {}
        if "win_x" in saved and "win_y" in saved:
            # 记住的位置按当前屏幕范围钳制，换不同分辨率电脑也不会跑到屏幕外
            win_x, win_y = self._clamp_pos(saved["win_x"], saved["win_y"], WIN_W, win_h)
        self.root.geometry(f"{WIN_W}x{win_h}+{win_x}+{win_y}")
        # 缩小标签始终吸附屏幕左/右侧边缘；纵向按记住位置恢复
        tab_x, tab_y = win_x + WIN_W - TAB_W, win_y + win_h - TAB_H
        if "tab_x" in saved and "tab_y" in saved:
            tab_x, tab_y = self._snap_tab_side(saved["tab_x"], saved["tab_y"])
        else:
            tab_x, tab_y = self._snap_tab_side(tab_x, tab_y)
        self.tab.geometry(f"{TAB_W}x{TAB_H}+{tab_x}+{tab_y}")
        # 主窗口坐标是最小化/还原的唯一锚点，不用 winfo_rooty() 反推，避免每轮累积漂移
        self._win_pos = (win_x, win_y)
        self._tab_pos = (tab_x, tab_y)
        if bool(saved.get("hidden")):
            self.hidden = True
            self.root.withdraw()
            self.tab.deiconify()
            self.tab.attributes("-topmost", True)

        self.root.bind("<Button-3>", self._menu)
        self.tab.bind("<Button-3>", self._menu)
        # 鼠标划入浮窗/缩略标签即清除「+N 条新待办」提示，并同步已查看进度到其他端
        for w in (self.root, self.tab):
            w.bind("<Enter>", self._on_pointer_enter)
            w.bind("<Motion>", self._on_pointer_enter)
            w.bind("<Leave>", self._on_pointer_leave)
        if not self.hidden:
            self.root.deiconify()
        self._refresh_cache_stats()
        self._refresh_today_cost()
        self._refresh_server_status()
        self._query_balance(silent=True)  # 启动后自动查一次余额（只读、不计费）
        self.refresh()
        self._poll()

    @staticmethod
    def _sig(items: list) -> str:
        # 按 id 排序后再算签名：避免内存排序与磁盘顺序不同导致每轮误判「有变化」
        ordered = sorted(items, key=lambda x: str(x.get("id") or ""))
        return hashlib.md5(
            json.dumps(ordered, ensure_ascii=False, sort_keys=True).encode("utf-8")
        ).hexdigest()

    def _build_main(self):
        self.header = tk.Frame(self.root, bg=HEADER, height=34)
        self.header.pack(fill="x", side="top")
        self.header.pack_propagate(False)

        self.title_lbl = tk.Label(
            self.header, text="工作待办", bg=HEADER, fg=TEXT,
            font=self.font_title, anchor="w", padx=12
        )
        self.title_lbl.pack(side="left", fill="x", expand=True)

        # 右上角唯一隐藏按钮：常驻显示「-」，点击收起整个浮窗（缩成侧边「待办」标签）；
        # 点群晖状态同步完成时短暂显示 ✓ 提示，再恢复「-」
        self.sync_btn = tk.Label(
            self.header, text="-", bg=HEADER, fg=MUTED, font=self.font_title,
            width=3, cursor="hand2"
        )
        self.sync_btn.pack(side="right", fill="y")
        self.sync_btn.bind("<Button-1>", lambda e: self.hide())

        self.status_lbl = tk.Label(
            self.header, text="○ 未检测", bg=HEADER, fg=MUTED,
            font=self.font_small, cursor="hand2", width=9
        )
        self.status_lbl.pack(side="right", fill="y")
        self.status_lbl.bind("<Button-1>", lambda e: self._manual_sync())

        # 基准日仅作状态显示，不弹窗；需要调整时仍可从右键菜单「设置基准日」进入
        self.date_btn = tk.Label(
            self.header, text="基准日", bg=HEADER, fg=MUTED,
            font=self.font_small, width=10
        )
        self.date_btn.pack(side="right", fill="y")

        self.add_btn = tk.Label(
            self.header, text="＋", bg=HEADER, fg=ACCENT, font=self.font_title,
            width=3, cursor="hand2"
        )
        self.add_btn.pack(side="right", fill="y")
        self.add_btn.bind("<Button-1>", lambda e: self._manual_add())

        self.header.bind("<ButtonPress-1>", self._start_drag)
        self.header.bind("<B1-Motion>", self._on_drag)
        self.header.bind("<ButtonRelease-1>", self._end_drag)
        self.title_lbl.bind("<ButtonPress-1>", self._start_drag)
        self.title_lbl.bind("<B1-Motion>", self._on_drag)
        self.title_lbl.bind("<ButtonRelease-1>", self._end_drag)

        # 三页切换栏：待办 / 已完成 / 已删除
        self.tab_bar = tk.Frame(self.root, bg=HEADER, height=30)
        self.tab_bar.pack(fill="x", side="top")
        self.tab_bar.pack_propagate(False)
        self.tab_labels = []
        for idx, name in enumerate(("待办", "已完成", "已删除")):
            lbl = tk.Label(
                self.tab_bar, text=name, bg=HEADER, fg=MUTED,
                font=self.font_title, cursor="hand2"
            )
            lbl.pack(side="left", fill="both", expand=True)
            lbl.bind("<Button-1>", lambda e, i=idx: self._switch_tab(i))
            self.tab_labels.append(lbl)

        self.footer = tk.Frame(self.root, bg=HEADER)
        self.footer.pack(side="bottom", fill="x")

        self.balance_bar = tk.Frame(self.footer, bg=HEADER, height=28)
        self.balance_bar.pack(fill="x")
        self.balance_bar.pack_propagate(False)
        self.today_lbl = tk.Label(
            self.balance_bar, text="今日消费 ≈¥0", bg=HEADER, fg=MUTED,
            font=self.font_small, cursor="hand2", anchor="e", padx=10
        )
        self.today_lbl.pack(side="right")
        self.today_lbl.bind("<Button-1>", lambda e: self._refresh_money())
        self.balance_lbl = tk.Label(
            self.balance_bar, text="查询余额", bg=HEADER, fg=ACCENT,
            font=self.font_small, cursor="hand2", anchor="w", padx=12
        )
        self.balance_lbl.pack(side="left", fill="both", expand=True)
        self.balance_lbl.bind("<Button-1>", lambda e: self._query_balance())

        self.cache_bar = tk.Frame(self.footer, bg=HEADER, height=22)
        self.cache_bar.pack(fill="x")
        self.cache_bar.pack_propagate(False)
        self.cache_hit_lbl = tk.Label(
            self.cache_bar, text="缓存命中输入 0", bg=HEADER, fg=ACCENT,
            font=self.font_small, cursor="hand2", anchor="w", padx=8
        )
        self.cache_hit_lbl.pack(side="left")
        self.cache_miss_lbl = tk.Label(
            self.cache_bar, text="缓存未命中输入 0", bg=HEADER, fg=MUTED,
            font=self.font_small, cursor="hand2", anchor="w", padx=6
        )
        self.cache_miss_lbl.pack(side="left")
        self.output_lbl = tk.Label(
            self.cache_bar, text="输出 token 0", bg=HEADER, fg=MUTED,
            font=self.font_small, cursor="hand2", anchor="e", padx=8
        )
        self.output_lbl.pack(side="right")
        self.cache_hit_lbl.bind("<Button-1>", lambda e: self._refresh_cache_stats())
        self.cache_miss_lbl.bind("<Button-1>", lambda e: self._refresh_cache_stats())
        self.output_lbl.bind("<Button-1>", lambda e: self._refresh_cache_stats())

        # 不显示原生滚动条（浅色 6px 竖条会挤占正文右侧，导致与上下栏不齐）；
        # 仍保留鼠标滚轮滚动，正文铺满窗口宽度。
        self.canvas = tk.Canvas(self.root, bg=BG, highlightthickness=0, bd=0)
        self.canvas.pack(fill="both", expand=True)

        self.body = tk.Frame(self.canvas, bg=BG, padx=10, pady=8)
        self.body.pack_propagate(False)
        self.canvas_window = self.canvas.create_window((0, 0), window=self.body, anchor="nw")
        self.body.bind("<Configure>", lambda e: self.canvas.configure(scrollregion=self.canvas.bbox("all")))
        self.canvas.bind("<Configure>", lambda e: (
            self.canvas.itemconfig(self.canvas_window, width=e.width),
            self.root.after_idle(self._sync_scroll)
        ))
        self.root.bind_all("<MouseWheel>", self._wheel)
        # 三页用 place 叠放同一区域，切换只 tkraise 抬升层级，不 pack_forget/pack，消除闪烁
        self.pages = [tk.Frame(self.body, bg=BG) for _ in range(3)]
        for i, page in enumerate(self.pages):
            page.place(x=0, y=0, relwidth=1.0)
            page.bind("<Configure>", lambda e, idx=i: (
                self.root.after_idle(self._sync_scroll) if idx == self.todo_tab else None))
        self.row_maps = [{}, {}, {}]
        self.page_items = [[], [], []]
        self.page_loaded = [0, 0, 0]
        self._preload_tasks = []   # (page_idx, item) 待预加载控件
        self._preload_job = None   # root.after 任务 ID
        self._tab_state = []

    def _build_tab(self):
        self.tab = tk.Toplevel(self.root)
        self.tab.overrideredirect(True)
        self.tab.attributes("-topmost", True)
        self.tab.configure(bg=HEADER)
        self.tab.withdraw()
        lbl = tk.Label(
            self.tab, text="待\n\n办", bg=HEADER, fg=TEXT,
            font=self.font_title, cursor="hand2", relief="flat"
        )
        lbl.pack(fill="both", expand=True)
        lbl.bind("<Button-1>", lambda e: self.show())
        self.tab.bind("<ButtonPress-1>", self._start_drag)
        self.tab.bind("<B1-Motion>", self._on_drag)
        self.tab.bind("<ButtonRelease-1>", self._end_drag)

    def _query_balance(self, silent: bool = False):
        if self._balance_busy:
            return
        self._balance_busy = True
        self._last_balance_at = time.time()
        if not silent:
            self.balance_lbl.configure(text="查询余额中...", fg=MUTED)
        def worker():
            try:
                import balance
                ok, msg, low = balance.query_balance_detail()
            except Exception as e:
                pc_log.log_error("balance", e)
                ok, msg, low = False, "余额查询异常：%s" % str(e)[:60], False
            self._balance_result = (ok, msg, silent, low)
        threading.Thread(target=worker, daemon=True).start()

    def _balance_done(self, ok: bool, msg: str, silent: bool = False, low: bool = False):
        self._balance_busy = False
        if low:
            import balance
            text = balance.format_low(msg) if ok else msg
            fg = LOW
        else:
            text = msg
            fg = TEXT if ok else HIGHLIGHT
        self.balance_lbl.configure(text=str(text)[:60], fg=fg)

    def _refresh_today_cost(self):
        """从 state/usage_stats.json 读取今日消费估算，有变化才更新。"""
        try:
            import usage_stats
            text = usage_stats.format_today()
            if text != self._today_sig:
                self._today_sig = text
                self.today_lbl.configure(text=text)
        except Exception as e:
            print("today cost error:", e, file=sys.stderr)

    def _refresh_money(self):
        self._query_balance()
        self._refresh_today_cost()

    def _refresh_cache_stats(self):
        """从 state/usage_stats.json 读取累计缓存命中/未命中输入 tokens。"""
        try:
            import usage_stats
            stats = usage_stats.load_stats()
            hit = int(stats.get("cache_hit_tokens") or 0)
            miss = int(stats.get("cache_miss_tokens") or 0)
            output = int(stats.get("completion_tokens") or 0)
            sig = (hit, miss, output)
            if sig == self._cache_sig:
                return
            self._cache_sig = sig
            self.cache_hit_lbl.configure(text="缓存命中输入 %d" % hit)
            self.cache_miss_lbl.configure(text="缓存未命中输入 %d" % miss)
            self.output_lbl.configure(text="输出 token %d" % output)
        except Exception as e:
            print("cache stats error:", e, file=sys.stderr)

    def _wheel(self, event):
        if self.hidden:
            return
        # 弹窗（编辑/添加待办）或 Combobox 下拉列表滚动时，不带动主浮窗滚动
        try:
            if event.widget.winfo_toplevel() is not self.root:
                return
            cls = event.widget.winfo_class()
            if cls in ("TCombobox", "Listbox", "Spinbox", "TEntry"):
                return
        except tk.TclError:
            return
        self.canvas.yview_scroll(int(-1 * (event.delta / 120)), "units")
        if event.delta < 0:
            try:
                _, bottom = self.canvas.yview()
                if bottom >= 0.92:
                    self._flush_preload_for(self.todo_tab)
            except tk.TclError:
                pass

    def _screen_bounds(self):
        """返回虚拟桌面范围，兼容不同分辨率与多显示器。"""
        try:
            vx, vy = self.root.winfo_vrootx(), self.root.winfo_vrooty()
            vw, vh = self.root.winfo_vrootwidth(), self.root.winfo_vrootheight()
            if vw > 0 and vh > 0:
                return vx, vy, vw, vh
        except tk.TclError:
            pass
        return 0, 0, self.root.winfo_screenwidth(), self.root.winfo_screenheight()

    def _clamp_pos(self, x, y, w, h):
        """把窗口坐标限制在虚拟桌面内，换分辨率或换电脑也不会跑到屏幕外。"""
        vx, vy, vw, vh = self._screen_bounds()
        x = int(max(vx, min(int(x), vx + vw - w)))
        y = int(max(vy, min(int(y), vy + vh - 40)))
        return x, y

    def _snap_tab_side(self, x, y):
        """最小化「待办」小标签始终吸附虚拟桌面左/右侧边缘，纵向位置保留。"""
        vx, vy, vw, vh = self._screen_bounds()
        left, right = vx, vx + vw - TAB_W
        sx = left if abs(int(x) - left) <= abs(right - int(x)) else right
        sy = int(max(vy, min(int(y), vy + vh - TAB_H)))
        return sx, sy

    def _snap_window_edge(self, x, y, w, h):
        """主窗口松手时靠近屏幕左/右边缘（60px 内）自动吸附，否则保持放下位置。"""
        vx, vy, vw, vh = self._screen_bounds()
        left, right = vx, vx + vw - w
        thresh = 60
        if abs(int(x) - left) <= thresh:
            x = left
        elif abs(int(x) - right) <= thresh:
            x = right
        return int(x), int(y)

    def _save_window_pos(self):
        try:
            pc_db.write_json(POS_FILE, {
                "win_x": int(self._win_pos[0]), "win_y": int(self._win_pos[1]),
                "tab_x": int(self._tab_pos[0]), "tab_y": int(self._tab_pos[1]),
                "hidden": 1 if self.hidden else 0,
            })
        except Exception as e:
            pc_log.log_error("ui_save_pos", e)

    def _enforce_window_pos(self):
        """非拖动时按记忆位置归位：防止系统挪动、分辨率变化导致浮窗/小标签漂移。"""
        if self._drag:
            return
        try:
            win = self.tab if self.hidden else self.root
            if not win.winfo_ismapped():
                return
            w, h = (TAB_W, TAB_H) if self.hidden else self._win_size
            exp_x, exp_y = self._tab_pos if self.hidden else self._win_pos
            exp_x, exp_y = (self._snap_tab_side(exp_x, exp_y) if self.hidden
                            else self._clamp_pos(exp_x, exp_y, w, h))
            if (exp_x, exp_y) != (self._tab_pos if self.hidden else self._win_pos):
                if self.hidden:
                    self._tab_pos = (exp_x, exp_y)
                else:
                    self._win_pos = (exp_x, exp_y)
                self._save_window_pos()
            act_x, act_y = win.winfo_rootx(), win.winfo_rooty()
            if abs(act_x - exp_x) > 2 or abs(act_y - exp_y) > 2:
                win.geometry(f"+{exp_x}+{exp_y}")
        except tk.TclError:
            pass

    def _start_drag(self, event):
        target = self.tab if self.hidden else self.root
        # 始终以顶层窗口坐标为基准，避免子控件 padx 造成拖动/收起时位置漂移
        root_x, root_y = target.winfo_rootx(), target.winfo_rooty()
        self._drag = (event.x_root - root_x, event.y_root - root_y, target)

    def _on_drag(self, event):
        if not self._drag:
            return
        dx, dy, target = self._drag
        w, h = (TAB_W, TAB_H) if self.hidden else self._win_size
        x, y = self._clamp_pos(event.x_root - dx, event.y_root - dy, w, h)
        if self.hidden:
            # 小标签拖动过程中可横向移动，松手时自动吸附到最近侧边
            self._tab_pos = (x, y)
        else:
            self._win_pos = (x, y)
        target.geometry(f"+{x}+{y}")

    def _end_drag(self, event):
        # 主窗口靠近边缘自动吸附、其余位置记住放下位置；最小化小标签始终吸附到屏幕侧边
        if not self._drag:
            return
        self._drag = None
        if self.hidden:
            tx, ty = self._snap_tab_side(*self._tab_pos)
            self._tab_pos = (tx, ty)
            self.tab.geometry(f"+{tx}+{ty}")
        else:
            wx, wy = self._snap_window_edge(*self._win_pos, *self._win_size)
            self._win_pos = (wx, wy)
            self.root.geometry(f"+{wx}+{wy}")
        self._enforce_window_pos()
        self._save_window_pos()

    def _align_tab_to_root(self):
        """缩小：小标签吸附到最近侧边，纵向跟随主窗口底部并保留原贴边侧。"""
        rx, ry = self._win_pos
        rh = self._win_size[1]
        vx, vy, vw, vh = self._screen_bounds()
        left, right = vx, vx + vw - TAB_W
        on_left = abs(self._tab_pos[0] - left) <= abs(self._tab_pos[0] - right)
        tx, ty = self._snap_tab_side(left if on_left else right, ry + rh - TAB_H)
        self._tab_pos = (tx, ty)
        self.tab.geometry(f"{TAB_W}x{TAB_H}+{tx}+{ty}")

    def _align_root_to_tab(self):
        """展开：直接还原到最小化前记住的主窗口位置，不从小标签反推，杜绝累积漂移。"""
        rx, ry = self._clamp_pos(self._win_pos[0], self._win_pos[1], *self._win_size)
        self._win_pos = (rx, ry)
        self.root.geometry(f"+{rx}+{ry}")

    def hide(self):
        self._align_tab_to_root()
        self.hidden = True
        self.root.withdraw()
        self.tab.deiconify()
        self.tab.attributes("-topmost", True)
        self._save_window_pos()

    def show(self):
        self._align_root_to_tab()
        self.hidden = False
        self.tab.withdraw()
        self.root.deiconify()
        self._bring_front()
        self._save_window_pos()

    def _bring_front(self):
        self.root.attributes("-topmost", True)
        self.root.lift()
        if self.hidden:
            self.show()
        self._highlight_until = time.time() + 3
        self.header.configure(bg=HIGHLIGHT)
        self.title_lbl.configure(bg=HIGHLIGHT)
        try:
            import winsound
            winsound.MessageBeep(winsound.MB_ICONASTERISK)
        except Exception:
            pass

    def _exit_all(self):
        """右键退出全部：停止守护进程、常驻抓取与浮窗，无需运行命令。"""
        try:
            sys.path.insert(0, str(ROOT / "collector"))
            import watchdog
            watchdog.stop_all()
        except Exception as e:
            print("exit all error:", e, file=sys.stderr)
        self.root.destroy()

    def _menu(self, event):
        m = tk.Menu(self.root, tearoff=0)
        m.add_command(label="显示 / 隐藏", command=self.show if self.hidden else self.hide)
        m.add_command(label="立即置顶", command=self._bring_front)
        m.add_command(label="刷新", command=self._poll)
        m.add_command(label="立即同步群晖", command=self._manual_sync)
        m.add_command(label="手动添加待办", command=self._manual_add)
        m.add_command(label="设置基准日", command=self._set_base_date)
        m.add_separator()
        m.add_command(label="退出全部（含后台）", command=self._exit_all)
        m.tk_popup(event.x_root, event.y_root)

    def _set_base_date(self):
        try:
            import base_date_picker
            chosen = base_date_picker.pick_base_date(force=True, parent=self.root)
            if chosen is not None:
                # 关键：改完基准日后要用新基准日重新读库，否则 self.items 仍是旧列表，看起来像没生效
                self.items = load_state()
                self.signature = self._sig(self.items)
                self.refresh()
                self._poll()
        except Exception as e:
            pc_log.log_error("set_base_date", e)

    def _manual_add(self):
        """手动添加待办：可填完成时间，本地生成 manual: 标记，在线同步群晖，离线暂存补传。"""
        import tkinter.messagebox as msgbox

        win = tk.Toplevel(self.root)
        win.title("手动添加待办")
        win.configure(bg=BG)
        win.resizable(False, False)
        win.attributes("-topmost", True)
        tk.Label(win, text="请输入待办内容", bg=BG, fg=TEXT, font=self.font_small).pack(
            anchor="w", padx=12, pady=(12, 4))
        entry = tk.Entry(win, bg=CARD, fg=TEXT, insertbackground=TEXT, relief="flat", width=42)
        entry.pack(padx=12, pady=(0, 8), ipady=6)
        tk.Label(win, text="完成时间（可选，点选）", bg=BG, fg=MUTED, font=self.font_small).pack(
            anchor="w", padx=12, pady=(0, 4))
        due = DueTimeSelector(win)
        due.pack(anchor="w", padx=12, pady=(0, 10))
        entry.focus_set()

        def submit(event=None):
            text = entry.get().strip()
            if not text:
                return
            due_time = due.get()
            win.destroy()

            def work():
                sys.path.insert(0, str(ROOT))
                import manual_todo
                try:
                    _, msg, _ = manual_todo.add_todo(text, due_time=due_time)
                except Exception as e:
                    msg = "手动添加失败：%s" % e
                self.root.after(0, lambda: (msgbox.showinfo("手动添加待办", msg), self._poll()))

            threading.Thread(target=work, daemon=True).start()

        tk.Button(win, text="添加", command=submit, bg=ACCENT, fg="#FFFFFF",
                  relief="flat", width=10).pack(side="right", padx=12, pady=(0, 12))
        tk.Button(win, text="取消", command=win.destroy, bg=CARD, fg=TEXT,
                  relief="flat", width=10).pack(side="right", padx=6, pady=(0, 12))
        entry.bind("<Return>", submit)

    def _manual_sync(self):
        """手动同步：立即执行一轮电脑端采集与在线/离线同步。"""
        if self._sync_busy:
            return
        self._sync_busy = True
        # 同步按钮保持隐藏，不显示「…」

        def work():
            err = ""
            try:
                sys.path.insert(0, str(ROOT))
                import client as pc_client
                pc_client.run_cycle()
            except Exception as e:
                err = str(e)[:120]
            self.root.after(0, lambda: self._sync_done(err))

        threading.Thread(target=work, daemon=True).start()

    def _sync_done(self, err: str):
        self._sync_busy = False
        if err:
            import tkinter.messagebox as msgbox
            self.sync_btn.configure(text="-", fg=MUTED)
            msgbox.showerror("手动同步失败", err)
            return
        self.sync_btn.configure(text="✓", fg=HIGHLIGHT)
        try:
            incoming = load_state()
            sig = self._sig(incoming)
            if sig != self.signature:
                prev_pending = {x["id"] for x in self.items if not x["done"]}
                self.items = merge_items(self.items, incoming)
                new_ids = {x["id"] for x in self.items if not x["done"]} - prev_pending
                self.signature = self._sig(self.items)
                self.refresh()
                if new_ids:
                    self._trigger_new_alert(len(new_ids), self._current_seq())
        except Exception as e:
            print("sync refresh error:", e, file=sys.stderr)
        # 对号提示 2 秒后恢复「-」（与原同步按钮的恢复节奏一致）
        self.root.after(2000, lambda: self.sync_btn.configure(text="-", fg=MUTED))

    def _persist_async(self):
        """后台写盘并更新签名，点击后立即返回，避免勾选时整表读写卡顿。"""
        snapshot = [dict(x) for x in self.items]
        self.signature = self._sig(snapshot)
        with self._write_lock:
            self._write_pending += 1

        def work():
            try:
                with self._write_lock:
                    merged_map = {x["id"]: x for x in load_raw_items()}
                    for item in snapshot:
                        merged_map[item["id"]] = item
                    save_items(list(merged_map.values()))
            except Exception as e:
                pc_log.log_error("ui_persist", e)
            finally:
                with self._write_lock:
                    self._write_pending = max(0, self._write_pending - 1)

        threading.Thread(target=work, daemon=True).start()

    def _update_tab_labels(self) -> tuple[list, list, list]:
        pending, done, deleted = todo_state.split_items(self.items)
        texts = (f"待办 ({len(pending)})", f"已完成 ({len(done)})", f"已删除 ({len(deleted)})")
        states = []
        for i, lbl in enumerate(self.tab_labels):
            state = (texts[i], "#243044" if i == self.todo_tab else HEADER,
                     ACCENT if i == self.todo_tab else MUTED)
            states.append(state)
            if self._tab_state[i:i + 1] != [state]:
                lbl.configure(text=state[0], bg=state[1], fg=state[2])
        self._tab_state = states
        base_date = app_config.get_base_date()
        # 基准日单独显示在右侧可点击的 date_btn，标题里不再重复，避免顶栏被挤窄裁字
        title = f"工作待办 · {len(pending)} 项"
        if self.title_lbl.cget("text") != title:
            self.title_lbl.configure(text=title)
        date_text = (base_date[5:].replace("-", "/") + "起") if base_date else "全部"
        if hasattr(self, "date_btn") and self.date_btn.cget("text") != date_text:
            self.date_btn.configure(text=date_text)
        return pending, done, deleted

    def _sync_scroll(self):
        """同步当前页高度与滚动区域；只调整尺寸，不重排其它控件。"""
        try:
            page = self.pages[self.todo_tab]
            self.body.configure(height=max(1, page.winfo_reqheight()))
            self.canvas.configure(scrollregion=self.canvas.bbox("all"))
        except tk.TclError:
            pass

    def _remove_row(self, item_id):
        """只销毁被操作的那一行，其它行与其它页保持不动。"""
        cur = self.todo_tab
        row = self.row_maps[cur].pop(item_id, None)
        self.row_map = self.row_maps[cur]
        if row is not None:
            try:
                row.destroy()
            except tk.TclError:
                pass
        for i, it in enumerate(self.page_items[cur]):
            if it["id"] == item_id:
                self.page_items[cur].pop(i)
                self.page_loaded[cur] = max(0, self.page_loaded[cur] - 1)
                break
        # 从预加载队列剔除已删除项，避免稍后又冒出来
        self._preload_tasks = [(i, it) for i, it in self._preload_tasks
                               if not (i == cur and it["id"] == item_id)]
        # 其它页的分组归属已变化，延迟到切换过去时再重绘
        for i in range(3):
            if i != cur:
                self.page_dirty[i] = True
        self._update_tab_labels()
        self._sync_scroll()

    def _switch_tab(self, idx: int):
        self.todo_tab = idx
        self.row_map = self.row_maps[idx]
        self._update_tab_labels()
        self._show_page(idx)

    def _show_page(self, idx: int):
        """只在目标页首次进入或数据变化时重建该页，其余页仅层级抬升，无擦除闪烁。"""
        if self.page_dirty[idx]:
            groups = todo_state.split_items(self.items)
            self._render_page(idx, (groups[0], groups[1], groups[2])[idx])
            self.page_dirty[idx] = False
        # 切换页面不阻塞等待；把目标页未完成的预加载任务提到队首，由空闲帧继续补齐
        if self._preload_tasks:
            self._preload_tasks.sort(key=lambda t: 0 if t[0] == idx else 1)
            self._schedule_preload()
        try:
            self.canvas.yview_moveto(0)
        except tk.TclError:
            pass
        # 先在旧页可见时让目标页完成测量与离屏绘制，再抬升层级，避免先白后画
        try:
            self.root.update_idletasks()
        except tk.TclError:
            pass
        self.pages[idx].tkraise()
        self._sync_scroll()

    def _push_update(self, mark: str, fields: dict, state_changed_at: float = 0.0):
        """把编辑/删除/恢复立即同步到群晖；离线时留下抑制标记待补传。"""
        if not mark:
            return
        def work():
            try:
                sys.path.insert(0, str(ROOT))
                import client as pc_client
                pc_client.record_todo_update(mark, fields, state_changed_at=state_changed_at)
            except Exception as e:
                pc_log.log_error("ui_todo_update", e)
        threading.Thread(target=work, daemon=True).start()

    def _toggle(self, item_id):
        done_val = None
        done_mark = item_id
        state_changed_at = 0.0
        for item in self.items:
            if item["id"] == item_id:
                item["done"] = not item["done"]
                state_changed_at = todo_state.bump_state_changed_at(item)
                done_val = item["done"]
                done_mark = item.get("mark") or item_id
                break
        self._remove_row(item_id)
        self._persist_async()
        # 勾选状态立即同步群晖；离线则写入待补传队列
        if done_val is not None:
            def work():
                try:
                    import client as pc_client
                    pc_client.record_done_change(done_mark, done_val, state_changed_at=state_changed_at)
                except Exception as e:
                    pc_log.log_error("ui_done_sync", e)
            threading.Thread(target=work, daemon=True).start()

    def _edit_todo(self, item_id):
        """编辑待办内容与完成时间；显示格式为「完成时间 事项」。"""
        import tkinter.messagebox as msgbox
        item = next((x for x in self.items if x["id"] == item_id), None)
        if not item:
            return
        win = tk.Toplevel(self.root)
        win.title("编辑待办")
        win.configure(bg=BG)
        win.resizable(False, False)
        win.attributes("-topmost", True)
        tk.Label(win, text="待办内容", bg=BG, fg=TEXT, font=self.font_small).pack(
            anchor="w", padx=12, pady=(12, 4))
        entry = tk.Entry(win, bg=CARD, fg=TEXT, insertbackground=TEXT, relief="flat", width=42)
        entry.insert(0, item.get("text", ""))
        entry.pack(padx=12, pady=(0, 8), ipady=6)
        tk.Label(win, text="完成时间（可选，点选）", bg=BG, fg=MUTED, font=self.font_small).pack(
            anchor="w", padx=12, pady=(0, 4))
        due = DueTimeSelector(win, item.get("due_time", ""))
        due.pack(anchor="w", padx=12, pady=(0, 10))
        entry.focus_set()

        def submit(event=None):
            text = entry.get().strip()[:120]
            if not text:
                msgbox.showwarning("编辑待办", "待办内容不能为空")
                return
            due_time = due.get()
            for row in self.items:
                if row["id"] == item_id:
                    row["text"] = text
                    row["due_time"] = due_time
                    todo_state.bump_state_changed_at(row)
                    break
            win.destroy()
            self._persist_async()
            self.refresh()
            self._push_update(item.get("mark") or item_id, {"text": text, "due_time": due_time},
                              todo_state.epoch_of(row.get("state_changed_at")))

        tk.Button(win, text="保存", command=submit, bg=ACCENT, fg="#FFFFFF",
                  relief="flat", width=10).pack(side="right", padx=12, pady=(0, 12))
        tk.Button(win, text="取消", command=win.destroy, bg=CARD, fg=TEXT,
                  relief="flat", width=10).pack(side="right", padx=6, pady=(0, 12))
        entry.bind("<Return>", submit)

    def _delete_todo(self, item_id):
        """软删除：进入「已删除」页，并记入抑制表，之后再次采集不会重新生成。"""
        now = todo_state.now_str()
        for item in self.items:
            if item["id"] == item_id:
                item["deleted"] = True
                if item.get("pre_delete_done") is None:
                    item["pre_delete_done"] = bool(item.get("done", False))
                item["deleted_at"] = now
                todo_state.bump_state_changed_at(item)
                mark = item.get("mark") or item_id
                self._remove_row(item_id)
                self._persist_async()
                self._push_update(mark, {"deleted": True}, todo_state.epoch_of(item.get("state_changed_at")))
                return

    def _restore_todo(self, item_id):
        """取消删除：还原删除前的勾选状态并回到原来的排序位置。"""
        now = todo_state.now_str()
        for item in self.items:
            if item["id"] == item_id:
                item["deleted"] = False
                item["deleted_at"] = ""
                if item.get("pre_delete_done") is not None:
                    item["done"] = bool(item["pre_delete_done"])
                todo_state.bump_state_changed_at(item)
                mark = item.get("mark") or item_id
                fields = {"deleted": False, "done": bool(item["done"])}
                self._remove_row(item_id)
                self._persist_async()
                self._push_update(mark, fields, todo_state.epoch_of(item.get("state_changed_at")))
                return

    def _render_page(self, idx: int, items: list):
        """先渲染首屏，其余行排入主线程空闲帧预加载，控件常驻内存。"""
        page = self.pages[idx]
        for w in page.winfo_children():
            w.destroy()
        self.row_maps[idx].clear()
        self.row_map = self.row_maps[idx]
        self.page_items[idx] = list(items)
        self.page_loaded[idx] = 0
        # 清理旧的该页预加载任务
        self._preload_tasks = [(i, it) for i, it in self._preload_tasks if i != idx]
        if not items:
            tk.Label(
                page, text="（空）", bg=BG, fg=DONE_TEXT,
                font=self.font_small, anchor="w", padx=6
            ).pack(fill="x", pady=2)
            return
        first = min(PAGE_BATCH, len(items))
        self._render_rows(page, items[:first], done=(idx == 1), deleted=(idx == 2))
        self.page_loaded[idx] = first
        for it in items[first:]:
            self._preload_tasks.append((idx, it))
        self._schedule_preload()

    def _schedule_preload(self):
        """利用 root.after 在主线程空闲帧分批创建控件（Tk 不允许跨线程建控件）。"""
        if self._preload_job is None and self._preload_tasks:
            self._preload_job = self.root.after(PRELOAD_DELAY_MS, self._preload_step)

    def _preload_step(self):
        self._preload_job = None
        batch, self._preload_tasks = self._preload_tasks[:PRELOAD_CHUNK], self._preload_tasks[PRELOAD_CHUNK:]
        for idx, it in batch:
            if idx < len(self.row_maps) and it["id"] not in self.row_maps[idx]:
                self.row_maps[idx][it["id"]] = self._create_row(
                    self.pages[idx], it, done=(idx == 1), deleted=(idx == 2))
                self.page_loaded[idx] += 1
        self._sync_scroll()
        self._schedule_preload()

    def _flush_preload_for(self, idx: int):
        """立即补齐某页剩余控件（切页/滚到底部时兜底）。"""
        remain = [(i, it) for i, it in self._preload_tasks if i == idx]
        if not remain:
            return
        self._preload_tasks = [(i, it) for i, it in self._preload_tasks if i != idx]
        for _, it in remain:
            if it["id"] not in self.row_maps[idx]:
                self.row_maps[idx][it["id"]] = self._create_row(
                    self.pages[idx], it, done=(idx == 1), deleted=(idx == 2))
                self.page_loaded[idx] += 1

    def _render_rows(self, parent, items: list, done=False, deleted=False):
        for item in items:
            self.row_map[item["id"]] = self._create_row(parent, item, done=done, deleted=deleted)

    def _create_row(self, parent, item: dict, done=False, deleted=False):
        """创建单行控件；由调用方登记到 row_map。"""
        row_bg = DONE_BG if (done or deleted) else CARD
        row = tk.Frame(parent, bg=row_bg, padx=6, pady=5)
        row.pack(fill="x", pady=2)
        if not deleted:
            var = tk.BooleanVar(value=item["done"])
            cb = tk.Checkbutton(
                row, variable=var, command=lambda i=item["id"]: self._toggle(i),
                bg=row_bg, activebackground=row_bg,
                selectcolor=row_bg, highlightthickness=0, bd=0,
                cursor="hand2"
            )
            cb.pack(side="left", anchor="n")

        actions = tk.Frame(row, bg=row_bg)
        actions.pack(side="right", anchor="n")
        if deleted:
            btn = tk.Label(actions, text="↩", bg=row_bg, fg=ACCENT,
                           font=self.font_main, width=2, cursor="hand2")
            btn.pack(side="right")
            btn.bind("<Button-1>", lambda e, i=item["id"]: self._restore_todo(i))
        else:
            btn_del = tk.Label(actions, text="✕", bg=row_bg, fg=MUTED,
                               font=self.font_small, width=2, cursor="hand2")
            btn_del.pack(side="right")
            btn_del.bind("<Button-1>", lambda e, i=item["id"]: self._delete_todo(i))
            btn_edit = tk.Label(actions, text="✎", bg=row_bg, fg=ACCENT,
                                font=self.font_small, width=2, cursor="hand2")
            btn_edit.pack(side="right")
            btn_edit.bind("<Button-1>", lambda e, i=item["id"]: self._edit_todo(i))

        meta = " · ".join(x for x in (item["time"], item["source"]) if x)
        text_frame = tk.Frame(row, bg=row_bg)
        text_frame.pack(side="left", fill="x", expand=True, padx=4)
        main = tk.Label(
            text_frame, text=todo_state.display_text(item),
            bg=row_bg, fg=DONE_TEXT if (done or deleted) else TEXT,
            font=self.font_done if (done or deleted) else self.font_main,
            anchor="w", justify="left", wraplength=WIN_W - 100
        )
        main.pack(fill="x")
        if meta:
            tk.Label(
                text_frame, text=meta, bg=row_bg,
                fg=DONE_TEXT, font=self.font_small, anchor="w"
            ).pack(fill="x")
        return row

    def refresh(self):
        self._update_tab_labels()
        # 数据变化时仅把三页标记为待重绘，实际只重建当前页，其余页切过去时再重建
        self.page_dirty = [True, True, True]
        self._show_page(self.todo_tab)

    def _refresh_server_status(self):
        """从 state/mode.json 读取群晖连接状态，显示在浮窗顶栏。"""
        try:
            mode = pc_db.read_json(STATE_DIR / "mode.json", {})
            online = str(mode.get("mode") or "") == "online"
            text = "● 群晖在线" if online else "○ 群晖离线"
            fg = "#7AD9A5" if online else MUTED
        except (OSError, ValueError):
            text, fg = "○ 未检测", MUTED
        if self.status_lbl.cget("text") != text:
            self.status_lbl.configure(text=text, fg=fg)

    def _current_seq(self) -> int:
        try:
            return int(pc_db.read_json(STATE_DIR / ".sync_cursor.json", {}).get("since_seq", 0))
        except (ValueError, TypeError, OSError):
            return 0

    def _trigger_new_alert(self, count: int, seq: int = 0):
        """检测到新待办：顶栏闪 3 下并显示「+N 条新待办」；鼠标在浮窗内或隐藏时不提示。"""
        if count <= 0 or self.hidden or self._pointer_inside:
            return
        self._new_alert_count += count
        self._alert_seq = max(self._alert_seq, int(seq or 0))
        self._flash_step = 0
        self._flash_toggle()
        # 提示音（需在 config.json collect.alert_sound 开启，默认开；2 秒内不重复播）
        if time.time() - self._last_sound_at >= 2.0:
            self._last_sound_at = time.time()
            try:
                if bool(app_config.get_collect().get("alert_sound", True)):
                    threading.Thread(target=self._play_alert_sound, daemon=True).start()
            except Exception:
                pass

    @staticmethod
    def _play_alert_sound():
        try:
            import winsound
            winsound.MessageBeep(winsound.MB_ICONEXCLAMATION)
        except Exception:
            pass

    def _flash_toggle(self):
        if self._new_alert_count <= 0 or self.hidden or self._pointer_inside:
            self._clear_new_alert(post=False)
            return
        if self._flash_step >= 6:  # 亮/暗各一次 = 3 下
            self.header.configure(bg=HEADER)
            self.title_lbl.configure(bg=HEADER)
            self._flash_job = None
            return
        color = HIGHLIGHT if self._flash_step % 2 == 0 else HEADER
        self.header.configure(bg=color)
        self.title_lbl.configure(bg=color)
        self.title_lbl.configure(text="工作待办  +%d 条新待办" % self._new_alert_count)
        self._flash_step += 1
        self._flash_job = self.root.after(220, self._flash_toggle)

    def _clear_new_alert(self, post: bool = True):
        """清除提示并（可选）上报已查看进度，让另一端也不再提示。"""
        if self._flash_job is not None:
            try:
                self.root.after_cancel(self._flash_job)
            except tk.TclError:
                pass
            self._flash_job = None
        had = self._new_alert_count > 0
        self._new_alert_count = 0
        self._flash_step = 0
        self._alert_seq = 0
        self.header.configure(bg=HEADER)
        self.title_lbl.configure(bg=HEADER, text="工作待办")
        if had and post:
            seq = self._current_seq()
            threading.Thread(target=self._post_seen, args=(seq,), daemon=True).start()

    @staticmethod
    def _post_seen(seq: int):
        try:
            import sync_client
            sync_client.post_seen(seq)
        except Exception:
            pass

    def _on_pointer_enter(self, event=None):
        self._pointer_inside = True
        if self._new_alert_count > 0:
            self._clear_new_alert()

    def _on_pointer_leave(self, event=None):
        if self._leave_job is not None:
            try:
                self.root.after_cancel(self._leave_job)
            except tk.TclError:
                pass
        self._leave_job = self.root.after(150, self._confirm_leave)

    def _confirm_leave(self):
        self._leave_job = None
        try:
            x, y = self.root.winfo_pointerxy()
            for w in (self.root, self.tab):
                if not w.winfo_ismapped():
                    continue
                if (w.winfo_rootx() <= x <= w.winfo_rootx() + w.winfo_width()
                        and w.winfo_rooty() <= y <= w.winfo_rooty() + w.winfo_height()):
                    return
        except tk.TclError:
            pass
        self._pointer_inside = False

    def _poll(self):
        if self._balance_result is not None:
            ok, msg, silent, low = self._balance_result
            self._balance_result = None
            self._balance_done(ok, msg, silent, low)
        try:
            if self._write_pending == 0:
                incoming = load_state()
                sig = self._sig(incoming)
                if sig != self.signature:
                    prev_pending = {x["id"] for x in self.items if not x["done"]}
                    merged = merge_items(self.items, incoming)
                    new_ids = {x["id"] for x in merged if not x["done"]} - prev_pending
                    self.items = merged
                    self.signature = self._sig(merged)
                    self.refresh()
                    if new_ids:
                        self._trigger_new_alert(len(new_ids), self._current_seq())
                        self._bring_front()
        except Exception as e:
            pc_log.log_error("ui_poll", e)
        self._refresh_cache_stats()
        self._refresh_today_cost()
        self._refresh_server_status()
        # 手机端或电脑端查看后，服务端 seen_seq 推进，本端同步清除提示
        try:
            import sync_client
            seen_seq = sync_client.load_seen_seq()
            if seen_seq > 0 and self._new_alert_count > 0 and seen_seq >= self._alert_seq:
                self._clear_new_alert(post=False)
        except Exception:
            pass
        if time.time() - self._last_balance_at >= BALANCE_AUTO_INTERVAL:
            self._query_balance(silent=True)
        if self._flash_job is None and time.time() > self._highlight_until:
            self.header.configure(bg=HEADER)
            self.title_lbl.configure(bg=HEADER)
        self._enforce_window_pos()
        self.root.after(POLL_MS, self._poll)

    def run(self):
        self.root.mainloop()


if __name__ == "__main__":
    import process_lock
    pc_log.install_excepthook()
    if process_lock.acquire("WeComTodoDesktopWindow"):
        TodoWindow().run()
