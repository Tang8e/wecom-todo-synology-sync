# -*- coding: utf-8 -*-
"""服务端 SQLite 持久化层（完全关系化，零第三方依赖）。

设计要点：
- 单文件 server/data/todo.db，WAL 模式 + 事务，跨进程/跨线程安全；
- 全部字段存为真实关系列，不使用 JSON 文本列：
  raw_messages / todos / meta / done_overrides / suppressed_marks /
  deepseek_sent / clients / seen_by_base_date，均带主键与查询索引；
- 保持 store.py 原有 load_raw / load_todos / load_state / atomic_write_json 接口与
  内存结构完全不变，业务函数无需改动；
- 首次启动可把旧版 JSON 文件导入关系表，原文件重命名为 *.json.bak 备份；
- 非 Windows 平台收紧数据库文件权限为 0600；提供 backup_to() 一致性备份。
"""
import contextlib
import json
import os
import sqlite3
import threading
from pathlib import Path

from . import config as cfg

DB_FILE = cfg.DATA_DIR / "todo.db"
LOCK_FILE = cfg.DATA_DIR / ".todo.lock"
RAW_FILE = cfg.DATA_DIR / "raw_messages.json"
TODOS_FILE = cfg.DATA_DIR / "todos.json"
STATE_FILE = cfg.DATA_DIR / "state.json"

RAW_COLS = (
    "mark", "seq", "content_mark", "id", "client_id", "channel", "channel_class",
    "session", "sender", "content", "time", "date", "triaged", "sent_to_deepseek",
    "sent_at", "received_at",
)
TODO_COLS = (
    "mark", "id", "seq", "content_mark", "source_msg_id", "text", "source",
    "time", "date", "due_time", "done", "deleted", "deleted_at", "pre_delete_done",
    "origin", "client_id", "updated_at",
)


class _CompositeLock:
    """线程可重入 + 跨进程文件锁，保证「读—改—写」整段原子。"""

    def __init__(self, path: Path):
        self.path = path
        self._thread = threading.RLock()
        self._depth = 0
        self._fh = None

    def __enter__(self):
        self._thread.__enter__()
        if self._depth == 0:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            self._fh = open(self.path, "a+b")
            try:
                if os.name == "nt":
                    import msvcrt
                    self._fh.seek(0)
                    msvcrt.locking(self._fh.fileno(), msvcrt.LK_LOCK, 1)
                else:
                    import fcntl
                    fcntl.flock(self._fh.fileno(), fcntl.LOCK_EX)
            except Exception:
                self._fh.close()
                self._fh = None
                self._thread.__exit__(None, None, None)
                raise
        self._depth += 1
        return self

    def __exit__(self, exc_type, exc, tb):
        self._depth -= 1
        if self._depth == 0 and self._fh is not None:
            try:
                if os.name == "nt":
                    import msvcrt
                    self._fh.seek(0)
                    msvcrt.locking(self._fh.fileno(), msvcrt.LK_UNLCK, 1)
                else:
                    import fcntl
                    fcntl.flock(self._fh.fileno(), fcntl.LOCK_UN)
            finally:
                self._fh.close()
                self._fh = None
        return self._thread.__exit__(exc_type, exc, tb)


_LOCK = _CompositeLock(LOCK_FILE)
_schema_ready = False


def _tighten_permissions() -> None:
    if os.name == "nt":
        return
    for suffix in ("", "-wal", "-shm"):
        p = Path(str(DB_FILE) + suffix)
        try:
            if p.exists():
                os.chmod(p, 0o600)
        except OSError:
            pass


@contextlib.contextmanager
def db_conn():
    global _schema_ready
    cfg.DATA_DIR.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(DB_FILE), timeout=15.0, isolation_level=None)
    conn.row_factory = sqlite3.Row
    try:
        conn.execute("PRAGMA busy_timeout=15000")
        conn.execute("PRAGMA synchronous=NORMAL")
        if not _schema_ready:
            _create_schema(conn)
            _schema_ready = True
        yield conn
        _tighten_permissions()
    finally:
        conn.close()


