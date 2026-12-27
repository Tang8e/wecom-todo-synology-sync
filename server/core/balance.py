# -*- coding: utf-8 -*-
"""查询 DeepSeek 账户余额（GET /user/balance，只读查询，不计费、不发聊天记录）。

供服务端 /api/balance 使用，避免在手机 APK 内放置明文 API Key。
"""
import json
import urllib.error
import urllib.request

from . import config as cfg

DEFAULT_LOW_THRESHOLD = 0.1


def query_balance(api: dict = None, timeout: int = 12) -> dict:
    """返回 {"ok": bool, "text": str, "low": bool}。"""
    api = api if api is not None else cfg.get_deepseek_config()
    key = str(api.get("api_key") or "").strip()
    base = str(api.get("base_url") or "").strip().rstrip("/")
    if not key or not base:
        return {"ok": False, "text": "未配置 DeepSeek 密钥", "low": False}
    try:
        threshold = float(api.get("low_balance_threshold", DEFAULT_LOW_THRESHOLD))
    except (TypeError, ValueError):
        threshold = DEFAULT_LOW_THRESHOLD

    req = urllib.request.Request(
        base + "/user/balance",
        headers={"Authorization": "Bearer " + key, "Accept": "application/json"},
    )
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            data = json.loads(resp.read().decode("utf-8", "replace"))
    except urllib.error.HTTPError as e:
        if e.code == 402:
            return {"ok": False, "text": "余额不足（HTTP 402）", "low": True}
        return {"ok": False, "text": "HTTP %d" % e.code, "low": False}
    except Exception as e:
        return {"ok": False, "text": "查询失败：%s" % str(e)[:60], "low": False}

    infos = data.get("balance_infos") if isinstance(data, dict) else None
    if not infos:
        return {"ok": False, "text": "未返回余额信息", "low": False}
    parts = []
    total = None
    banned = False
    for info in infos:
        if not isinstance(info, dict):
            continue
        cur = str(info.get("currency") or "")
        val = str(info.get("total_balance") or "?")
        symbol = "¥" if cur.upper() == "CNY" else (cur + " ")
        parts.append("%s%s" % (symbol, val))
        if cur.upper() == "CNY" or total is None:
            try:
                total = float(val)
            except (TypeError, ValueError):
                pass
        if info.get("is_banned"):
            banned = True
    text = "余额 " + " / ".join(parts) if parts else "未返回余额信息"
    low = banned or (total is not None and total <= threshold)
    if low and text.startswith("余额 "):
        text = "余额不足 " + text[len("余额 "):]
    return {"ok": bool(parts), "text": text, "low": low}
