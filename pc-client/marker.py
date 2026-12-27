# -*- coding: utf-8 -*-
"""本地标记算法 mk1：必须与 server/core/marker.py 和手机端 MarkUtil.kt 完全一致。

标记由客户端本地对原始聊天记录计算生成，不经过网络、不依赖大模型。
"""
import hashlib

ALGO = "mk1"
SEP = "\x1f"


def norm(value) -> str:
    return " ".join(clean_content(value).split())


def compute_mark(session: str, sender: str, content: str, time_str: str,
                 channel_class: str = "wecom") -> str:
    seed = SEP.join((
        ALGO,
        channel_class or "wecom",
        norm(session),
        norm(sender),
        norm(content),
        norm(time_str)[:16],
    ))
    return ALGO + ":" + hashlib.sha256(seed.encode("utf-8")).hexdigest()[:24]


def compute_content_mark(content: str, channel_class: str = "wecom") -> str:
    """按消息正文本地计算特征值（mc1），用于手机与电脑跨端按内容合并。"""
    seed = SEP.join(("mc1", channel_class or "wecom", norm(content)))
    return "mc1:" + hashlib.sha256(seed.encode("utf-8")).hexdigest()[:24]


def mark_of_record(record: dict) -> str:
    return compute_mark(
        record.get("session", ""),
        record.get("sender", ""),
        record.get("content", ""),
        record.get("time", ""),
        record.get("channel_class", "wecom"),
    )


def content_mark_of_record(record: dict) -> str:
    return compute_content_mark(
        record.get("content", ""),
        record.get("channel_class", "wecom"),
    )


def verify_record(record: dict) -> bool:
    claimed = str(record.get("mark") or "").strip()
    return bool(claimed) and claimed == mark_of_record(record)


def make_manual_mark(client_id: str, text: str, time_str: str) -> str:
    """手动添加待办标记（与服务端/手机端算法一致）。"""
    seed = SEP.join(("manual-todo-v1", norm(client_id), norm(text), norm(time_str)[:19]))
    return "manual:" + hashlib.sha256(seed.encode("utf-8")).hexdigest()[:24]


def is_manual_mark(mark: str) -> bool:
    return str(mark or "").startswith("manual:")


def is_chat_mark(mark: str) -> bool:
    return str(mark or "").startswith(ALGO + ":")


# ===== 近似正文去重（同一通知在不同群/不同秒数转发时按一条消息算）=====
# 与手机端 MarkUtil.kt 的 similarContent 算法逐项一致。
import re as _re
from datetime import datetime as _dt

_SIM_PUNCT = _re.compile(r"[\s，。、；：！？,\.\;:!?()（）\[\]【】\"'“”‘’/|·\-_]")
_SIM_CLASS = _re.compile(r"(?:[一二三四五六七八九十\d]年级[一二三四五六七八九十\d]班|1[.．]\d+班)")
SIM_THRESHOLD = 0.88
SIM_TIME_WINDOW_SEC = 600


def norm_text(value) -> str:
    """去空白与标点，用于比较同一通知的正文。"""
    return _SIM_PUNCT.sub("", str(value or "").strip())


def _sim_time(value) -> _dt | None:
    try:
        return _dt.strptime(str(value or "")[:19], "%Y-%m-%d %H:%M:%S")
    except (ValueError, TypeError):
        return None


def similar_content(a: str, b: str, time_a: str = "", time_b: str = "",
                    threshold: float = SIM_THRESHOLD) -> bool:
    """判断两条待办正文是否近似到可视为同一条聊天消息。

    规则（三端一致）：
    1. 去标点/空白后完全相同 → 视为同一条；
    2. 否则要求采集时间相差 <= 10 分钟，且不能指向不同班级；
    3. 编辑距离归一化相似度 >= 0.88 → 视为同一条。
    """
    x, y = norm_text(a), norm_text(b)
    if not x or not y:
        return False
    if x == y:
        return True
    if min(len(x), len(y)) < 8:
        return False
    ta, tb = _sim_time(time_a), _sim_time(time_b)
    if ta and tb and abs((ta - tb).total_seconds()) > SIM_TIME_WINDOW_SEC:
        return False
    ca, cb = set(_SIM_CLASS.findall(x)), set(_SIM_CLASS.findall(y))
    if ca and cb and ca != cb:
        return False
    m, n = len(x), len(y)
    if abs(m - n) > max(4, int(0.25 * max(m, n))):
        return False
    prev = list(range(n + 1))
    for i in range(1, m + 1):
        cur = [i] + [0] * n
        xi = x[i - 1]
        for j in range(1, n + 1):
            cur[j] = min(prev[j] + 1, cur[j - 1] + 1,
                         prev[j - 1] + (0 if xi == y[j - 1] else 1))
        prev = cur
    return 1.0 - prev[n] / max(m, n) >= threshold


# ===== 聊天正文清洗：自动去掉「@所有人」 =====
# 在采集端、服务端与手机端计算 mk1/mc1 前统一清洗，保证三端标记一致；
# 与手机端 MarkUtil.cleanContent 算法一致。
_AT_ALL = _re.compile(r"[＠@]\s*所有人\s*[：:，,、\s]*")
_EMPTY_BRACKETS = _re.compile(r"[【\[（(]\s*[】\]）)]")


def clean_content(value) -> str:
    """去掉正文中的 @所有人，并折叠空白；不改变其它内容。"""
    s = _AT_ALL.sub("", str(value or ""))
    return _EMPTY_BRACKETS.sub("", s).strip(" \t\r\n，,、：:")


def normalize_due_time(value) -> str:
    """把完成时间规范成 YYYY-MM-DD HH:MM；非法或空返回空串（三端一致）。"""
    import datetime as _dt
    s = " ".join(str(value or "").split()).strip()
    if not s:
        return ""
    today = _dt.datetime.now().strftime("%Y-%m-%d")
    for fmt in ("%Y-%m-%d %H:%M:%S", "%Y-%m-%d %H:%M",
                "%Y/%m/%d %H:%M:%S", "%Y/%m/%d %H:%M",
                "%Y-%m-%d", "%Y/%m/%d"):
        try:
            return _dt.datetime.strptime(s, fmt).strftime("%Y-%m-%d %H:%M")
        except ValueError:
            pass
    for fmt in ("%H:%M:%S", "%H:%M"):
        try:
            t = _dt.datetime.strptime(s, fmt)
            return "%s %02d:%02d" % (today, t.hour, t.minute)
        except ValueError:
            pass
    return ""