def _create_schema(conn) -> None:
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("""CREATE TABLE IF NOT EXISTS raw_messages (
        mark TEXT PRIMARY KEY, seq INTEGER NOT NULL DEFAULT 0,
        content_mark TEXT NOT NULL DEFAULT '', id TEXT NOT NULL DEFAULT '',
        client_id TEXT NOT NULL DEFAULT '', channel TEXT NOT NULL DEFAULT '',
        channel_class TEXT NOT NULL DEFAULT '', session TEXT NOT NULL DEFAULT '',
        sender TEXT NOT NULL DEFAULT '', content TEXT NOT NULL DEFAULT '',
        time TEXT NOT NULL DEFAULT '', date TEXT NOT NULL DEFAULT '',
        triaged INTEGER NOT NULL DEFAULT 0, sent_to_deepseek INTEGER NOT NULL DEFAULT 0,
        sent_at TEXT NOT NULL DEFAULT '', received_at TEXT NOT NULL DEFAULT ''
    )""")
    conn.execute("CREATE INDEX IF NOT EXISTS idx_raw_seq ON raw_messages(seq)")
    conn.execute("CREATE INDEX IF NOT EXISTS idx_raw_cm ON raw_messages(content_mark)")
    conn.execute("CREATE INDEX IF NOT EXISTS idx_raw_pending ON raw_messages(triaged, sent_to_deepseek, seq)")

    conn.execute("""CREATE TABLE IF NOT EXISTS todos (
        mark TEXT PRIMARY KEY, id TEXT NOT NULL DEFAULT '', seq INTEGER NOT NULL DEFAULT 0,
        content_mark TEXT NOT NULL DEFAULT '', source_msg_id TEXT NOT NULL DEFAULT '',
        text TEXT NOT NULL DEFAULT '', source TEXT NOT NULL DEFAULT '',
        time TEXT NOT NULL DEFAULT '', date TEXT NOT NULL DEFAULT '',
        due_time TEXT NOT NULL DEFAULT '', done INTEGER NOT NULL DEFAULT 0,
        deleted INTEGER NOT NULL DEFAULT 0, deleted_at TEXT NOT NULL DEFAULT '',
        pre_delete_done INTEGER NOT NULL DEFAULT -1, origin TEXT NOT NULL DEFAULT '',
        client_id TEXT NOT NULL DEFAULT '', updated_at TEXT NOT NULL DEFAULT ''
    )""")
    conn.execute("CREATE INDEX IF NOT EXISTS idx_todos_seq ON todos(seq)")
    conn.execute("CREATE INDEX IF NOT EXISTS idx_todos_state ON todos(done, deleted, due_time, time)")
    conn.execute("CREATE INDEX IF NOT EXISTS idx_todos_date ON todos(date)")
    conn.execute("CREATE INDEX IF NOT EXISTS idx_todos_date_seq ON todos(date, seq)")

    conn.execute("CREATE TABLE IF NOT EXISTS meta (k TEXT PRIMARY KEY, v TEXT NOT NULL)")
    conn.execute("""CREATE TABLE IF NOT EXISTS done_overrides (
        mark TEXT PRIMARY KEY, done INTEGER NOT NULL DEFAULT 0, has_done INTEGER NOT NULL DEFAULT 0,
        deleted INTEGER NOT NULL DEFAULT 0, has_deleted INTEGER NOT NULL DEFAULT 0,
        text TEXT NOT NULL DEFAULT '', due_time TEXT NOT NULL DEFAULT '',
        date TEXT NOT NULL DEFAULT '', ts REAL NOT NULL DEFAULT 0,
        client_id TEXT NOT NULL DEFAULT '', seq INTEGER NOT NULL DEFAULT 0,
        state_changed_at REAL NOT NULL DEFAULT 0, deleted_at TEXT NOT NULL DEFAULT ''
    )""")
    conn.execute("CREATE INDEX IF NOT EXISTS idx_ov_ts ON done_overrides(ts)")
    conn.execute("""CREATE TABLE IF NOT EXISTS suppressed_marks (
        mark TEXT PRIMARY KEY, deleted INTEGER NOT NULL DEFAULT 0,
        text TEXT NOT NULL DEFAULT '', due_time TEXT NOT NULL DEFAULT '',
        content_mark TEXT NOT NULL DEFAULT '', date TEXT NOT NULL DEFAULT '',
        ts REAL NOT NULL DEFAULT 0
    )""")
    conn.execute("CREATE INDEX IF NOT EXISTS idx_sup_ts ON suppressed_marks(ts)")
    conn.execute("CREATE INDEX IF NOT EXISTS idx_sup_cm ON suppressed_marks(content_mark)")
    conn.execute("CREATE TABLE IF NOT EXISTS deepseek_sent (mark TEXT PRIMARY KEY, cm TEXT NOT NULL DEFAULT '', ts REAL NOT NULL DEFAULT 0)")
    conn.execute("CREATE INDEX IF NOT EXISTS idx_sent_cm ON deepseek_sent(cm)")
    conn.execute("CREATE TABLE IF NOT EXISTS clients (client_id TEXT PRIMARY KEY, last_seen TEXT NOT NULL DEFAULT '', last_sync_seq INTEGER NOT NULL DEFAULT 0)")
    conn.execute("CREATE TABLE IF NOT EXISTS seen_by_base_date (base_date TEXT PRIMARY KEY, seq INTEGER NOT NULL DEFAULT 0)")
    # 兼容旧库：为 done_overrides 补 seq / state_changed_at / deleted_at 列
    for ddl in (
        "ALTER TABLE done_overrides ADD COLUMN seq INTEGER NOT NULL DEFAULT 0",
        "ALTER TABLE done_overrides ADD COLUMN state_changed_at REAL NOT NULL DEFAULT 0",
        "ALTER TABLE done_overrides ADD COLUMN deleted_at TEXT NOT NULL DEFAULT ''",
    ):
        try:
            conn.execute(ddl)
        except sqlite3.OperationalError:
            pass


