# -*- coding: utf-8 -*-
"""原始聊天记录标记（mark）算法：mk1。

【重要约定】
标记由「客户端本地」对原始聊天记录计算生成，不依赖服务端、不依赖大模型。
本模块在服务端用于校验客户端上报的标记是否真实由原始记录算出，防止伪造/篡改。
电脑端 pc-client/marker.py 与手机端 MarkUtil.kt 必须使用完全相同的算法。

算法：
    seed = "mk1" + "\x1f" + "wecom" + "\x1f" + norm(session) + "\x1f" + norm(sender)
           + "\x1f" + norm(content) + "\x1f" + norm(time)[:16]
    mark = "mk1:" + sha256(seed.encode("utf-8")).hexdigest()[:24]

说明：
- norm = 连续空白折叠为单个空格 + 两端去空格；
- 时间取到分钟（YYYY-MM-DD HH:MM），让电脑端数据库导出与手机端通知摘要
  在采到同一条消息时更容易得到相同标记，从而跨端去重、避免重复合并；
- 会话/发送人/正文任一变化都会得到不同标记，因此只要标记相同就代表
  是同一条原始聊天记录，在合并待办时「相同标记就不合并」。
"""
import hashlib

ALGO = "mk1"
SEP = "\x1f"


def norm(value) -> str:
    return " ".join(clean_content(value).split())


def compute_mark(session: str, sender: str, content: str, time_str: str,
                 channel_class: str = "wecom") -> str:
    """按原始聊天记录字段计算本地标记。"""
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
    """按消息正文本地计算特征值（mc1），用于手机与电脑跨端按内容合并。

    seed = "mc1" + "\x1f" + "wecom" + "\x1f" + norm(content)
    """
    seed = SEP.join(("mc1", channel_class or "wecom", norm(content)))
    return "mc1:" + hashlib.sha256(seed.encode("utf-8")).hexdigest()[:24]


def mark_of_record(record: dict) -> str:
    """从标准化采集记录计算标记。"""
    return compute_mark(
        record.get("session", ""),
        record.get("sender", ""),
        record.get("content", ""),
        record.get("time", ""),
        record.get("channel_class", "wecom"),
    )


def content_mark_of_record(record: dict) -> str:
    """从标准化采集记录计算正文特征值。"""
    return compute_content_mark(
        record.get("content", ""),
        record.get("channel_class", "wecom"),
    )


def verify_record(record: dict) -> bool:
    """校验记录携带的 mark 与其原始内容是否匹配。"""
    claimed = str(record.get("mark") or "").strip()
    return bool(claimed) and claimed == mark_of_record(record)


def is_content_mark(mark: str) -> bool:
    return str(mark or "").startswith("mc1:")


def todo_id_of_mark(mark: str) -> str:
    """待办 ID 直接等于标记，保证一条原始记录至多对应一条待办，且天然可核对。"""
    return mark


def make_manual_mark(client_id: str, text: str, time_str: str) -> str:
    """手动添加待办的标记：与原始聊天记录标记 mk1: 分属不同命名空间。

    手动待办没有对应的聊天记录，不能伪造 mk1 标记；使用 manual: 前缀，
    合并时仍按标记去重（相同标记不合并），但允许不出现在原始记录表中。
    """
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
