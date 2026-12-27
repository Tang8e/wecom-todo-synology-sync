# -*- coding: utf-8 -*-
"""服务端本地管理脚本（在映射目录内直接运行，不经过网络）。

用法：
    python server/tools/admin.py --stats              # 查看运行统计（不含正文）
    python server/tools/admin.py --triage             # 立即按标记整理一轮
    python server/tools/admin.py --rebuild            # 用原始记录标记重检现有待办（剔除标记不匹配项）
    python server/tools/admin.py --export out.json    # 导出待办 JSON（含标记，便于核对）
"""
import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from core import merge, store, triage


def main():
    ap = argparse.ArgumentParser(description="群晖服务端本地管理")
    ap.add_argument("--stats", action="store_true")
    ap.add_argument("--triage", action="store_true")
    ap.add_argument("--rebuild", action="store_true", help="按原始记录标记校验并重建待办")
    ap.add_argument("--export", metavar="FILE", help="导出待办到指定 JSON 文件")
    args = ap.parse_args()

    if args.stats:
        s = store.get_sync(0, 0)["stats"]
        print(json.dumps(s, ensure_ascii=False, indent=2))
        return
    if args.triage:
        print(json.dumps(triage.run_triage(force=True), ensure_ascii=False, indent=2))
        return
    if args.rebuild:
        raw_marks = set(store.load_raw()["records"].keys())
        existing = store.load_todos()["items"]
        merged, stats = merge.merge_todos([], existing, raw_marks, strict_mark_match=True)
        for item in merged:
            item["seq"] = item.get("seq") or 0
        store.assign_seq_to_items(merged)
        store.save_todos(merged)
        print(json.dumps({"kept": len(merged), **stats}, ensure_ascii=False, indent=2))
        return
    if args.export:
        data = store.load_todos()
        Path(args.export).write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
        print("已导出 %d 条待办 -> %s" % (len(data["items"]), args.export))
        return
    ap.print_help()


if __name__ == "__main__":
    main()