def init_db() -> None:
    global _schema_ready
    with _LOCK:
        with db_conn() as conn:
            _create_schema(conn)
            _schema_ready = True
        _tighten_permissions()


def read_json(path: Path, default=None):
    try:
        return json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return default


def _row_to_raw(row) -> dict:
    d = dict(row)
    return {
        "mark": d["mark"], "content_mark": d["content_mark"], "id": d["id"],
        "client_id": d["client_id"], "channel": d["channel"],
        "channel_class": d["channel_class"], "session": d["session"],
        "sender": d["sender"], "content": d["content"], "time": d["time"],
        "date": d["date"], "triaged": bool(d["triaged"]),
        "sent_to_deepseek": bool(d["sent_to_deepseek"]),
        "sent_at": d["sent_at"], "received_at": d["received_at"], "seq": d["seq"],
    }


def _row_to_todo(row) -> dict:
    d = dict(row)
    out = {
        "id": d["id"], "mark": d["mark"], "seq": d["seq"],
        "content_mark": d["content_mark"], "source_msg_id": d["source_msg_id"],
        "text": d["text"], "source": d["source"], "time": d["time"],
        "date": d["date"], "due_time": d["due_time"], "done": bool(d["done"]),
        "deleted": bool(d["deleted"]), "deleted_at": d["deleted_at"],
        "origin": d["origin"], "client_id": d["client_id"], "updated_at": d["updated_at"],
    }
    if d["pre_delete_done"] >= 0:
        out["pre_delete_done"] = bool(d["pre_delete_done"])
    return out


def load_raw() -> dict:
    with db_conn() as conn:
        rows = conn.execute("SELECT * FROM raw_messages ORDER BY seq, mark").fetchall()
    return {"records": {r["mark"]: _row_to_raw(r) for r in rows}}


