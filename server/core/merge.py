# -*- coding: utf-8 -*-
"""按标记（mark）与消息内容特征值（mc1）检测合并待办。

需求 3 + 跨端内容合并：
  1. 每条原始聊天记录在客户端本地计算唯一标记 mark（mk1，见 marker.py）
     与正文特征值 content_mark（mc1，仅由消息正文算出）；
  2. 大模型只输出 id + text，服务端按 id 找到原始记录，在本地把该记录的
     mark 与 content_mark 绑定到生成的待办上（绝不信任模型自报 mark）；
  3. 合并待办集合时：mk1: 标记必须存在于原始聊天记录标记表中；
     manual: 手动待办无原始记录，免除此项校验；
  4. 相同 mark（mk1）或相同正文特征值（mc1）均视为同一待办 → 直接跳过，
     不覆盖、不拼接、不生成第二条，即「聊天记录特征值和群晖端已有聊天记录
     特征值相同，视为同一待办」；
  5. 用户勾选完成状态（done）由单独的 done_overrides 同步，不参与待办内容合并。
"""
from . import config as cfg
from . import marker, store


def bind_marks_to_todos(triaged_rows: list, raw_by_id: dict, client_id: str = "") -> list:
    """把模型输出的 (id, text) 与原始记录本地绑定，生成带 mark / content_mark 的待办候选。

    raw_by_id: {原始记录 id: 原始记录 dict}
    """
    state = store.load_state()
    done_overrides = state.get("done_overrides", {})
    out = []
    for row in triaged_rows:
        if not isinstance(row, dict):
            continue
        rid = str(row.get("id") or "").strip()
        text = " ".join(marker.clean_content(row.get("text")).split()).strip()
        raw = raw_by_id.get(rid)
        if not raw or not text:
            continue
        # 标记必须来自服务端保存的原始记录，且再次按原始字段校验一致
        mark = str(raw.get("mark") or "")
        if not marker.verify_record(raw):
            continue
        cm = str(raw.get("content_mark") or "") or marker.content_mark_of_record(raw)
        done = bool(done_overrides.get(mark, {}).get("done", False))
        ov = done_overrides.get(mark, {})
        out.append({
            "id": marker.todo_id_of_mark(mark),
            "mark": mark,
            "content_mark": cm,
            "source_msg_id": rid,
            "text": str(ov.get("text") or text[:120])[:120],
            "source": "·".join(x for x in (raw.get("session", ""), raw.get("sender", "")) if x),
            "time": raw.get("time", ""),
            "date": raw.get("date") or raw.get("time", "")[:10],
            "due_time": (marker.normalize_due_time(ov.get("due_time"))
                         or marker.normalize_due_time(row.get("due_time"))
                         or str(raw.get("time") or "")[:16]),
            "done": bool(ov.get("done", False)),
            "deleted": bool(ov.get("deleted", False)),
            "origin": "server",
            "client_id": client_id or raw.get("client_id", ""),
            "seq": 0,
            "updated_at": store.now_str(),
        })
    return out


def merge_todos(existing: list, incoming: list, raw_marks: set | None = None,
                strict_mark_match: bool | None = None, raw_records: dict | None = None,
                overrides: dict | None = None) -> dict:
    """按标记与正文特征值合并待办；返回 (merged_list, stats)。

    相同 mark 或相同 content_mark → 不合并；
    mk1: 标记不在原始记录标记表中 → 不合并；
    overrides 中已删除的标记不重新生成，已编辑的正文/完成时间优先生效。
    """
    if strict_mark_match is None:
        strict_mark_match = cfg.get_merge_config()["strict_mark_match"]
    if raw_records is None:
        raw_records = store.load_raw()["records"]
    if raw_marks is None:
        raw_marks = set(raw_records.keys())

    # 从原始记录表补出每条 mark 对应的正文特征值（兼容旧数据）
    raw_content_by_mark = {}
    for m, r in raw_records.items():
        cm = r.get("content_mark") or marker.content_mark_of_record(r)
        if cm:
            raw_content_by_mark[m] = cm

    by_mark = {}
    by_content = {}
    stats = {"added": 0, "duplicate_mark": 0, "duplicate_content": 0,
             "unmatched_mark": 0, "no_mark": 0, "suppressed_deleted": 0,
             "suppressed_done": 0, "duplicate_similar": 0}

    def _similar_to_existing(text: str, time_str: str, m: str) -> bool:
        if not marker.is_chat_mark(m):
            return False
        for old_m, old in by_mark.items():
            if old_m == m or not marker.is_chat_mark(old_m):
                continue
            if marker.similar_content(text, old.get("text", ""), time_str, old.get("time", "")):
                return True
        return False

    for item in existing:
        if not isinstance(item, dict):
            continue
        m = str(item.get("mark") or "").strip()
        if not m:
            continue
        row = dict(item)
        cm = str(row.get("content_mark") or "").strip() or raw_content_by_mark.get(m, "")
        if cm:
            row["content_mark"] = cm
            by_content[cm] = m
        if _similar_to_existing(row.get("text", ""), row.get("time", ""), m):
            stats["duplicate_similar"] += 1
            continue
        by_mark[m] = row

    raw_content_marks = set(raw_content_by_mark.values())
    overrides = overrides or {}
    for item in incoming:
        if not isinstance(item, dict):
            continue
        m = str(item.get("mark") or "").strip()
        if not m:
            stats["no_mark"] += 1
            continue
        ov = overrides.get(m) or {}
        if ov.get("deleted"):
            # 用户已删除的待办，重新采集或整理时绝不再次生成
            stats["suppressed_deleted"] += 1
            continue
        if ov.get("done") and not ov.get("deleted"):
            # 用户已勾选完成的待办，旧消息重传/重新整理时绝不再次生成到待办页
            stats["suppressed_done"] += 1
            continue
        cm = str(item.get("content_mark") or "").strip() or raw_content_by_mark.get(m, "")
        if cm and not marker.is_chat_mark(m):
            cm = ""  # 手动待办不参与正文特征值去重
        # 聊天记录标记（mk1:）必须匹配原始记录表；正文特征值匹配也视为同一原始记录（跨端来源）
        if (strict_mark_match and marker.is_chat_mark(m) and m not in raw_marks
                and not (cm and cm in raw_content_marks)):
            stats["unmatched_mark"] += 1
            continue
        if m in by_mark:
            stats["duplicate_mark"] += 1
            continue
        if cm and cm in by_content:
            # 正文特征值相同 → 视为同一待办
            stats["duplicate_content"] += 1
            continue
        if _similar_to_existing(str(item.get("text") or ""), str(item.get("time") or ""), m):
            # 同一通知在不同群/相隔几秒转发，正文几乎一致 → 按一条消息算
            stats["duplicate_similar"] += 1
            continue
        row = dict(item)
        row["id"] = marker.todo_id_of_mark(m)
        row["mark"] = m
        if cm:
            row["content_mark"] = cm
            by_content[cm] = m
        row.setdefault("done", False)
        if ov.get("text"):
            row["text"] = ov["text"]
        if "due_time" in ov:
            row["due_time"] = ov["due_time"]
        row.setdefault("due_time", "")
        row.setdefault("deleted", False)
        by_mark[m] = row
        stats["added"] += 1

    merged = list(by_mark.values())
    return merged, stats
