# -*- coding: utf-8 -*-
"""通过根目录 config.json 的 api / identity 段调用 OpenAI 兼容大模型 API，语义整理待办并写回浮窗。

仅使用 Python 标准库，无需额外安装依赖。默认 enabled=false，不会外发任何消息。

用法：
    py -3 todo/ai_triage_api.py --show-config     # 脱敏查看当前配置
    py -3 todo/ai_triage_api.py --test            # 连通性测试（只发固定测试句，不含聊天记录）
    py -3 todo/ai_triage_api.py --once            # 立即整理一轮（忽略批量阈值）
    py -3 todo/ai_triage_api.py --auto            # 按 batch 阈值触发，供 auto_watch.py 调用
    py -3 todo/ai_triage_api.py --dry-run         # 只显示将要发送的请求内容，不发起网络请求

配置变更只需编辑根目录 config.json，无需改本脚本。
"""
import argparse
import datetime as dt
import json
import os
import re
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

BASE = Path(__file__).resolve().parent.parent
if str(BASE) not in sys.path:
    sys.path.insert(0, str(BASE))
import config as app_config
import marker
import pc_db
import todo_state
try:
    import usage_stats
except ImportError:
    usage_stats = None

CONFIG = BASE / "config.json"
STATE_DIR = BASE / "state"
INBOX = STATE_DIR / "inbox.json"
RESULT = STATE_DIR / "triage_result.json"
STATE = STATE_DIR / "api_triage_state.json"
LOG = STATE_DIR / "api_triage.log"

def build_system_prompt(identity: dict) -> str:
    """身份单独由 config.json 的 identity 段配置。"""
    who = "、".join(str(identity.get(k) or "").strip() for k in ("school", "name", "role") if str(identity.get(k) or "").strip())
    extra = str(identity.get("extra_rules") or "").strip()
    role_line = ("你服务于：%s。\n" % who) if who else ""
    extra_line = ("\n补充要求：%s\n" % extra) if extra else ""
    return """你是企业微信待办整理器。把输入的新消息语义提炼成简洁待办，禁止原样搬运正文。
%s
背景：消息多来自语音转写，开头常混入拼音首字母、数字或乱码（如「f b `老师」「r n l今下午」「Z V T3.8孩子」），请忽略这些前缀按正文理解，不要因错字误判；语义完全无法辨认的跳过。%s
规则：
1. 过滤寒暄、确认（收到/好的/谢谢）、表情、纯图片/文件/链接、系统通知、表扬、寻物启事、纯闲聊，以及对话已以「好的/谢谢」等确认收尾的已办结事项。
2. 以输入中的「当前时间」为基准，过滤截止时间已过的事项，不要把已办完的事留在待办里。
3. 把通知、讨论、提问归纳成明确的动作：保留动作、对象、截止时间、地点、责任人，去掉口语和重复。
4. 每条输入消息对应输出至多一条待办；**不要把不同 id 或不同 mark 的消息合并成一条**，也不要把同一通知在不同群/不同客户端的重复消息合并（系统已按本地标记自动去重）。同一条消息含多个事项时写进同一条 text。每条 text 不超过 60 字，用简洁中文表达；若整批无需要用户处理的事项，输出空数组 []。
5. 每条结果只保留输入消息的原 id 和提炼后的 text；不要编造 id，不要输出 mark、source、time、date、done 字段（由程序按 id 与本地标记绑定回填）。
6. 若消息含明确的完成或截止时间（如「周一上午9点前」「明天放学前」「12月28日前」），以输入末尾的「当前时间」为基准换算成 `YYYY-MM-DD HH:MM`，在对应结果对象里输出 `"due_time": "YYYY-MM-DD HH:MM"`；若消息没有明确完成时间，不要输出 due_time 字段。
7. 只输出 JSON 数组，元素形如 {"id": "...", "text": "..."} 或 {"id": "...", "text": "...", "due_time": "YYYY-MM-DD HH:MM"}，不要任何解释文字或代码块标记。""" % (role_line, extra_line)


SYSTEM_PROMPT = build_system_prompt(app_config.get_identity())


