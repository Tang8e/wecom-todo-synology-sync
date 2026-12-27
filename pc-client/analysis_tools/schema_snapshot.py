# -*- coding: utf-8 -*-
"""企业微信解密库 schema 快照与结构变化对比（仅标准库，只读）。

用法：
    py -3 schema_snapshot.py                         # 打印当前结构摘要
    py -3 schema_snapshot.py --save schema_baseline.json
    py -3 schema_snapshot.py --compare schema_baseline.json

只读取 sqlite_master / PRAGMA / 行数，不读取任何消息正文。
"""
import argparse
import json
import os
import sqlite3
import sys
from datetime import datetime
from pathlib import Path

BASE = Path(__file__).resolve().parent
DEFAULT_DB_DIR = BASE.parent / "data" / "wxwork_decrypted"


def snapshot_db(path: Path) -> dict:
    uri = "file:" + path.as_posix() + "?mode=ro"
    conn = sqlite3.connect(uri, uri=True)
    try:
        tables = {}
        for name, obj_type, sql in conn.execute(
            "SELECT name, type, sql FROM sqlite_master WHERE type IN ('table','view','index') ORDER BY type, name"
        ):
            if obj_type == "index":
                continue
            cols = [
                {"cid": r[0], "name": r[1], "type": r[2], "notnull": r[3], "default": r[4], "pk": r[5]}
                for r in conn.execute('PRAGMA table_info("%s")' % name)
            ]
            indexes = []
            for idx in conn.execute('PRAGMA index_list("%s")' % name):
                idx_name = idx[1]
                idx_cols = [r[2] for r in conn.execute('PRAGMA index_info("%s")' % idx_name)]
                indexes.append({"name": idx_name, "unique": idx[2], "columns": idx_cols})
            try:
                rows = conn.execute('SELECT COUNT(*) FROM "%s"' % name).fetchone()[0]
            except sqlite3.Error:
                rows = None
            tables[name] = {
                "type": obj_type,
                "sql": sql,
                "columns": cols,
                "indexes": indexes,
                "row_count": rows,
            }
        index_count = conn.execute("SELECT COUNT(*) FROM sqlite_master WHERE type='index'").fetchone()[0]
        return {
            "file": path.name,
            "size_bytes": path.stat().st_size,
            "table_count": len(tables),
            "index_count": index_count,
            "tables": tables,
        }
    finally:
        conn.close()


def take_snapshot(db_dir: Path) -> dict:
    if not db_dir.is_dir():
        raise SystemExit("数据库目录不存在: %s" % db_dir)
    dbs = {}
    for p in sorted(db_dir.rglob("*.db")):
        try:
            dbs[str(p.relative_to(db_dir)).replace("\\", "/")] = snapshot_db(p)
        except sqlite3.Error as e:
            dbs[str(p.relative_to(db_dir)).replace("\\", "/")] = {"error": str(e)}
    return {
        "captured_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        "db_dir": str(db_dir),
        "db_count": len(dbs),
        "databases": dbs,
    }


def diff_snapshots(old: dict, new: dict) -> list:
    changes = []
    old_dbs = old.get("databases", {})
    new_dbs = new.get("databases", {})
    for rel in sorted(set(old_dbs) | set(new_dbs)):
        a = old_dbs.get(rel)
        b = new_dbs.get(rel)
        if a is None:
            changes.append("[新增库] %s" % rel)
            continue
        if b is None:
            changes.append("[删除库] %s" % rel)
            continue
        if "error" in b or "error" in a:
            changes.append("[异常] %s: old=%s new=%s" % (rel, a.get("error"), b.get("error")))
            continue
        ta, tb = a.get("tables", {}), b.get("tables", {})
        for t in sorted(set(ta) | set(tb)):
            path = "%s :: %s" % (rel, t)
            if t not in ta:
                changes.append("[新增表] %s (%d 列)" % (path, len(tb[t]["columns"])))
                continue
            if t not in tb:
                changes.append("[删除表] %s" % path)
                continue
            ca = {c["name"]: c for c in ta[t]["columns"]}
            cb = {c["name"]: c for c in tb[t]["columns"]}
            for c in sorted(set(ca) ^ set(cb)):
                verb = "新增列" if c in cb else "删除列"
                changes.append("[%s] %s.%s" % (verb, path, c))
            for c in sorted(set(ca) & set(cb)):
                if ca[c]["type"] != cb[c]["type"] or ca[c]["pk"] != cb[c]["pk"]:
                    changes.append("[列类型/主键变化] %s.%s: %s -> %s" % (
                        path, c, ca[c]["type"], cb[c]["type"]))
            if ta[t]["sql"] != tb[t]["sql"]:
                changes.append("[建表SQL变化] %s" % path)
            if ta[t]["row_count"] is not None and tb[t]["row_count"] is not None:
                delta = tb[t]["row_count"] - ta[t]["row_count"]
                if delta != 0:
                    changes.append("[行数变化] %s: %d -> %d (%+d)" % (
                        path, ta[t]["row_count"], tb[t]["row_count"], delta))
    return changes


def main():
    ap = argparse.ArgumentParser(description="企业微信解密库 schema 快照与对比")
    ap.add_argument("--db-dir", default=str(DEFAULT_DB_DIR), help="解密库目录")
    ap.add_argument("--save", help="保存快照到指定 JSON 文件")
    ap.add_argument("--compare", help="与指定基线 JSON 对比，输出结构变化")
    args = ap.parse_args()

    current = take_snapshot(Path(args.db_dir))
    if args.save:
        out = Path(args.save)
        if not out.is_absolute():
            out = BASE / out
        out.write_text(json.dumps(current, ensure_ascii=False, indent=2), encoding="utf-8")
        print("已保存快照: %s (%d 个库)" % (out, current["db_count"]))
    if args.compare:
        base = Path(args.compare)
        if not base.is_absolute():
            base = BASE / base
        if not base.is_file():
            raise SystemExit("基线文件不存在: %s" % base)
        old = json.loads(base.read_text(encoding="utf-8"))
        changes = diff_snapshots(old, current)
        print("对比基线: %s (采集于 %s)" % (base, old.get("captured_at")))
        print("当前快照: %s" % current["captured_at"])
        print("结构变化 %d 项：" % len(changes))
        for c in changes:
            print("  " + c)
    if not args.save and not args.compare:
        print("采集时间: %s, 共 %d 个库" % (current["captured_at"], current["db_count"]))
        for rel, info in current["databases"].items():
            print("  %-28s %2d 表, %3d 索引, %8d 字节" % (
                rel, info.get("table_count", 0), info.get("index_count", 0), info.get("size_bytes", 0)))
        print("提示: 用 --save 保存基线，用 --compare 对比升级前后差异。")


if __name__ == "__main__":
    main()
