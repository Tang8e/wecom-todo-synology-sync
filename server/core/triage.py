# -*- coding: utf-8 -*-
"""群晖服务端统一调用 DeepSeek 整理待办（仅用标准库）。

沿用原电脑端/手机端的身份提示词与「固定前缀 + 当前时间后置」格式，
新增 mark 字段随输入行下发；模型只输出 id + text，mark 由服务端按 id
从原始记录本地绑定，保证「待办与标记匹配」。
"""
import datetime as dt
import json
import re
import time
import urllib.error
import urllib.request

from . import config as cfg
from . import marker, merge, store


def build_system_prompt(identity: dict) -> str:
    who = "、".join(
        str(identity.get(k) or "").strip()
        for k in ("school", "name", "role")
        if str(identity.get(k) or "").strip()
    )
    extra = str(identity.get("extra_rules") or "").strip()
    role_line = ("你服务于：%s。\n" % who) if who else ""
    extra_line = ("\n补充要求：%s\n" % extra) if extra else ""
    return """你是企业微信待办整理器。把输入的新消息语义提炼成简洁待办，禁止原样搬运正文。
%s
背景：消息多来自语音转写、通知摘要或屏幕文字，开头常混入拼音首字母、数字或乱码（如「f b `老师」「r n l今下午」「Z V T3.8孩子」），请忽略这些前缀按正文理解，不要因错字误判；语义完全无法辨认的跳过。%s
规则：
1. 过滤寒暄、确认（收到/好的/谢谢）、表情、纯图片/文件/链接、系统通知、表扬、寻物启事、纯闲聊、界面按钮文字，以及对话已以「好的/谢谢」等确认收尾的已办结事项。
2. 以输入末尾的「当前时间」为基准，过滤截止时间已过的事项，不要把已办完的事留在待办里。
3. 把通知、讨论、提问归纳成明确的动作：保留动作、对象、截止时间、地点、责任人，去掉口语和重复。
4. 每条输入消息对应输出至多一条待办；**不要把不同 id 或不同 mark 的消息合并成一条**，也不要把同一通知在不同群/不同客户端的重复消息合并（系统已按本地标记自动去重）。同一条消息含多个事项时写进同一条 text。每条 text 不超过 60 字，用简洁中文表达；若整批无需要用户处理的事项，输出空数组 []。
5. 每条结果只保留输入消息的原 id 和提炼后的 text；不要编造 id，不要输出 mark、source、time、date、done 字段（由程序按 id 与本地标记绑定回填）。
6. 若消息含明确的完成或截止时间（如「周一上午9点前」「明天放学前」「12月28日前」），以输入末尾的「当前时间」为基准换算成 `YYYY-MM-DD HH:MM`，在对应结果对象里输出 `"due_time": "YYYY-MM-DD HH:MM"`；若消息没有明确完成时间，不要输出 due_time 字段。
7. 只输出 JSON 数组，元素形如 {"id": "...", "text": "..."} 或 {"id": "...", "text": "...", "due_time": "YYYY-MM-DD HH:MM"}，不要任何解释文字或代码块标记。""" % (role_line, extra_line)