def log(msg: str) -> None:
    line = "[%s] %s\n" % (dt.datetime.now().strftime("%Y-%m-%d %H:%M:%S"), msg)
    try:
        if LOG.exists() and LOG.stat().st_size > 512 * 1024:
            tail = LOG.read_text(encoding="utf-8", errors="replace")[-128 * 1024:]
            LOG.write_text(tail, encoding="utf-8")
        with open(LOG, "a", encoding="utf-8") as f:
            f.write(line)
    except OSError:
        pass
    try:
        print(line.strip())
    except UnicodeEncodeError:
        pass


def read_json(path, default):
    return pc_db.read_json(path, default)


def write_json(path, data) -> None:
    pc_db.write_json(path, data)


def resolve_api_key(raw: str) -> str:
    """支持直接填写 key，或填写 ${ENV_VAR} 从环境变量读取。"""
    raw = str(raw or "").strip()
    m = re.fullmatch(r"\$\{([A-Za-z_][A-Za-z0-9_]*)\}", raw)
    if m:
        return os.environ.get(m.group(1), "").strip()
    return raw


def load_config() -> dict:
    cfg = app_config.get_api()
    if not cfg:
        raise ValueError("配置文件不存在或缺少 api 段: %s" % CONFIG)
    return cfg


def effective_config(cfg: dict) -> dict:
    return {
        "enabled": bool(cfg.get("enabled", False)),
        "base_url": str(cfg.get("base_url", "")).strip().rstrip("/"),
        "api_key": resolve_api_key(cfg.get("api_key", "")),
        "model": str(cfg.get("model", "")).strip(),
        "temperature": float(cfg.get("temperature", 0.2)),
        "max_tokens": int(cfg.get("max_tokens", 800)),
        "timeout": int(cfg.get("timeout", 60)),
        "max_retries": max(0, min(5, int(cfg.get("max_retries", 2)))),
        "json_object": bool(cfg.get("response_format_json_object", False)),
        "batch": cfg.get("batch") if isinstance(cfg.get("batch"), dict) else {},
    }


def masked_key(key: str) -> str:
    if not key:
        return "(空)"
    if len(key) <= 8:
        return "***"
    return key[:3] + "***" + key[-3:]


def chat_completion(cfg: dict, user_content: str, force_plain: bool = False, tag: str = "triage") -> tuple[str, dict]:
    """调用 OpenAI 兼容 /chat/completions，返回 (assistant_content, usage)。"""
    url = cfg["base_url"] + "/chat/completions"
    if not cfg["base_url"] or not cfg["model"]:
        raise ValueError("base_url 或 model 未配置，请编辑 config.json")
    body = {
        "model": cfg["model"],
        "messages": [
            {"role": "system", "content": build_system_prompt(app_config.get_identity())},
            {"role": "user", "content": user_content},
        ],
        "temperature": cfg["temperature"],
        "max_tokens": cfg["max_tokens"],
    }
    if cfg["json_object"] and not force_plain:
        body["response_format"] = {"type": "json_object"}

    headers = {"Content-Type": "application/json"}
    if cfg["api_key"]:
        headers["Authorization"] = "Bearer " + cfg["api_key"]

    last_err = None
    for attempt in range(cfg["max_retries"] + 1):
        req = urllib.request.Request(
            url, data=json.dumps(body, ensure_ascii=False).encode("utf-8"),
            headers=headers, method="POST",
        )
        try:
            with urllib.request.urlopen(req, timeout=cfg["timeout"]) as resp:
                data = json.loads(resp.read().decode("utf-8", errors="replace"))
            choices = data.get("choices") or []
            if not choices:
                raise ValueError("API 返回无 choices: %s" % str(data)[:300])
            msg = choices[0].get("message") or {}
            content = msg.get("content")
            if isinstance(content, list):
                content = "".join(
                    x.get("text", "") for x in content if isinstance(x, dict) and x.get("type") == "text"
                )
            if not isinstance(content, str) or not content.strip():
                raise ValueError("API 返回内容为空（可能触发内容过滤或 max_tokens 过小）")
            usage = data.get("usage") or {}
            if usage_stats is not None:
                usage_stats.record_usage(usage, tag=tag)
            return content.strip(), usage
        except urllib.error.HTTPError as e:
            detail = e.read().decode("utf-8", errors="replace")[:300]
            last_err = "HTTP %d: %s" % (e.code, detail)
            # 400 常见于不支持 response_format，自动降级重试一次
            if e.code == 400 and body.get("response_format") and not force_plain:
                log("接口不支持 response_format，自动去掉后重试")
                return chat_completion(cfg, user_content, force_plain=True)
            if e.code in (408, 429, 500, 502, 503, 504) and attempt < cfg["max_retries"]:
                time.sleep(2 * (attempt + 1))
                continue
            raise RuntimeError(last_err) from None
        except (urllib.error.URLError, TimeoutError, OSError, ValueError) as e:
            last_err = "%s: %s" % (type(e).__name__, e)
            if attempt < cfg["max_retries"]:
                time.sleep(2 * (attempt + 1))
                continue
            raise RuntimeError(last_err) from None
    raise RuntimeError(last_err or "API 调用失败")


