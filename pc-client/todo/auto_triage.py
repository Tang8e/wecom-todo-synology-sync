# -*- coding: utf-8 -*-
"""把 AI 整理后的待办结果安全写回 todos.json（浮窗显示）。

本脚本不做规则式正文搬运：消息语义整理由 WorkBuddy / 任意 AI 完成。
整理流程见 docs/USER_GUIDE_ZH.md 的「AI 整理协议」一节：
  1. AI 读取 inbox.json 的 pending，按语义提炼为简洁待办；
  2. 写入 triage_result.json（数组，或 {"items": [...]}）；
  3. 执行 py -3 auto_triage.py --apply triage_result.json 写回。

写回规则：
  - 按 id 合并，已有条目不删除，用户勾选的 done 状态优先生效；
  - 仅当 todos.json 原子写入成功后，才清空 inbox.json 的 pending；
  - 全程原子替换，避免与浮窗每 2 秒的读取冲突。

用法：
    py -3 auto_triage.py --apply triage_result.json
    py -3 auto_triage.py --apply triage_result.json --dry-run
    py -3 auto_triage.py --show-pending
"""
import argparse
import hashlib
import json
import os
import sys
import tempfile
from datetime import datetime
from pathlib import Path

BASE = Path(__file__).resolve().parent.parent
if str(BASE) not in sys.path:
    sys.path.insert(0, str(BASE))
import todo_state
import marker
import pc_db
INBOX = BASE / "state" / "inbox.json"
TODOS = BASE / "state" / "todos.json"
MAX_ITEMS = 500
MAX_TEXT = 120

atomic_write_json = pc_db.write_json
read_json = pc_db.read_json


def normalize_triage_item(row: dict) -> dict | None:
    if not isinstance(row, dict):
        return None
    text = " ".join(marker.clean_content(row.get("text")).split()).strip()
    if not text:
        return None
    item_id = str(row.get("id") or "").strip()
    mark = str(row.get("mark") or "").strip()
    if mark:
        # 待办 ID 直接等于本地标记，保证一条原始记录至多对应一条待办
        item_id = mark
    if not item_id:
        item_id = "ai-" + hashlib.md5(text.encode("utf-8")).hexdigest()[:12]
    date_val = str(row.get("date") or "").strip()
    if not date_val:
        t = str(row.get("time") or "")
        date_val = t[:10] if len(t) >= 10 and t[4] == "-" else datetime.now().strftime("%Y-%m-%d")
    return {
        "id": item_id,
        "mark": mark,
        "text": text[:MAX_TEXT],
        "source": str(row.get("source") or "").strip(),
        "time": str(row.get("time") or "").strip(),
        "date": date_val,
        "due_time": (marker.normalize_due_time(row.get("due_time"))
                     or str(row.get("time") or "").strip()[:16]),
        "done": bool(row.get("done", False)),
        "deleted": bool(row.get("deleted", False)),
        "deleted_at": str(row.get("deleted_at") or ""),
        "pre_delete_done": row.get("pre_delete_done"),
        "content_mark": str(row.get("content_mark") or "").strip(),
        "updated_at": str(row.get("updated_at") or datetime.now().strftime("%Y-%m-%d %H:%M:%S")),
    }