def load_todos() -> dict:
    with db_conn() as conn:
        rows = conn.execute("SELECT * FROM todos ORDER BY rowid").fetchall()
    return {"items": [_row_to_todo(r) for r in rows]}


def query_todos(base_date: str = "", since_seq: int = 0) -> list:
    """按基准日与分发游标直接做 SQL 条件查询，避免全表加载。"""
    conds, params = [], []
    if base_date:
        conds.append("date >= ?")
        params.append(base_date)
    if since_seq > 0:
        conds.append("seq > ?")
        params.append(int(since_seq))
    where = ("WHERE " + " AND ".join(conds)) if conds else ""
    with db_conn() as conn:
        rows = conn.execute("SELECT * FROM todos %s ORDER BY rowid" % where, params).fetchall()
    return [_row_to_todo(r) for r in rows]


def query_max_todo_seq() -> int:
    with db_conn() as conn:
        row = conn.execute("SELECT MAX(seq) FROM todos").fetchone()
    return int(row[0] or 0)


def query_todo_marks(base_date: str = "") -> set:
    """仅取符合条件的待办 mark 集合（供账本过滤），不读完整记录。"""
    with db_conn() as conn:
        if base_date:
            rows = conn.execute("SELECT mark FROM todos WHERE date >= ?", (base_date,)).fetchall()
        else:
            rows = conn.execute("SELECT mark FROM todos").fetchall()
    return {r["mark"] for r in rows}


def load_state() -> dict:
    with db_conn() as conn:
        meta = {r["k"]: r["v"] for r in conn.execute("SELECT k, v FROM meta")}
        ov = {}
        for r in conn.execute("SELECT * FROM done_overrides"):
            entry = {"date": r["date"], "ts": r["ts"], "seq": r["seq"],
                     "client_id": r["client_id"],
                     "state_changed_at": r["state_changed_at"]}
            if r["deleted_at"]:
                entry["deleted_at"] = r["deleted_at"]
            if r["text"]:
                entry["text"] = r["text"]
            if r["due_time"]:
                entry["due_time"] = r["due_time"]
            if r["has_done"]:
                entry["done"] = bool(r["done"])
            if r["has_deleted"]:
                entry["deleted"] = bool(r["deleted"])
            ov[r["mark"]] = entry
        sup = {r["mark"]: {
            "deleted": bool(r["deleted"]), "text": r["text"], "due_time": r["due_time"],
            "content_mark": r["content_mark"], "date": r["date"], "ts": r["ts"],
        } for r in conn.execute("SELECT * FROM suppressed_marks")}
        sent = {r["mark"]: {"ts": r["ts"], "cm": r["cm"]}
                for r in conn.execute("SELECT * FROM deepseek_sent")}
        clients = {r["client_id"]: {"last_seen": r["last_seen"], "last_sync_seq": r["last_sync_seq"]}
                   for r in conn.execute("SELECT * FROM clients")}
        seen = {r["base_date"]: r["seq"] for r in conn.execute("SELECT * FROM seen_by_base_date")}
    def _int(k, d=0):
        try: return int(meta.get(k, d))
        except (TypeError, ValueError): return d
    return {
        "seq": _int("seq"), "seen_seq": _int("seen_seq"),
        "calls": _int("calls"), "errors": _int("errors"),
        "last_triage": meta.get("last_triage", ""),
        "last_error": meta.get("last_error", ""),
        "done_overrides": ov, "suppressed_marks": sup,
        "deepseek_sent": sent, "clients": clients, "seen_by_base_date": seen,
    }


def _int(v, d=0):
    try: return int(v or d)
    except (TypeError, ValueError): return d


def _float(v, d=0.0):
    try: return float(v or d)
    except (TypeError, ValueError): return d