def parse_items(content: str, valid_ids: set | None = None, meta_by_id: dict | None = None) -> list:
    """从模型输出中提取 JSON 待办数组，校验 id，并按 id 从本地回填 source / time。"""
    text = content.strip()
    text = re.sub(r"^```(?:json)?\s*", "", text)
    text = re.sub(r"\s*```$", "", text)
    start = min([i for i in (text.find("["), text.find("{")) if i >= 0] or [0])
    try:
        data = json.loads(text[start:])
    except ValueError:
        m = re.search(r"(\[\s*\{.*?\}\s*\])", text[start:], re.S)
        if not m:
            raise ValueError("模型输出无法解析为 JSON: %s" % text[:200])
        data = json.loads(m.group(1))
    if isinstance(data, dict):
        data = data.get("items", [])
    if not isinstance(data, list):
        raise ValueError("模型输出不是数组")

    out, seen = [], set()
    for row in data:
        if not isinstance(row, dict):
            continue
        mid = str(row.get("id") or "").strip()
        if valid_ids is not None and mid not in valid_ids:
            continue
        if not mid or mid in seen:
            continue
        text_val = " ".join(marker.clean_content(text_val).split()).strip()
        if not text_val:
            continue
        seen.add(mid)
        meta = (meta_by_id or {}).get(mid) or {}
        src = str(meta.get("source") or "").strip()
        if not src:
            src = "·".join(
                x for x in (str(meta.get("session") or "").strip(), str(meta.get("sender") or "").strip()) if x
            )
        out.append({
            "id": mid,
            "mark": str(meta.get("mark") or "").strip(),
            "content_mark": str(meta.get("content_mark") or "").strip(),
            "text": text_val[:60],
            "source": src or str(row.get("source") or "").strip(),
            "time": str(meta.get("time") or row.get("time") or "").strip(),
            "due_time": marker.normalize_due_time(row.get("due_time")),
        })
    return out


def batch_ready(cfg: dict, pending: list, state: dict) -> tuple[bool, str]:
    b = cfg["batch"]
    min_pending = int(b.get("min_pending", 3))
    min_interval = float(b.get("min_interval_min", 30))
    if not pending:
        return False, "pending 为空"
    last = state.get("last_run")
    elapsed = None
    if last:
        try:
            elapsed = (dt.datetime.now() - dt.datetime.fromisoformat(last)).total_seconds() / 60
        except ValueError:
            elapsed = None
    if len(pending) >= min_pending:
        return True, "pending=%d >= %d" % (len(pending), min_pending)
    if elapsed is None or elapsed >= min_interval:
        return True, "距上次整理 %.1f 分钟 >= %.1f 分钟" % (elapsed or 9999, min_interval)
    return False, "pending=%d < %d 且距上次整理仅 %.1f 分钟 < %.1f 分钟" % (
        len(pending), min_pending, elapsed, min_interval
    )


