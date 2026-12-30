# -*- coding: utf-8 -*-
"""电脑端 SQLite 持久化层（完全关系化，零第三方依赖）。

单文件 state/client.db：全部字段存储为真实关系列，不使用 JSON 文本列。
表：todos / inbox_messages / inbox_meta / outbox_messages /
    scalar_map / str_list / bool_map / entry_map。
保持各模块原有 read_json / write_json / atomic_write_json 接口与路径参数不变，
业务代码无需重写；WAL + 事务 + 跨进程文件锁保证多进程并发安全。
"""
import contextlib
import json
import os
import sqlite3
import threading
from pathlib import Path

BASE = Path(__file__).resolve().parent
STATE = BASE / "state"
DB_FILE = STATE / "client.db"
LOCK_FILE = STATE / ".client.lock"
TODOS_FILE = STATE / "todos.json"

_KNOWN_JSON = (
    "todos.json", "inbox.json", "outbox.json", "manual_outbox.json", "mode.json",
    ".known_marks.json", ".last_done.json", ".local_done.json", ".local_updates.json",
    ".suppressed_marks.json", ".deepseek_sent.json", ".sync_cursor.json",
    ".sync_state.json", ".wechat_sync_state.json", "api_triage_state.json",
    ".self_markers.json", ".light_check.json", ".decrypt_state.json",
    ".export_state.json", ".export_changed.json", "usage_stats.json",
)
_TODO_COLS = (
    "mark", "id", "seq", "content_mark", "source_msg_id", "text", "source",
    "time", "date", "due_time", "done", "deleted", "deleted_at", "pre_delete_done",
    "origin", "client_id", "updated_at", "state_changed_at",
)
_MSG_COLS = (
    "id", "mark", "content_mark", "channel", "channel_class", "session", "sender",
    "content", "text", "time", "date", "source", "source_msg_id",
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
_migrated = False
_schema_ready = False


def _ensure_migrated() -> None:
    global _migrated
    if _migrated:
        return
    migrate_if_needed()
    _migrated = True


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
    STATE.mkdir(parents=True, exist_ok=True)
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
    conn.execute("""CREATE TABLE IF NOT EXISTS todos (
        mark TEXT PRIMARY KEY, id TEXT NOT NULL DEFAULT '', seq INTEGER NOT NULL DEFAULT 0,
        content_mark TEXT NOT NULL DEFAULT '', source_msg_id TEXT NOT NULL DEFAULT '',
        text TEXT NOT NULL DEFAULT '', source TEXT NOT NULL DEFAULT '',
        time TEXT NOT NULL DEFAULT '', date TEXT NOT NULL DEFAULT '',
        due_time TEXT NOT NULL DEFAULT '', done INTEGER NOT NULL DEFAULT 0,
        deleted INTEGER NOT NULL DEFAULT 0, deleted_at TEXT NOT NULL DEFAULT '',
        pre_delete_done INTEGER NOT NULL DEFAULT -1, origin TEXT NOT NULL DEFAULT '',
        client_id TEXT NOT NULL DEFAULT '', updated_at TEXT NOT NULL DEFAULT '',
        state_changed_at REAL NOT NULL DEFAULT 0
    )""")
    try:
        conn.execute("ALTER TABLE todos ADD COLUMN state_changed_at REAL NOT NULL DEFAULT 0")
    except sqlite3.OperationalError:
        pass
    conn.execute("CREATE INDEX IF NOT EXISTS idx_todos_seq ON todos(seq)")
    conn.execute("CREATE INDEX IF NOT EXISTS idx_todos_state ON todos(done, deleted, due_time, time)")
    conn.execute("""CREATE TABLE IF NOT EXISTS inbox_messages (
        seq INTEGER PRIMARY KEY AUTOINCREMENT, id TEXT NOT NULL DEFAULT '',
        mark TEXT NOT NULL DEFAULT '', content_mark TEXT NOT NULL DEFAULT '',
        channel TEXT NOT NULL DEFAULT '', channel_class TEXT NOT NULL DEFAULT '',
        session TEXT NOT NULL DEFAULT '', sender TEXT NOT NULL DEFAULT '',
        content TEXT NOT NULL DEFAULT '', text TEXT NOT NULL DEFAULT '',
        time TEXT NOT NULL DEFAULT '', date TEXT NOT NULL DEFAULT '',
        source TEXT NOT NULL DEFAULT '', source_msg_id TEXT NOT NULL DEFAULT ''
    )""")
    conn.execute("CREATE INDEX IF NOT EXISTS idx_inbox_id ON inbox_messages(id)")
    conn.execute("CREATE TABLE IF NOT EXISTS inbox_meta (k TEXT PRIMARY KEY, v TEXT NOT NULL)")
    conn.execute("""CREATE TABLE IF NOT EXISTS outbox_messages (
        list_name TEXT NOT NULL, seq INTEGER NOT NULL, id TEXT NOT NULL DEFAULT '',
        mark TEXT NOT NULL DEFAULT '', content_mark TEXT NOT NULL DEFAULT '',
        channel TEXT NOT NULL DEFAULT '', channel_class TEXT NOT NULL DEFAULT '',
        session TEXT NOT NULL DEFAULT '', sender TEXT NOT NULL DEFAULT '',
        content TEXT NOT NULL DEFAULT '', text TEXT NOT NULL DEFAULT '',
        time TEXT NOT NULL DEFAULT '', date TEXT NOT NULL DEFAULT '', source TEXT NOT NULL DEFAULT '',
        source_msg_id TEXT NOT NULL DEFAULT '', PRIMARY KEY(list_name, seq)
    )""")
    conn.execute("CREATE TABLE IF NOT EXISTS scalar_map (k TEXT NOT NULL, field TEXT NOT NULL, v TEXT NOT NULL, PRIMARY KEY(k, field))")
    conn.execute("CREATE TABLE IF NOT EXISTS str_list (k TEXT NOT NULL, seq INTEGER NOT NULL, val TEXT NOT NULL, PRIMARY KEY(k, seq))")
    conn.execute("CREATE TABLE IF NOT EXISTS bool_map (k TEXT NOT NULL, key TEXT NOT NULL, val INTEGER NOT NULL, PRIMARY KEY(k, key))")
    conn.execute("CREATE TABLE IF NOT EXISTS entry_map (k TEXT NOT NULL, entry_key TEXT NOT NULL, field TEXT NOT NULL, val TEXT NOT NULL, PRIMARY KEY(k, entry_key, field))")
    conn.execute("CREATE INDEX IF NOT EXISTS idx_entry_key ON entry_map(k, entry_key)")


def init_db() -> None:
    global _schema_ready
    with _LOCK:
        with db_conn() as conn:
            _create_schema(conn)
            _schema_ready = True
        _tighten_permissions()


def _key(path) -> str:
    return Path(path).name


def _read_json_file(path: Path, default=None):
    try:
        return json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return default


def _i(v, d=0):
    try: return int(v or d)
    except (TypeError, ValueError): return d


def _f(v, d=0.0):
    try: return float(v or d)
    except (TypeError, ValueError): return d


def _todo_row(item: dict) -> tuple:
    pdd = item.get("pre_delete_done")
    return (
        str(item.get("mark") or ""), str(item.get("id") or ""), _i(item.get("seq")),
        str(item.get("content_mark") or ""), str(item.get("source_msg_id") or ""),
        str(item.get("text") or ""), str(item.get("source") or ""),
        str(item.get("time") or ""), str(item.get("date") or ""),
        str(item.get("due_time") or ""), 1 if item.get("done") else 0,
        1 if item.get("deleted") else 0, str(item.get("deleted_at") or ""),
        -1 if pdd is None else (1 if pdd else 0),
        str(item.get("origin") or ""), str(item.get("client_id") or ""),
        str(item.get("updated_at") or ""), _f(item.get("state_changed_at")),
    )


def _row_to_todo(r) -> dict:
    d = dict(r)
    out = {"id": d["id"], "mark": d["mark"], "seq": d["seq"],
           "done": bool(d["done"]), "deleted": bool(d["deleted"])}
    for f in ("content_mark", "source_msg_id", "text", "source", "time", "date",
              "due_time", "deleted_at", "origin", "client_id", "updated_at"):
        if d[f] != "":
            out[f] = d[f]
    if d.get("state_changed_at"):
        out["state_changed_at"] = d["state_changed_at"]
    if d["pre_delete_done"] >= 0:
        out["pre_delete_done"] = bool(d["pre_delete_done"])
    return out


def _msg_row(m: dict) -> tuple:
    return tuple(str(m.get(c) or "") for c in _MSG_COLS)


def _row_to_msg(r) -> dict:
    return {c: r[c] for c in _MSG_COLS if r[c] != ""}


def _scalar_insert(conn, k: str, data: dict) -> None:
    conn.executemany("INSERT OR REPLACE INTO scalar_map(k,field,v) VALUES(?,?,?)",
                     [(k, str(f), str(v)) for f, v in data.items() if v is not None])


def _strlist_insert(conn, k: str, items: list) -> None:
    conn.executemany("INSERT OR REPLACE INTO str_list(k,seq,val) VALUES(?,?,?)",
                     [(k, i, str(v)) for i, v in enumerate(items)])


def _boolmap_insert(conn, k: str, data: dict) -> None:
    conn.executemany("INSERT OR REPLACE INTO bool_map(k,key,val) VALUES(?,?,?)",
                     [(k, str(m), 1 if v else 0) for m, v in data.items()])


def _entrymap_insert(conn, k: str, data: dict) -> None:
    rows = []
    for ek, entry in data.items():
        if not isinstance(entry, dict):
            continue
        for f, v in entry.items():
            if v is None:
                continue
            sv = ("1" if v else "0") if isinstance(v, bool) else str(v)
            rows.append((k, str(ek), str(f), sv))
    if rows:
        conn.executemany("INSERT INTO entry_map(k,entry_key,field,val) VALUES(?,?,?,?)", rows)


def _scalar_read(conn, k: str) -> dict:
    int_fields = {"since_seq", "last_sync_seq", "count", "size", "added", "total_calls", "calls",
                  "seen_seq", "cache_hit_tokens", "cache_miss_tokens", "prompt_tokens",
                  "completion_tokens", "total_tokens",
                  "win_x", "win_y", "tab_x", "tab_y", "hidden"}
    float_fields = {"since_ts", "max_send_time", "window_start", "keys_mtime", "cost_cny"}
    out = {}
    for r in conn.execute("SELECT field, v FROM scalar_map WHERE k=?", (k,)):
        f, v = r["field"], r["v"]
        out[f] = _i(v) if f in int_fields else _f(v) if f in float_fields else v
    return out


def _strlist_read(conn, k: str) -> list:
    return [r["val"] for r in conn.execute("SELECT val FROM str_list WHERE k=? ORDER BY seq", (k,))]


def _boolmap_read(conn, k: str) -> dict:
    return {r["key"]: bool(r["val"]) for r in conn.execute("SELECT key, val FROM bool_map WHERE k=?", (k,))}


def _entrymap_read(conn, k: str) -> dict:
    float_fields = {"ts", "mtime", "cost_cny"}
    bool_fields = {"done", "deleted", "triaged", "sent_to_deepseek"}
    int_fields = {"size", "calls", "cache_hit_tokens", "cache_miss_tokens", "prompt_tokens",
                  "completion_tokens", "total_tokens"}
    out = {}
    for r in conn.execute("SELECT entry_key, field, val FROM entry_map WHERE k=?", (k,)):
        ek, f, v = r["entry_key"], r["field"], r["val"]
        entry = out.setdefault(ek, {})
        entry[f] = (_f(v) if f in float_fields else _i(v) if f in int_fields
                    else bool(int(v)) if f in bool_fields else v)
    return out


def _clear_key(conn, key: str) -> None:
    keys = [key]
    if key == "inbox.json":
        keys.append("inbox_meta")
    elif key == ".sync_state.json":
        keys.append("seen_ids")
    elif key == ".self_markers.json":
        keys += ["self_markers:ids", "self_markers:names"]
    elif key == ".decrypt_state.json":
        keys += ["decrypt:meta", "decrypt:files"]
    elif key == "usage_stats.json":
        keys += ["usage:meta", "usage:daily"]
    for k in keys:
        for t in ("scalar_map", "str_list", "bool_map", "entry_map"):
            conn.execute("DELETE FROM %s WHERE k=?" % t, (k,))
    if key == "inbox.json":
        conn.execute("DELETE FROM inbox_messages")
        conn.execute("DELETE FROM inbox_meta")
    elif key in ("outbox.json", "manual_outbox.json"):
        conn.execute("DELETE FROM outbox_messages WHERE list_name=?", (key,))


def _write_json(path, data) -> None:
    key = _key(path)
    with _LOCK:
        with db_conn() as conn:
            conn.execute("BEGIN IMMEDIATE")
            _clear_key(conn, key)
            if key == "todos.json":
                items = data.get("items", []) if isinstance(data, dict) else []
                conn.execute("DELETE FROM todos")
                rows = [_todo_row(x) for x in items if isinstance(x, dict)]
                if rows:
                    conn.executemany("INSERT INTO todos(%s) VALUES(%s)" % (
                        ",".join(_TODO_COLS), ",".join("?" for _ in _TODO_COLS)), rows)
            elif key == "inbox.json":
                d = data if isinstance(data, dict) else {}
                msgs = d.get("pending", [])
                rows = [_msg_row(m) for m in msgs if isinstance(m, dict)]
                if rows:
                    conn.executemany("INSERT INTO inbox_messages(%s) VALUES(%s)" % (
                        ",".join(_MSG_COLS), ",".join("?" for _ in _MSG_COLS)), rows)
                _scalar_insert(conn, "inbox_meta", {
                    k: v for k, v in d.items() if k != "pending" and not isinstance(v, (dict, list))
                })
            elif key in ("outbox.json", "manual_outbox.json"):
                msgs = data if isinstance(data, list) else []
                rows = [(key, i) + _msg_row(m) for i, m in enumerate(msgs) if isinstance(m, dict)]
                if rows:
                    cols = ("list_name", "seq") + _MSG_COLS
                    conn.executemany("INSERT INTO outbox_messages(%s) VALUES(%s)" % (
                        ",".join(cols), ",".join("?" for _ in cols)), rows)
            elif key in ("mode.json", ".sync_cursor.json", ".seen_seq.json", ".light_check.json",
                         ".export_state.json", "api_triage_state.json", ".wechat_sync_state.json",
                         ".window_pos.json"):
                if isinstance(data, dict):
                    _scalar_insert(conn, key, data)
            elif key in (".known_marks.json", ".export_changed.json"):
                _strlist_insert(conn, key, data if isinstance(data, list) else [])
            elif key in (".last_done.json", ".local_done.json"):
                _boolmap_insert(conn, key, data if isinstance(data, dict) else {})
            elif key == ".sync_state.json":
                _strlist_insert(conn, "seen_ids", (data or {}).get("seen_ids", []))
            elif key == ".self_markers.json":
                d = data if isinstance(data, dict) else {}
                _strlist_insert(conn, "self_markers:ids", d.get("ids", []))
                _strlist_insert(conn, "self_markers:names", d.get("names", []))
            elif key in (".local_updates.json", ".suppressed_marks.json", ".deepseek_sent.json"):
                _entrymap_insert(conn, key, data if isinstance(data, dict) else {})
            elif key == ".decrypt_state.json":
                d = data if isinstance(data, dict) else {}
                _scalar_insert(conn, "decrypt:meta", {k: v for k, v in d.items() if k != "files"})
                _entrymap_insert(conn, "decrypt:files", d.get("files", {}))
            elif key == "usage_stats.json":
                d = data if isinstance(data, dict) else {}
                _scalar_insert(conn, "usage:meta", {k: v for k, v in d.items() if k != "daily"})
                _entrymap_insert(conn, "usage:daily", d.get("daily", {}))
            elif isinstance(data, str):
                _scalar_insert(conn, key, {"value": data})
            conn.execute("COMMIT")


def read_json(path, default=None):
    """从关系表读取一个原 JSON 路径对应的结构；缺失时回退读旧文件再返回 default。"""
    _ensure_migrated()
    path = Path(path)
    key = _key(path)
    try:
        with db_conn() as conn:
            if key == "todos.json":
                return {"items": [_row_to_todo(r) for r in conn.execute("SELECT * FROM todos ORDER BY rowid")]}
            if key == "inbox.json":
                pending = [_row_to_msg(r) for r in conn.execute("SELECT * FROM inbox_messages ORDER BY seq")]
                return {**_scalar_read(conn, "inbox_meta"), "pending": pending}
            if key in ("outbox.json", "manual_outbox.json"):
                return [_row_to_msg(r) for r in conn.execute(
                    "SELECT * FROM outbox_messages WHERE list_name=? ORDER BY seq", (key,))]
            if key in ("mode.json", ".sync_cursor.json", ".seen_seq.json", ".light_check.json",
                       ".export_state.json", "api_triage_state.json", ".wechat_sync_state.json",
                       ".window_pos.json"):
                v = _scalar_read(conn, key)
                if v:
                    return v
            if key in (".known_marks.json", ".export_changed.json"):
                return _strlist_read(conn, key)
            if key in (".last_done.json", ".local_done.json"):
                return _boolmap_read(conn, key)
            if key == ".sync_state.json":
                return {"seen_ids": _strlist_read(conn, "seen_ids")}
            if key == ".self_markers.json":
                return {"ids": _strlist_read(conn, "self_markers:ids"),
                        "names": _strlist_read(conn, "self_markers:names")}
            if key in (".local_updates.json", ".suppressed_marks.json", ".deepseek_sent.json"):
                return _entrymap_read(conn, key)
            if key == ".decrypt_state.json":
                return {**_scalar_read(conn, "decrypt:meta"), "files": _entrymap_read(conn, "decrypt:files")}
            if key == "usage_stats.json":
                return {**_scalar_read(conn, "usage:meta"), "daily": _entrymap_read(conn, "usage:daily")}
            v = _scalar_read(conn, key)
            if v:
                return v.get("value") if set(v.keys()) == {"value"} else v
    except sqlite3.Error:
        pass
    legacy = _read_json_file(path, None)
    return legacy if legacy is not None else default


def write_json(path, data) -> None:
    _ensure_migrated()
    import time
    for i in range(3):
        try:
            _write_json(path, data)
            return
        except sqlite3.OperationalError as e:
            msg = str(e).lower()
            if ("locked" in msg or "readonly" in msg) and i < 2:
                time.sleep(0.15 * (i + 1))
                continue
            raise


atomic_write_json = write_json


def migrate_if_needed() -> dict:
    """首次运行把 state/ 下旧 JSON 导入关系表，原文件改名为 *.json.bak。"""
    init_db()
    with db_conn() as conn:
        has_data = any(conn.execute("SELECT 1 FROM %s LIMIT 1" % t).fetchone()
                       for t in ("todos", "inbox_messages", "outbox_messages", "scalar_map",
                                 "str_list", "bool_map", "entry_map"))
    if has_data:
        return {"migrated": False, "files": []}
    present = [(STATE / n) for n in _KNOWN_JSON if (STATE / n).exists()]
    if not present:
        return {"migrated": False, "files": []}
    with _LOCK:
        with db_conn() as conn:
            if any(conn.execute("SELECT 1 FROM %s LIMIT 1" % t).fetchone()
                   for t in ("todos", "inbox_messages", "outbox_messages", "scalar_map",
                             "str_list", "bool_map", "entry_map")):
                return {"migrated": False, "files": []}
        for path in present:
            data = _read_json_file(path, None)
            if data is None:
                continue
            _write_json(path, data)
        for path in present:
            bak = path.with_name(path.name + ".bak")
            try:
                path.rename(bak)
            except OSError:
                pass
        return {"migrated": True, "files": [p.name for p in present]}


def backup_to(dest: Path) -> None:
    dest = Path(dest)
    dest.parent.mkdir(parents=True, exist_ok=True)
    with _LOCK:
        with db_conn() as conn:
            conn.execute("VACUUM INTO ?", (str(dest),))


def stats() -> dict:
    with db_conn() as conn:
        todos = conn.execute("SELECT COUNT(*) FROM todos").fetchone()[0]
        inbox = conn.execute("SELECT COUNT(*) FROM inbox_messages").fetchone()[0]
        outbox = conn.execute("SELECT COUNT(*) FROM outbox_messages").fetchone()[0]
    return {"todos": todos, "inbox": inbox, "outbox": outbox}