def atomic_write_json(path: Path, data) -> None:
    """按原 JSON 路径把内存结构全量拆写为关系表（单事务原子替换）。"""
    path = Path(path)
    if path == RAW_FILE:
        records = data.get("records", {}) if isinstance(data, dict) else {}
        rows = []
        for mark, rec in records.items():
            if not isinstance(rec, dict):
                continue
            rows.append((
                str(mark), _int(rec.get("seq")), str(rec.get("content_mark") or ""),
                str(rec.get("id") or ""), str(rec.get("client_id") or ""),
                str(rec.get("channel") or ""), str(rec.get("channel_class") or ""),
                str(rec.get("session") or ""), str(rec.get("sender") or ""),
                str(rec.get("content") or ""), str(rec.get("time") or ""),
                str(rec.get("date") or "")[:10],
                1 if rec.get("triaged") else 0,
                1 if rec.get("sent_to_deepseek") else 0,
                str(rec.get("sent_at") or ""), str(rec.get("received_at") or ""),
            ))
        with db_conn() as conn:
            conn.execute("BEGIN IMMEDIATE")
            conn.execute("DELETE FROM raw_messages")
            if rows:
                conn.executemany(
                    "INSERT INTO raw_messages(%s) VALUES(%s)" % (
                        ",".join(RAW_COLS), ",".join("?" for _ in RAW_COLS)), rows)
            conn.execute("COMMIT")
    elif path == TODOS_FILE:
        items = data.get("items", []) if isinstance(data, dict) else []
        rows = []
        for item in items:
            if not isinstance(item, dict):
                continue
            pdd = item.get("pre_delete_done")
            rows.append((
                str(item.get("mark") or ""), str(item.get("id") or ""),
                _int(item.get("seq")), str(item.get("content_mark") or ""),
                str(item.get("source_msg_id") or ""), str(item.get("text") or ""),
                str(item.get("source") or ""), str(item.get("time") or ""),
                str(item.get("date") or ""), str(item.get("due_time") or ""),
                1 if item.get("done") else 0, 1 if item.get("deleted") else 0,
                str(item.get("deleted_at") or ""),
                -1 if pdd is None else (1 if pdd else 0),
                str(item.get("origin") or ""), str(item.get("client_id") or ""),
                str(item.get("updated_at") or ""),
            ))
        with db_conn() as conn:
            conn.execute("BEGIN IMMEDIATE")
            conn.execute("DELETE FROM todos")
            if rows:
                conn.executemany(
                    "INSERT INTO todos(%s) VALUES(%s)" % (
                        ",".join(TODO_COLS), ",".join("?" for _ in TODO_COLS)), rows)
            conn.execute("COMMIT")
    elif path == STATE_FILE:
        with db_conn() as conn:
            conn.execute("BEGIN IMMEDIATE")
            for t in ("meta", "done_overrides", "suppressed_marks", "deepseek_sent",
                      "clients", "seen_by_base_date"):
                conn.execute("DELETE FROM " + t)
            scalars = {k: v for k, v in (data.items() if isinstance(data, dict) else [])
                       if k not in ("done_overrides", "suppressed_marks", "deepseek_sent",
                                    "clients", "seen_by_base_date")}
            conn.executemany("INSERT INTO meta(k,v) VALUES(?,?)",
                             [(str(k), str(v)) for k, v in scalars.items()])
            ov = data.get("done_overrides") or {}
            conn.executemany(
                "INSERT INTO done_overrides(mark,done,has_done,deleted,has_deleted,text,due_time,date,ts,client_id,seq,state_changed_at,deleted_at)"
                " VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)",
                [(str(m), 1 if (v or {}).get("done") else 0,
                  1 if "done" in (v or {}) else 0,
                  1 if (v or {}).get("deleted") else 0,
                  1 if "deleted" in (v or {}) else 0,
                  str((v or {}).get("text") or ""), str((v or {}).get("due_time") or ""),
                  str((v or {}).get("date") or ""), _float((v or {}).get("ts")),
                  str((v or {}).get("client_id") or ""), _int((v or {}).get("seq")),
                  _float((v or {}).get("state_changed_at")),
                  str((v or {}).get("deleted_at") or "")) for m, v in ov.items()])
            sup = data.get("suppressed_marks") or {}
            conn.executemany(
                "INSERT INTO suppressed_marks(mark,deleted,text,due_time,content_mark,date,ts)"
                " VALUES(?,?,?,?,?,?,?)",
                [(str(m), 1 if (v or {}).get("deleted") else 0,
                  str((v or {}).get("text") or ""), str((v or {}).get("due_time") or ""),
                  str((v or {}).get("content_mark") or ""), str((v or {}).get("date") or ""),
                  _float((v or {}).get("ts"))) for m, v in sup.items()])
            sent = data.get("deepseek_sent") or {}
            conn.executemany("INSERT INTO deepseek_sent(mark,cm,ts) VALUES(?,?,?)",
                             [(str(m), str((v or {}).get("cm") or ""),
                               _float((v or {}).get("ts"))) for m, v in sent.items()])
            clients = data.get("clients") or {}
            conn.executemany("INSERT INTO clients(client_id,last_seen,last_sync_seq) VALUES(?,?,?)",
                             [(str(m), str((v or {}).get("last_seen") or ""),
                               _int((v or {}).get("last_sync_seq"))) for m, v in clients.items()])
            seen = data.get("seen_by_base_date") or {}
            conn.executemany("INSERT INTO seen_by_base_date(base_date,seq) VALUES(?,?)",
                             [(str(k), _int(v)) for k, v in seen.items()])
            conn.execute("COMMIT")
    else:
        raise ValueError("不支持的持久化路径: %s" % path)