def run_once(auto: bool = False, dry_run: bool = False) -> dict:
    cfg = effective_config(load_config())
    state = read_json(STATE, {})
    if not dry_run:
        if not cfg["enabled"]:
            if auto:
                return {"skipped": "disabled"}
            log("API 整理未启用：请先在 config.json 把 enabled 改为 true 并填写 api_key")
            return {"skipped": "disabled"}
        if not cfg["api_key"]:
            log("未配置 api_key（本地 Ollama 可填任意非空值）")
            return {"skipped": "no_api_key"}

    inbox = read_json(INBOX, {"pending": []})
    pending = inbox.get("pending", []) if isinstance(inbox, dict) else []
    # 已发给 DeepSeek 或已编辑/删除的记录，客户端重启/重连后绝不重复发送或采集
    suppressed = todo_state.load_suppressed()
    sent_ledger = todo_state.load_sent()
    before_filter = len(pending)
    pending = [m for m in pending if isinstance(m, dict)
               and not m.get("sent_to_deepseek")
               and not todo_state.is_suppressed(str(m.get("mark") or ""),
                                                str(m.get("content_mark") or ""), suppressed)
               and not todo_state.is_sent(str(m.get("mark") or ""),
                                          str(m.get("content_mark") or ""), sent_ledger)]
    if len(pending) != before_filter:
        inbox["pending"] = pending
        write_json(INBOX, inbox)
    if auto:
        ready, reason = batch_ready(cfg, pending, state)
        if not ready:
            log("跳过 API 整理: %s" % reason)
            return {"skipped": reason}

    b = cfg["batch"]
    max_messages = max(1, int(b.get("max_messages", 120)))
    max_chars = max(500, int(b.get("max_chars", 24000)))
    selected = list(pending[-max_messages:])
    lines, sent_msgs, total_chars = [], [], 0
    for m in selected:
        line = "- id=%s | mark=%s | 时间=%s | 来源=%s·%s | 内容=%s" % (
            m.get("id", ""), m.get("mark", ""), m.get("time", ""), m.get("session", ""),
            m.get("sender", ""), str(m.get("content", "")).replace("\n", " "),
        )
        if total_chars + len(line) > max_chars:
            break
        lines.append(line)
        sent_msgs.append(m)
        total_chars += len(line)
    valid_ids = {str(m.get("id")) for m in sent_msgs}
    sent_keys = [str(m.get("mark") or m.get("id")) for m in sent_msgs]
    cm_by_mark = {str(m.get("mark") or m.get("id")): str(m.get("content_mark") or "") for m in sent_msgs}
    user_content = "以下是新消息，请按规则整理为待办 JSON：\n%s\n当前时间：%s" % (
        "\n".join(lines), dt.datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    )

    if dry_run:
        print("=== 将发送 %d 条消息，约 %d 字符到 %s (%s) ===" % (
            len(lines), total_chars, cfg["base_url"], cfg["model"]))
        print(user_content)
        return {"dry_run": True, "messages": len(lines)}

    # 写前账本：在请求 DeepSeek 之前持久化已发送标记与 inbox 状态，重启/重连不重复发送
    todo_state.mark_sent(sent_keys, cm_by_mark)
    inbox = read_json(INBOX, {"pending": []})
    if isinstance(inbox, dict):
        for m in inbox.get("pending", []):
            if str(m.get("id")) in valid_ids:
                m["sent_to_deepseek"] = True
        write_json(INBOX, inbox)

    try:
        content, usage = chat_completion(cfg, user_content)
        meta_by_id = {str(m.get("id")): m for m in selected}
        items = parse_items(content, valid_ids, meta_by_id)
        date_by_id = {str(m.get("id")): str(m.get("date") or "") for m in selected}
        for it in items:
            it["date"] = date_by_id.get(it["id"]) or dt.datetime.now().strftime("%Y-%m-%d")
    except Exception as e:
        state["errors"] = int(state.get("errors", 0)) + 1
        state["last_error"] = str(e)[:300]
        write_json(STATE, state)
        # 已发出的消息不再重试发送，直接从 pending 清除
        inbox = read_json(INBOX, {"pending": []})
        if isinstance(inbox, dict):
            inbox["pending"] = [m for m in inbox.get("pending", []) if str(m.get("id")) not in valid_ids]
            write_json(INBOX, inbox)
        log("API 整理失败（已发送记录不重发，未改动 todos.json）: %s" % e)
        return {"error": str(e)}

    write_json(RESULT, items)
    import auto_triage
    r = auto_triage.apply_items(items, clear_ids=valid_ids)

    state["last_run"] = dt.datetime.now().isoformat(timespec="seconds")
    state["calls"] = int(state.get("calls", 0)) + 1
    state["last_items"] = len(items)
    state["last_usage"] = usage
    state["errors"] = int(state.get("errors", 0))
    write_json(STATE, state)
    log("API 整理 OK: 输入 %d 条 -> 待办 %d 条（新增 %d, 更新 %d, 当前共 %d, 剩余待整理 %d）, tokens=%s, 缓存命中输入=%s, 缓存未命中输入=%s" % (
        len(lines), len(items), r["added"], r["updated"], r["total"], r["remaining_pending"],
        usage.get("total_tokens", "?"),
        usage.get("prompt_cache_hit_tokens", "?"),
        usage.get("prompt_cache_miss_tokens", "?"),
    ))
    return {"ok": True, "items": len(items), "added": r["added"], "updated": r["updated"]}