def chat_completion(cfg_ds: dict, user_content: str, tag: str = "triage") -> tuple[str, dict]:
    url = cfg_ds["base_url"] + "/chat/completions"
    if not cfg_ds["base_url"] or not cfg_ds["model"]:
        raise ValueError("DeepSeek base_url 或 model 未配置")
    body = {
        "model": cfg_ds["model"],
        "messages": [
            {"role": "system", "content": build_system_prompt(cfg.get_identity())},
            {"role": "user", "content": user_content},
        ],
        "temperature": cfg_ds["temperature"],
        "max_tokens": cfg_ds["max_tokens"],
    }
    if cfg_ds["response_format_json_object"]:
        body["response_format"] = {"type": "json_object"}
    headers = {"Content-Type": "application/json"}
    if cfg_ds["api_key"]:
        headers["Authorization"] = "Bearer " + cfg_ds["api_key"]

    last_err = None
    for attempt in range(cfg_ds["max_retries"] + 1):
        req = urllib.request.Request(
            url, data=json.dumps(body, ensure_ascii=False).encode("utf-8"),
            headers=headers, method="POST",
        )
        try:
            with urllib.request.urlopen(req, timeout=cfg_ds["timeout"]) as resp:
                data = json.loads(resp.read().decode("utf-8", errors="replace"))
            choices = data.get("choices") or []
            if not choices:
                raise ValueError("API 返回无 choices")
            content = (choices[0].get("message") or {}).get("content")
            if isinstance(content, list):
                content = "".join(
                    x.get("text", "") for x in content if isinstance(x, dict) and x.get("type") == "text"
                )
            if not isinstance(content, str) or not content.strip():
                raise ValueError("API 返回内容为空")
            return content.strip(), data.get("usage") or {}
        except urllib.error.HTTPError as e:
            detail = e.read().decode("utf-8", errors="replace")[:200]
            last_err = "HTTP %d: %s" % (e.code, detail)
            if e.code == 400 and body.get("response_format"):
                body.pop("response_format", None)
                continue
            if e.code in (408, 429, 500, 502, 503, 504) and attempt < cfg_ds["max_retries"]:
                time.sleep(2 * (attempt + 1))
                continue
            raise RuntimeError(last_err) from None
        except (urllib.error.URLError, TimeoutError, OSError, ValueError) as e:
            last_err = "%s: %s" % (type(e).__name__, e)
            if attempt < cfg_ds["max_retries"]:
                time.sleep(2 * (attempt + 1))
                continue
            raise RuntimeError(last_err) from None
    raise RuntimeError(last_err or "API 调用失败")


def _bracket_slice(text: str) -> str:
    """截取第一个 [ 到最后一个 ]，容忍模型在 JSON 前后加说明文字。"""
    start, end = text.find("["), text.rfind("]")
    return text[start:end + 1] if start >= 0 and end > start else ""


def _extract_json_objects(text: str) -> list:
    """逐条提取完整的 {...} 对象，容忍前后说明文字与尾部截断（不记正文）。"""
    out, i, n = [], 0, len(text)
    decoder = json.JSONDecoder()
    while i < n:
        if text[i] != "{":
            i += 1
            continue
        try:
            obj, end = decoder.raw_decode(text[i:])
        except ValueError:
            i += 1
            continue
        if isinstance(obj, dict):
            out.append(obj)
        i += max(1, end)
    return out


def parse_rows(content: str, valid_ids: set) -> list:
    text = content.strip()
    text = re.sub(r"^```(?:json)?\s*", "", text)
    text = re.sub(r"\s*```$", "", text)

    # 1) 整体解析：直接解析、再尝试截取 [ ... ]（容忍前后说明文字）
    rows = None
    for cand in (text, _bracket_slice(text)):
        if not cand:
            continue
        try:
            obj = json.loads(cand)
        except ValueError:
            continue
        if isinstance(obj, dict):
            obj = obj.get("items", [])
        if isinstance(obj, list):
            rows = [x for x in obj if isinstance(x, dict)]
            break

    # 2) 兜底：逐条提取 {...}，容忍尾部被截断、缺少闭合 ]
    if rows is None:
        rows = [x for x in _extract_json_objects(text) if "id" in x or "text" in x]
        if not rows:
            raise ValueError("模型输出无法解析为 JSON（长度=%d，有效行=0）" % len(text))

    out, seen = [], set()
    for row in rows:
        rid = str(row.get("id") or "").strip()
        txt = " ".join(str(row.get("text") or "").split()).strip()
        if rid not in valid_ids or rid in seen or not txt:
            continue
        seen.add(rid)
        due = marker.normalize_due_time(row.get("due_time"))
        out.append({"id": rid, "text": txt[:60], "due_time": due})
    return out