def migrate_if_needed() -> dict:
    """首次启动导入旧 JSON 数据；成功后把原文件改名为 *.json.bak 备份。"""
    init_db()
    with db_conn() as conn:
        has_data = any(
            conn.execute("SELECT 1 FROM %s LIMIT 1" % t).fetchone()
            for t in ("meta", "raw_messages", "todos")
        )
    if has_data:
        return {"migrated": False, "files": []}
    legacy = [(RAW_FILE, "raw"), (TODOS_FILE, "todos"), (STATE_FILE, "state")]
    present = [(p, k) for p, k in legacy if p.exists()]
    if not present:
        return {"migrated": False, "files": []}
    with _LOCK:
        with db_conn() as conn:
            if any(conn.execute("SELECT 1 FROM %s LIMIT 1" % t).fetchone()
                   for t in ("meta", "raw_messages", "todos")):
                return {"migrated": False, "files": []}
        counts = {}
        for path, kind in present:
            data = read_json(path, None)
            if data is None:
                continue
            atomic_write_json(path, data)
            counts[kind] = (len(data.get("records", {})) if kind == "raw"
                            else len(data.get("items", [])) if kind == "todos"
                            else len(data))
        for path, _ in present:
            bak = path.with_name(path.name + ".bak")
            try:
                path.rename(bak)
            except OSError:
                pass
        return {"migrated": True, "counts": counts,
                "files": [p.name + ".bak" for p, _ in present]}


def backup_to(dest: Path) -> None:
    dest = Path(dest)
    dest.parent.mkdir(parents=True, exist_ok=True)
    with _LOCK:
        with db_conn() as conn:
            conn.execute("VACUUM INTO ?", (str(dest),))


def stats() -> dict:
    with db_conn() as conn:
        raw_total = conn.execute("SELECT COUNT(*) FROM raw_messages").fetchone()[0]
        raw_pending = conn.execute(
            "SELECT COUNT(*) FROM raw_messages WHERE triaged=0 AND sent_to_deepseek=0").fetchone()[0]
        todos_total = conn.execute("SELECT COUNT(*) FROM todos").fetchone()[0]
    return {"raw_total": raw_total, "raw_pending": raw_pending, "todos_total": todos_total}