def apply_items(triage_items: list, clear_pending: bool = True,
                clear_ids: set | None = None, dry_run: bool = False) -> dict:
    """将 AI 整理结果按 id 合并进 todos.json；成功后清空 inbox.json 的 pending。

    clear_ids 不为 None 时，只清除本次实际发送给模型的消息 id，未发送的积压消息
    继续留在 pending 中，由下一轮继续整理，避免超量批次被截断时丢消息。
    """
    todos = read_json(TODOS, {"items": []})
    current = todos.get("items", []) if isinstance(todos, dict) else []
    by_id = {str(x.get("id")): dict(x) for x in current if isinstance(x, dict)}
    by_content = {
        str(x.get("content_mark")): str(x.get("id"))
        for x in current if isinstance(x, dict) and x.get("content_mark")
    }
    # 原始聊天记录标记表（来自 inbox.pending 与已有待办）：待办标记必须与之匹配
    inbox = read_json(INBOX, {"pending": []})
    pending_before = inbox.get("pending", []) if isinstance(inbox, dict) else []
    known_marks = {str(x.get("mark")) for x in pending_before if isinstance(x, dict) and x.get("mark")}
    known_marks |= {str(x.get("mark")) for x in current if isinstance(x, dict) and x.get("mark")}
    content_by_mark = {
        str(x.get("mark")): str(x.get("content_mark") or "")
        for x in pending_before if isinstance(x, dict) and x.get("mark")
    }

    added, updated = [], []
    dup_mark = dup_content = unmatched_mark = suppressed_deleted = dup_similar = 0
    suppressed = todo_state.load_suppressed()
    for raw in triage_items:
        item = normalize_triage_item(raw)
        if not item:
            continue
        mid = item["id"]
        mark = item.get("mark", "")
        cm = item.get("content_mark") or content_by_mark.get(mark, "")
        if cm:
            item["content_mark"] = cm
        # 用户编辑/删除过的记录不再生成待办
        if todo_state.is_suppressed(mark, cm, suppressed):
            entry = suppressed.get(mark) or {}
            if entry.get("deleted"):
                suppressed_deleted += 1
                continue
            if entry.get("text"):
                item["text"] = entry["text"]
            if "due_time" in entry:
                item["due_time"] = entry["due_time"]
        if "due_time" not in item:
            item["due_time"] = ""
        if mark:
            if not mark.startswith("manual:") and mark not in known_marks:
                unmatched_mark += 1
                continue
            if any(str(x.get("mark")) == mark for x in by_id.values()):
                # 相同标记：不合并、不覆盖正文
                dup_mark += 1
                continue
        if cm and cm in by_content:
            # 相同消息内容特征值：视为同一待办
            dup_content += 1
            continue
        if mark.startswith("mk1:") and any(
            marker.similar_content(item["text"], old.get("text", ""),
                                   item["time"], old.get("time", ""))
            for old_m, old in by_id.items()
            if old_m != mid and str(old_m).startswith("mk1:")
        ):
            # 同一通知在不同群/相隔几秒转发，正文几乎一致 → 按一条消息算
            dup_similar += 1
            continue
        if mid in by_id:
            # 已勾选状态由用户/浮窗掌控，整理结果不得覆盖为未完成
            item["done"] = bool(by_id[mid].get("done", False))
            if by_id[mid].get("text") != item["text"]:
                updated.append(mid)
        else:
            added.append(mid)
        by_id[mid] = item
        if cm:
            by_content[cm] = mid

    merged = list(by_id.values())
    merged.sort(key=todo_state.sort_key, reverse=True)
    if len(merged) > MAX_ITEMS:
        active = [x for x in merged if not x.get("deleted") and not x.get("done")]
        other = [x for x in merged if x.get("deleted") or x.get("done")]
        merged = active + other[-max(0, MAX_ITEMS - len(active)):]
        merged.sort(key=todo_state.sort_key, reverse=True)

    remaining = 0
    if not dry_run:
        atomic_write_json(TODOS, {"items": merged})
        inbox = read_json(INBOX, {"pending": []})
        if isinstance(inbox, dict):
            before = inbox.get("pending", [])
            if clear_ids is not None:
                keep = [x for x in before if str(x.get("id")) not in clear_ids]
            elif clear_pending:
                keep = []
            else:
                keep = before
            if clear_ids is not None or clear_pending:
                inbox["pending"] = keep
                inbox["updated_at"] = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
                atomic_write_json(INBOX, inbox)
            remaining = len(keep)

    return {
        "added": len(added), "updated": len(updated), "total": len(merged),
        "duplicate_mark": dup_mark, "duplicate_content": dup_content,
        "unmatched_mark": unmatched_mark, "suppressed_deleted": suppressed_deleted,
        "duplicate_similar": dup_similar,
        "cleared_pending": bool((clear_ids is not None or clear_pending) and not dry_run),
        "remaining_pending": remaining,
    }


def load_triage_file(path: Path) -> list:
    raw = json.loads(path.read_text(encoding="utf-8"))
    if isinstance(raw, dict):
        raw = raw.get("items", [])
    if not isinstance(raw, list):
        raise ValueError("整理结果必须是数组或 {\"items\": [...]}")
    return raw


def main():
    ap = argparse.ArgumentParser(description="AI 整理结果写回待办浮窗")
    ap.add_argument("--apply", metavar="JSON", help="AI 整理后的待办 JSON 文件")
    ap.add_argument("--dry-run", action="store_true", help="只统计，不写文件")
    ap.add_argument("--keep-pending", action="store_true", help="写回后保留 inbox.json 的 pending")
    ap.add_argument("--show-pending", action="store_true", help="打印 inbox.json 中待整理的消息")
    args = ap.parse_args()

    if args.show_pending:
        inbox = read_json(INBOX, {"pending": []})
        pending = inbox.get("pending", []) if isinstance(inbox, dict) else []
        print(json.dumps(pending, ensure_ascii=False, indent=2))
        return

    if not args.apply:
        ap.error("请指定 --apply <json文件>，或使用 --show-pending 查看待整理消息")

    items = load_triage_file(Path(args.apply))
    r = apply_items(items, clear_pending=not args.keep_pending, dry_run=args.dry_run)
    print("[%s] 写回完成: 新增 %d, 更新 %d, 当前共 %d%s" % (
        datetime.now().strftime("%H:%M:%S"), r["added"], r["updated"], r["total"],
        " (dry-run)" if args.dry_run else "",
    ))


if __name__ == "__main__":
    main()