def run_test() -> dict:
    cfg = effective_config(load_config())
    if not cfg["api_key"]:
        log("测试失败：未配置 api_key，请编辑 config.json")
        return {"error": "no_api_key"}
    prompt = "当前时间：%s\n- id=api-test-1 | 时间=23:00 | 来源=连通性测试·系统 | 内容=请于明天上午9点前把测试材料交到教务处" % (
        dt.datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    )
    try:
        content, usage = chat_completion(cfg, prompt, tag="test")
        items = parse_items(content, {"api-test-1"})
        log("连通性测试 OK: %s / %s, 解析出 %d 条, tokens=%s, 缓存命中输入=%s, 缓存未命中输入=%s, 未改动任何待办数据" % (
            cfg["base_url"], cfg["model"], len(items), usage.get("total_tokens", "?"),
            usage.get("prompt_cache_hit_tokens", "?"),
            usage.get("prompt_cache_miss_tokens", "?"),
        ))
        return {"ok": True, "items": items}
    except Exception as e:
        log("连通性测试失败: %s" % e)
        return {"error": str(e)}


def show_config() -> None:
    cfg = effective_config(load_config())
    ident = app_config.get_identity()
    visible = lambda d: {k: v for k, v in d.items() if not k.startswith("_")} if isinstance(d, dict) else d
    print("identity    :", json.dumps(visible(ident), ensure_ascii=False))
    print("base_date   :", app_config.get_base_date() or "(未设置)")
    print("enabled     :", cfg["enabled"])
    print("base_url    :", cfg["base_url"])
    print("api_key     :", masked_key(cfg["api_key"]))
    print("model       :", cfg["model"])
    print("temperature :", cfg["temperature"])
    print("max_tokens  :", cfg["max_tokens"])
    print("timeout     :", cfg["timeout"])
    print("max_retries :", cfg["max_retries"])
    print("batch       :", json.dumps(visible(cfg["batch"]), ensure_ascii=False))
    print("config file :", CONFIG)


def main():
    try:
        sys.stdout.reconfigure(encoding="utf-8")
    except (AttributeError, OSError):
        pass
    ap = argparse.ArgumentParser(description="配置文件驱动的大模型 API 待办整理")
    ap.add_argument("--auto", action="store_true", help="按 batch 阈值触发（供 auto_watch.py 调用）")
    ap.add_argument("--once", action="store_true", help="立即整理一轮，忽略批量阈值")
    ap.add_argument("--test", action="store_true", help="连通性测试，只发固定测试句")
    ap.add_argument("--dry-run", action="store_true", help="显示将要发送的内容，不发起网络请求")
    ap.add_argument("--show-config", action="store_true", help="脱敏显示当前配置")
    args = ap.parse_args()

    if args.show_config:
        show_config()
    elif args.test:
        run_test()
    elif args.dry_run:
        run_once(auto=False, dry_run=True)
    elif args.auto or args.once:
        run_once(auto=args.auto, dry_run=False)
    else:
        ap.print_help()


if __name__ == "__main__":
    main()