def batch_ready(cfg_ds: dict) -> tuple[bool, str]:
    b = cfg_ds["batch"]
    state = store.load_state()
    pending = sum(1 for r in store.load_raw()["records"].values() if not r.get("triaged"))
    if pending <= 0:
        return False, "无待整理原始记录"
    if pending >= b["min_pending"]:
        return True, "pending=%d >= %d" % (pending, b["min_pending"])
    return False, "pending=%d < %d" % (pending, b["min_pending"])


def run_triage(force: bool = False) -> dict:
    """执行一轮统一整理；失败时保留 pending，不改动待办。"""
    cfg_ds = cfg.get_deepseek_config()
    if not cfg_ds["enabled"] or not cfg_ds["api_key"]:
        return {"skipped": "deepseek 未启用或未配置 api_key"}
    if not force:
        ready, reason = batch_ready(cfg_ds)
        if not ready:
            return {"skipped": reason}

    b = cfg_ds["batch"]
    selected = store.pending_messages(b["max_messages"])
    if not selected:
        return {"skipped": "无待整理原始记录"}

    lines, sent, total_chars = [], [], 0
    for rec in selected:
        line = "- id=%s | mark=%s | 时间=%s | 来源=%s·%s | 内容=%s" % (
            rec["id"], rec["mark"], rec.get("time", ""),
            rec.get("session", ""), rec.get("sender", ""),
            str(rec.get("content", "")).replace("\n", " "),
        )
        if total_chars + len(line) > b["max_chars"]:
            break
        lines.append(line)
        sent.append(rec)
        total_chars += len(line)
    if not sent:
        return {"skipped": "单条消息超过 max_chars"}

    user_content = "以下是新消息，请按规则整理为待办 JSON：\n%s\n当前时间：%s" % (
        "\n".join(lines), dt.datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    )
    valid_ids = {str(r["id"]) for r in sent}
    raw_by_id = {str(r["id"]): r for r in sent}
    # 写前账本：调用 DeepSeek 前先落盘，服务端重启或客户端重连都不会重复发送已发过的聊天记录
    store.mark_sent_to_deepseek({str(r["mark"]) for r in sent})
    try:
        content, usage = chat_completion(cfg_ds, user_content)
        rows = parse_rows(content, valid_ids)
    except Exception as e:
        store.record_triage_result(calls_delta=0, error=str(e))
        store.log("DeepSeek 整理失败（原始记录已保留）: %s" % str(e)[:200])
        return {"error": str(e)[:200]}

    overrides = store.load_state().get("done_overrides", {})
    candidates = merge.bind_marks_to_todos(rows, raw_by_id)
    raw_marks = set(store.load_raw()["records"].keys())
    existing = store.load_todos()["items"]
    merged, stats = merge.merge_todos(existing, candidates, raw_marks, overrides=overrides)
    seq = store.assign_seq_to_items(merged)
    store.save_todos(merged)
    # raw["records"] 以 mark 为键，id 可能是原始消息 ID，必须按 mark 标记已整理
    # 同时把正文特征值已在待办中的旧记录一并标记，避免反复整理
    from . import marker as _marker
    merged_content = {str(x.get("content_mark") or "") for x in merged if x.get("content_mark")}
    dup_marks = {
        m for m, r in store.load_raw()["records"].items()
        if (str(r.get("content_mark") or "") or _marker.content_mark_of_record(r)) in merged_content
        or (overrides.get(m) or {}).get("deleted")
    }
    store.mark_triaged({str(r["mark"]) for r in sent} | dup_marks)
    store.record_triage_result(calls_delta=1)
    store.log("统一整理 OK: 输入 %d 条 -> 候选 %d 条 | 新增 %d, 同标记跳过 %d, 同内容跳过 %d, 近似内容跳过 %d, 标记不匹配拒绝 %d, 已删除抑制 %d | tokens=%s" % (
        len(sent), len(candidates), stats["added"], stats["duplicate_mark"],
        stats["duplicate_content"], stats["duplicate_similar"],
        stats["unmatched_mark"], stats["suppressed_deleted"],
        usage.get("total_tokens", "?"),
    ))
    return {"ok": True, "input": len(sent), "candidates": len(candidates), **stats,
            "seq": seq, "tokens": usage.get("total_tokens", 0)}
