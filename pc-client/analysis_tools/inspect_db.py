# -*- coding: utf-8 -*-
"""查看解密后单个数据库的表结构、行数及消息类型分布（不打印消息正文）。

用法：
    py -3 inspect_db.py message.db
    py -3 inspect_db.py message.db --sample content_type
"""
import argparse
import sqlite3
import sys
from pathlib import Path

BASE = Path(__file__).resolve().parent
DEFAULT_DIR = BASE.parent / "data" / "wxwork_decrypted"


def find_db(name: str):
    p = Path(name)
    if p.is_file():
        return p
    candidates = sorted(DEFAULT_DIR.rglob(name if name.endswith(".db") else name + ".db"))
    if not candidates:
        raise SystemExit("找不到数据库: %s (搜索目录 %s)" % (name, DEFAULT_DIR))
    return candidates[0]


def main():
    ap = argparse.ArgumentParser(description="查看解密库结构与消息类型分布")
    ap.add_argument("db", help="数据库文件名或完整路径，如 message.db")
    ap.add_argument("--sample", default="", help="统计某列取值分布（如 content_type），不输出正文")
    args = ap.parse_args()

    path = find_db(args.db)
    conn = sqlite3.connect("file:" + path.as_posix() + "?mode=ro", uri=True)
    try:
        print("DB: %s" % path)
        for name, sql in conn.execute(
            "SELECT name, sql FROM sqlite_master WHERE type='table' ORDER BY name"
        ):
            cols = [r[1] for r in conn.execute('PRAGMA table_info("%s")' % name)]
            try:
                rows = conn.execute('SELECT COUNT(*) FROM "%s"' % name).fetchone()[0]
            except sqlite3.Error:
                rows = -1
            print("\n[%s]  %d 行, %d 列" % (name, rows, len(cols)))
            print("  列: " + ", ".join(cols))
            if args.sample and args.sample in cols and rows > 0:
                print("  %s 分布:" % args.sample)
                for val, cnt in conn.execute(
                    'SELECT "%s", COUNT(*) FROM "%s" GROUP BY "%s" ORDER BY COUNT(*) DESC LIMIT 20'
                    % (args.sample, name, args.sample)
                ):
                    print("    %s -> %d" % (val, cnt))
    finally:
        conn.close()


if __name__ == "__main__":
    main()
