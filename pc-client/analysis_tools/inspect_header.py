# -*- coding: utf-8 -*-
"""诊断企业微信加密数据库的文件头与密钥校验（只读，仅打印结构信息）。

用法：
    py -3 inspect_header.py                     # 检查当前活跃账号的 Data 目录
    py -3 inspect_header.py --db-dir <目录>      # 指定加密数据库目录

判断依据：
  - 明文 SQLite: 前 16 字节为 "SQLite format 3\\0"
  - wxSQLite3 AES-128: 第 16..23 字节保留明文头片段，且 page1 可用 raw key 校验
"""
import argparse
import json
import os
import sys
from pathlib import Path

BASE = Path(__file__).resolve().parent
APP = BASE.parent
sys.path.insert(0, str(APP / "tools"))

try:
    from wxwork_crypto import (
        PAGE_SZ, SQLITE_HDR, has_wxsqlite3_plain_header_fragment,
        is_plain_sqlite_page, is_wxsqlite3_aes128_page1, verify_wxsqlite3_aes128_key,
    )
except ImportError as e:
    raise SystemExit("无法导入 tools\\wxwork_crypto.py: %s" % e)


def load_keys(keys_file: Path) -> dict:
    if not keys_file.is_file():
        return {}
    data = json.loads(keys_file.read_text(encoding="utf-8"))
    out = {}
    if isinstance(data, dict):
        for k, v in data.items():
            if isinstance(v, str) and len(v.strip()) == 32:
                try:
                    out[k] = bytes.fromhex(v.strip())
                except ValueError:
                    pass
            elif isinstance(v, dict):
                # wxwork_keys.json 格式: {"message.db": {"enc_key": "<32 hex>", "salt": "...", ...}}
                for candidate in (v.get("enc_key"), v.get("key"), v.get("raw_key")):
                    if isinstance(candidate, str) and len(candidate.strip()) == 32:
                        try:
                            out[k] = bytes.fromhex(candidate.strip())
                            break
                        except ValueError:
                            pass
    return out


def main():
    ap = argparse.ArgumentParser(description="检查企业微信加密数据库文件头")
    ap.add_argument("--db-dir", default="", help="加密数据库目录（默认读 tools\\config.json）")
    ap.add_argument("--keys", default=str(APP / "data" / "wxwork_keys.json"), help="密钥文件")
    args = ap.parse_args()

    db_dir = Path(args.db_dir) if args.db_dir else None
    if db_dir is None:
        cfg = json.loads((APP / "tools" / "config.json").read_text(encoding="utf-8"))
        db_dir = Path(cfg.get("wxwork_db_dir", ""))
    if not db_dir.is_dir():
        raise SystemExit("数据库目录不存在: %s" % db_dir)

    keys = load_keys(Path(args.keys))
    print("DB dir: %s" % db_dir)
    print("Keys loaded: %d" % len(keys))
    print("-" * 78)
    counts = {"plain": 0, "wxsqlite3": 0, "unknown": 0, "key_ok": 0}
    for p in sorted(db_dir.rglob("*.db")):
        with open(p, "rb") as f:
            page1 = f.read(PAGE_SZ)
        rel = str(p.relative_to(db_dir))
        if len(page1) < PAGE_SZ:
            kind = "too_small"
            counts["unknown"] += 1
        elif is_plain_sqlite_page(page1):
            kind = "plain_sqlite"
            counts["plain"] += 1
        elif is_wxsqlite3_aes128_page1(page1):
            kind = "wxsqlite3_aes128_header"
            counts["wxsqlite3"] += 1
        elif has_wxsqlite3_plain_header_fragment(page1):
            kind = "wxsqlite3_header_fragment"
            counts["wxsqlite3"] += 1
        else:
            kind = "UNKNOWN (加密方式可能已变化)"
            counts["unknown"] += 1
        key_status = ""
        raw = keys.get(p.name)
        if raw and kind != "plain_sqlite":
            key_status = "KEY_OK" if verify_wxsqlite3_aes128_key(raw, page1) else "KEY_MISMATCH"
            if key_status == "KEY_OK":
                counts["key_ok"] += 1
        print("%-28s %-34s %s" % (rel, kind, key_status))
    print("-" * 78)
    print("汇总: 明文=%d, wxSQLite3特征=%d, 未知=%d, 密钥校验通过=%d" % (
        counts["plain"], counts["wxsqlite3"], counts["unknown"], counts["key_ok"]))


if __name__ == "__main__":
    main()
