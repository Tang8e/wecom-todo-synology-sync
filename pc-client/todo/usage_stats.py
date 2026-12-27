# -*- coding: utf-8 -*-
"""累计记录大模型 API 的缓存命中/未命中输入 token，并按 DeepSeek 官方价估算今日消费。

DeepSeek 返回 usage 中包含：
  prompt_cache_hit_tokens  —— 缓存命中的输入 tokens（低价）
  prompt_cache_miss_tokens —— 缓存未命中的输入 tokens（原价）
  completion_tokens        —— 输出 tokens（含 reasoning_content 思维链，按输出价计费）
缓存以 64 tokens 为单位、按前缀从第一个 token 开始匹配，自动生效，无需改请求。

官方 API 只提供 /user/balance 查余额，未开放「今日消费」接口；本模块按每次调用
真实返回的 token 与官方单价（空闲/高峰时段）本机估算，不额外联网、不上传数据。

每次 chat_completion 调用后由 ai_triage_api.py 调用 record_usage() 落盘；
浮窗 desktop_todo.py 读取本文件自动刷新显示。仅使用 Python 标准库。
用法：
    py -3 todo/usage_stats.py            # 查看累计统计与今日消费
    py -3 todo/usage_stats.py --reset    # 清空统计
"""
import argparse
import datetime as dt
import json
import os
import sys
import tempfile
from pathlib import Path

BASE = Path(__file__).resolve().parent.parent
DEFAULT_STATS_FILE = BASE / "state" / "usage_stats.json"
STATS_FILE = DEFAULT_STATS_FILE


def _pc_db():
    if str(BASE) not in sys.path:
        sys.path.insert(0, str(BASE))
    import pc_db
    return pc_db

# DeepSeek deepseek-flash 官方单价（元 / 百万 tokens），2026-12 查证：
# 空闲时段 = 高峰时段一半；高峰为北京时间工作日 9:00-12:00、14:00-18:00
PRICE_IDLE = {"hit": 0.02, "miss": 1.0, "output": 4.0}
PRICE_PEAK = {"hit": 0.04, "miss": 2.0, "output": 8.0}


def _num(val) -> int:
    try:
        return max(0, int(val or 0))
    except (TypeError, ValueError):
        return 0


def is_peak(when: dt.datetime = None) -> bool:
    """北京时间工作日 9:00-12:00、14:00-18:00 为高峰时段。"""
    when = when or dt.datetime.now()
    if when.weekday() >= 5:
        return False
    h, m = when.hour, when.minute
    return (9, 0) <= (h, m) < (12, 0) or (14, 0) <= (h, m) < (18, 0)


def estimate_cost(hit: int, miss: int, output: int, when: dt.datetime = None) -> float:
    p = PRICE_PEAK if is_peak(when) else PRICE_IDLE
    return (hit * p["hit"] + miss * p["miss"] + output * p["output"]) / 1_000_000.0


def format_cost(cost: float) -> str:
    if cost <= 0:
        return "¥0"
    if cost < 0.01:
        return "¥%.4f" % cost
    return "¥%.3f" % cost


def default_stats() -> dict:
    return {
        "calls": 0,
        "cache_hit_tokens": 0,
        "cache_miss_tokens": 0,
        "prompt_tokens": 0,
        "completion_tokens": 0,
        "total_tokens": 0,
        "cost_cny": 0.0,
        "daily": {},
        "last": None,
        "updated_at": "",
    }


def load_stats() -> dict:
    try:
        data = (_pc_db().read_json(STATS_FILE, None) if STATS_FILE == DEFAULT_STATS_FILE
                else json.loads(STATS_FILE.read_text(encoding="utf-8")))
        if not isinstance(data, dict):
            return default_stats()
    except (OSError, ValueError):
        return default_stats()
    out = default_stats()
    for k in out:
        if k in data:
            out[k] = data[k]
    if not isinstance(out["daily"], dict):
        out["daily"] = {}
    return out


def save_stats(stats: dict) -> None:
    if STATS_FILE == DEFAULT_STATS_FILE:
        _pc_db().write_json(STATS_FILE, stats)
        return
    STATS_FILE.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(prefix=".usage_", suffix=".json", dir=str(STATS_FILE.parent))
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(stats, f, ensure_ascii=False, indent=2)
        os.replace(tmp, STATS_FILE)
    finally:
        if os.path.exists(tmp):
            try:
                os.remove(tmp)
            except OSError:
                pass


def _add_day(stats: dict, day: str, hit: int, miss: int, output: int, cost: float, calls: int = 1) -> None:
    daily = stats.setdefault("daily", {})
    row = daily.get(day)
    if not isinstance(row, dict):
        row = {"calls": 0, "cache_hit_tokens": 0, "cache_miss_tokens": 0,
               "completion_tokens": 0, "cost_cny": 0.0}
    row["calls"] = int(row.get("calls") or 0) + calls
    row["cache_hit_tokens"] = int(row.get("cache_hit_tokens") or 0) + hit
    row["cache_miss_tokens"] = int(row.get("cache_miss_tokens") or 0) + miss
    row["completion_tokens"] = int(row.get("completion_tokens") or 0) + output
    row["cost_cny"] = round(float(row.get("cost_cny") or 0) + cost, 8)
    daily[day] = row
    # 只保留最近 90 天，避免文件无限增长
    if len(daily) > 90:
        for old in sorted(daily)[:-90]:
            daily.pop(old, None)


