# -*- coding: utf-8 -*-
"""查询 API 账户余额（OpenAI 兼容服务商的 /user/balance，DeepSeek 已实测支持）。

只读查询，不发送聊天记录；密钥从根目录 config.json 的 api.api_key 读取。
用法：
    py -3 todo/balance.py
"""
import json
import os
import sys
import urllib.error
import urllib.request
from pathlib import Path

BASE = Path(__file__).resolve().parent.parent
if str(BASE) not in sys.path:
    sys.path.insert(0, str(BASE))
import config as app_config


def resolve_key(api: dict) -> str:
    key = str(api.get("api_key") or "").strip()
    if key.startswith("${") and key.endswith("}"):
        key = os.environ.get(key[2:-1], "")
    return key.strip()


DEFAULT_LOW_THRESHOLD = 0.1  # 低于等于该金额（元）时提示余额不足，可在 config.json 的 api.low_balance_threshold 调整


def _threshold(api: dict) -> float:
    try:
        return max(0.0, float(api.get("low_balance_threshold", DEFAULT_LOW_THRESHOLD)))
    except (TypeError, ValueError):
        return DEFAULT_LOW_THRESHOLD


def format_low(text: str) -> str:
    """把正常余额文案改成余额不足提示文案。"""
    if text.startswith("余额 "):
        return "余额不足 " + text[len("余额 "):]
    return "余额不足 · " + text


def query_balance_detail(api: dict = None, timeout: int = 12):
    """返回 (ok: bool, text: str, low: bool)。

    low=True 表示余额低于阈值或账户被禁用（is_banned）；只查余额，不消耗 token。
    """
    api = api if api is not None else app_config.get_api()
    key = resolve_key(api)
    if not key:
        return False, "未配置 api_key", False
    base = str(api.get("base_url") or "").strip().rstrip("/")
    if not base:
        return False, "未配置 base_url", False
    req = urllib.request.Request(
        base + "/user/balance",
        headers={"Authorization": "Bearer " + key, "Accept": "application/json"},
    )
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            data = json.loads(resp.read().decode("utf-8", "replace"))
    except urllib.error.HTTPError as e:
        detail = e.read().decode("utf-8", "replace").strip()[:100]
        if e.code == 402:
            return False, "余额不足（HTTP 402）", True
        return False, "HTTP %d %s" % (e.code, detail), False
    except Exception as e:
        return False, "连接失败：%s" % str(e)[:80], False

    infos = data.get("balance_infos") if isinstance(data, dict) else None
    if not infos:
        return False, "该服务商未返回余额信息", False
    parts = []
    total_amount = None
    for info in infos:
        if not isinstance(info, dict):
            continue
        cur = str(info.get("currency") or "")
        total = str(info.get("total_balance") or "?")
        granted = str(info.get("granted_balance") or "0")
        topped = str(info.get("topped_up_balance") or "0")
        symbol = "¥" if cur.upper() == "CNY" else (cur + " ")
        text = "%s%s" % (symbol, total)
        try:
            val = float(total)
            if cur.upper() == "CNY" or total_amount is None:
                total_amount = val
            extras = []
            if float(topped) > 0:
                extras.append("充值 %s" % topped)
            if float(granted) > 0:
                extras.append("赠送 %s" % granted)
            if extras:
                text += "（%s）" % " / ".join(extras)
        except (TypeError, ValueError):
            pass
        parts.append(text)
    if not parts:
        return False, "余额信息格式无法识别", False

    low = bool(data.get("is_banned")) if isinstance(data, dict) else False
    if total_amount is not None and total_amount <= _threshold(api):
        low = True
    return True, "余额 " + "；".join(parts), low


def query_balance(api: dict = None, timeout: int = 12):
    """兼容旧调用：返回 (ok: bool, text: str)。"""
    ok, msg, _low = query_balance_detail(api, timeout)
    return ok, msg


if __name__ == "__main__":
    ok, msg, low = query_balance_detail()
    if ok and low:
        msg = format_low(msg)
    print(msg)
    sys.exit(0 if ok else 1)