def record_usage(usage: dict, tag: str = "", stats_path: Path = None) -> dict:
    """把一次 /chat/completions 的 usage 累加进 state/usage_stats.json。"""
    global STATS_FILE
    usage = usage if isinstance(usage, dict) else {}
    old_path = STATS_FILE
    if stats_path is not None:
        STATS_FILE = stats_path
    try:
        stats = load_stats()
        now = dt.datetime.now()
        day = now.strftime("%Y-%m-%d")
        hit = _num(usage.get("prompt_cache_hit_tokens"))
        miss = _num(usage.get("prompt_cache_miss_tokens"))
        prompt = _num(usage.get("prompt_tokens"))
        completion = _num(usage.get("completion_tokens"))
        total = _num(usage.get("total_tokens"))
        if not prompt and (hit or miss):
            prompt = hit + miss
        if not total and (prompt or completion):
            total = prompt + completion

        # 老统计文件没有 daily 明细：把已有的当日累计作为一条初始记录迁移过来
        if not stats["daily"] and stats.get("updated_at", "").startswith(day) and (
            stats.get("cache_hit_tokens") or stats.get("cache_miss_tokens")
        ):
            migrated = estimate_cost(
                int(stats.get("cache_hit_tokens") or 0),
                int(stats.get("cache_miss_tokens") or 0),
                int(stats["completion_tokens"] or 0),
            )
            _add_day(stats, day, int(stats.get("cache_hit_tokens") or 0),
                     int(stats.get("cache_miss_tokens") or 0),
                     int(stats["completion_tokens"] or 0), migrated,
                     calls=int(stats.get("calls") or 0))
            stats["cost_cny"] = round(float(stats.get("cost_cny") or 0) + migrated, 8)

        cost = estimate_cost(hit, miss, completion, now)
        stats["calls"] = int(stats.get("calls") or 0) + 1
        stats["cache_hit_tokens"] = int(stats.get("cache_hit_tokens") or 0) + hit
        stats["cache_miss_tokens"] = int(stats.get("cache_miss_tokens") or 0) + miss
        stats["prompt_tokens"] = int(stats.get("prompt_tokens") or 0) + prompt
        stats["completion_tokens"] = int(stats.get("completion_tokens") or 0) + completion
        stats["total_tokens"] = int(stats.get("total_tokens") or 0) + total
        stats["cost_cny"] = round(float(stats.get("cost_cny") or 0) + cost, 8)
        stats["updated_at"] = now.strftime("%Y-%m-%d %H:%M:%S")
        _add_day(stats, day, hit, miss, completion, cost)
        stats["last"] = {
            "time": stats["updated_at"],
            "tag": tag,
            "cache_hit_tokens": hit,
            "cache_miss_tokens": miss,
            "prompt_tokens": prompt,
            "completion_tokens": completion,
            "total_tokens": total,
            "cost_cny": round(cost, 8),
            "peak": is_peak(now),
        }
        save_stats(stats)
        return stats
    finally:
        STATS_FILE = old_path


def today_row(stats: dict = None) -> dict:
    stats = stats if stats is not None else load_stats()
    row = (stats.get("daily") or {}).get(dt.datetime.now().strftime("%Y-%m-%d"))
    return row if isinstance(row, dict) else {}


def format_today(stats: dict = None) -> str:
    return "今日消费 ≈%s" % format_cost(float(today_row(stats).get("cost_cny") or 0))


def hit_rate(stats: dict) -> str:
    hit = int(stats.get("cache_hit_tokens") or 0)
    miss = int(stats.get("cache_miss_tokens") or 0)
    if hit + miss <= 0:
        return "—"
    return "%.0f%%" % (100.0 * hit / (hit + miss))


def format_summary(stats: dict = None) -> str:
    stats = stats if stats is not None else load_stats()
    return "缓存命中输入 %s · 缓存未命中输入 %s (命中率 %s)" % (
        stats.get("cache_hit_tokens", 0),
        stats.get("cache_miss_tokens", 0),
        hit_rate(stats),
    )


def main():
    try:
        sys.stdout.reconfigure(encoding="utf-8")
    except (AttributeError, OSError):
        pass
    ap = argparse.ArgumentParser(description="查看/重置 API 缓存命中统计与今日消费")
    ap.add_argument("--reset", action="store_true", help="清空统计文件")
    args = ap.parse_args()
    if args.reset:
        save_stats(default_stats())
        print("已清空缓存统计")
        return
    stats = load_stats()
    today = today_row(stats)
    print("调用次数   :", stats["calls"])
    print("缓存命中输入:", stats["cache_hit_tokens"])
    print("缓存未命中输入:", stats["cache_miss_tokens"])
    print("命中率     :", hit_rate(stats))
    print("输入/输出/总 tokens: %s / %s / %s" % (
        stats["prompt_tokens"], stats["completion_tokens"], stats["total_tokens"]))
    print("累计估算消费:", format_cost(float(stats.get("cost_cny") or 0)))
    print("今日消费   :", format_cost(float(today.get("cost_cny") or 0)),
          "(调用 %s 次，命中 %s / 未命中 %s / 输出 %s tokens)" % (
              today.get("calls", 0), today.get("cache_hit_tokens", 0),
              today.get("cache_miss_tokens", 0), today.get("completion_tokens", 0)))
    print("最近一次   :", json.dumps(stats["last"], ensure_ascii=False) if stats["last"] else "(无)")
    print("更新时间   :", stats["updated_at"] or "(无)")
    print("统计文件   :", STATS_FILE)


if __name__ == "__main__":
    main()
