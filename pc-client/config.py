# -*- coding: utf-8 -*-
"""统一配置加载器：所有用户可配置项都集中在根目录 config.json。"""
import json
import os
import re
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent
CONFIG_FILE = ROOT / "config.json"
STATE_DIR = ROOT / "state"
COLLECTOR_DIR = ROOT / "collector"
TODO_DIR = ROOT / "todo"
TOOLS_CONFIG = COLLECTOR_DIR / "tools" / "config.json"
DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
PATH_KEYS = ("wxwork_db_dir", "wxwork_keys_file", "wxwork_decrypted_dir", "wxwork_export_dir")


def expand_path(value: str) -> str:
    """展开路径中的 %VAR% / ${VAR} / ~，使换电脑换用户名时无需改配置。"""
    s = str(value or "").strip()
    if not s:
        return s
    s = re.sub(r"%([A-Za-z_][A-Za-z0-9_]*)%",
               lambda m: os.environ.get(m.group(1), m.group(0)), s)
    s = re.sub(r"\$\{([A-Za-z_][A-Za-z0-9_]*)\}",
               lambda m: os.environ.get(m.group(1), m.group(0)), s)
    if s.startswith("~"):
        s = str(Path.home()) + s[1:]
    return s


def load_config() -> dict:
    try:
        cfg = json.loads(CONFIG_FILE.read_text(encoding="utf-8"))
        return cfg if isinstance(cfg, dict) else {}
    except (OSError, ValueError):
        return {}


def _registry_wxwork_root() -> str:
    """从注册表读取企业微信「文件储存位置」（支持用户自定义到 D 盘等）。

    HKCU\\Software\\Tencent\\WXWork:
      - DataLocationPath 存在时即为自定义存储根（权威）；
      - DataLocation=1 且无 DataLocationPath 时，数据在 %APPDATA%\\Tencent\\WXWork。
    """
    if os.name != "nt":
        return ""
    try:
        import winreg
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, r"Software\Tencent\WXWork") as key:
            try:
                custom, _ = winreg.QueryValueEx(key, "DataLocationPath")
                if isinstance(custom, str) and custom.strip():
                    return os.path.expanduser(os.path.expandvars(custom.strip()))
            except OSError:
                pass
            try:
                loc, _ = winreg.QueryValueEx(key, "DataLocation")
            except OSError:
                loc = 0
            if str(loc) == "1":
                appdata = os.environ.get("APPDATA", "")
                if appdata:
                    return os.path.join(appdata, "Tencent", "WXWork")
    except OSError:
        pass
    return ""


def _wxwork_root_groups() -> list[list[str]]:
    """按优先级返回企业微信数据根候选组（组内按活跃度挑选，命中即停）。"""
    groups = []
    reg = _registry_wxwork_root()
    if reg:
        groups.append([reg])

    home = os.environ.get("USERPROFILE") or str(Path.home())
    defaults = [os.path.join(home, "Documents", "WXWork")]
    appdata = os.environ.get("APPDATA")
    if appdata:
        defaults.append(os.path.join(appdata, "Tencent", "WXWork"))
    groups.append(defaults)

    # 兜底：常见自定义位置（各盘根目录的 WXWork / WXWorkData / Chats）
    fallback = []
    for letter in "CDEFG":
        drive = letter + ":\\"
        if not os.path.isdir(drive):
            continue
        for sub in ("WXWork", "WXWorkData", "Chats", "Documents\\WXWork"):
            p = os.path.join(drive, sub)
            if os.path.isdir(p):
                fallback.append(p)
    if fallback:
        groups.append(fallback)
    return groups


def _has_encrypted_db(data_dir: str) -> bool:
    """判断目录是否含企业微信 wxSQLite3 加密库（≥4KB 且非明文 SQLite 头）。"""
    try:
        db_names = [f for f in os.listdir(data_dir) if f.endswith(".db")]
    except OSError:
        return False
    for fname in db_names:
        fp = os.path.join(data_dir, fname)
        try:
            if os.path.getsize(fp) < 4096:
                continue
            with open(fp, "rb") as f:
                if f.read(16) != b"SQLite format 3\x00":
                    return True
        except OSError:
            continue
    return False


def _latest_db_mtime(data_dir: str) -> float:
    """返回目录及 Msg 子目录中 .db/.db-wal/.db-shm 的最近修改时间。"""
    latest = 0.0
    for sub in (data_dir, os.path.join(data_dir, "Msg")):
        try:
            with os.scandir(sub) as it:
                for entry in it:
                    if entry.is_file() and entry.name.endswith((".db", ".db-wal", ".db-shm")):
                        try:
                            latest = max(latest, entry.stat().st_mtime)
                        except OSError:
                            pass
        except OSError:
            pass
    return latest


def _find_active_in_root(root: str) -> str:
    """在单个存储根下寻找含加密库且最近活跃的 Data 目录。"""
    if not os.path.isdir(root):
        return ""
    data_dirs = []
    direct = os.path.join(root, "Data")
    if os.path.isdir(direct):
        data_dirs.append(direct)
    try:
        with os.scandir(root) as it:
            for entry in it:
                if entry.is_dir():
                    candidate = os.path.join(entry.path, "Data")
                    if os.path.isdir(candidate):
                        data_dirs.append(candidate)
    except OSError:
        pass

    candidates = []
    for data_dir in data_dirs:
        if _has_encrypted_db(data_dir):
            candidates.append((_latest_db_mtime(data_dir), data_dir))
    if not candidates:
        return ""
    candidates.sort(key=lambda x: x[0], reverse=True)
    return candidates[0][1]


def auto_detect_wxwork_db_dir(extra_roots: list[str] | None = None) -> str:
    """自动定位当前活跃的企业微信账号 Data 目录。

    按优先级扫描：注册表自定义存储位置 → 默认 Documents\\WXWork 与
    %APPDATA%\\Tencent\\WXWork → 常见盘符自定义目录；每组内只认含加密
    .db 的目录，按数据库最近修改时间选最新活跃账号。找不到返回空串。
    """
    groups = _wxwork_root_groups()
    if extra_roots:
        groups.insert(0, [str(r) for r in extra_roots if r])
    for group in groups:
        for root in group:
            found = _find_active_in_root(root)
            if found:
                return found
    return ""


def resolve_wxwork_db_dir(value: str) -> str:
    """解析 wxwork_db_dir：auto / 空 / 路径失效时自动探测活跃账号目录。"""
    val = expand_path(value).strip()
    if val and val.lower() != "auto" and os.path.isdir(val):
        return val
    return auto_detect_wxwork_db_dir() or val


def get_identity() -> dict:
    cfg = load_config()
    ident = cfg.get("identity")
    return ident if isinstance(ident, dict) else {}


def get_base_date() -> str:
    """返回基准日 YYYY-MM-DD；未配置或格式非法时返回空串（不按日期过滤）。"""
    val = str(load_config().get("base_date") or "").strip()
    return val if DATE_RE.match(val) else ""


def get_api() -> dict:
    cfg = load_config()
    api = cfg.get("api")
    return api if isinstance(api, dict) else {}


def get_server() -> dict:
    cfg = load_config()
    srv = cfg.get("server")
    return srv if isinstance(srv, dict) else {}


def get_collect() -> dict:
    cfg = load_config()
    collect = cfg.get("collect")
    if not isinstance(collect, dict):
        return {}
    resolved = {k: expand_path(v) if k in PATH_KEYS and isinstance(v, str) else v
                for k, v in collect.items()}
    if "wxwork_db_dir" in resolved:
        resolved["wxwork_db_dir"] = resolve_wxwork_db_dir(resolved["wxwork_db_dir"])
    return resolved


def get_ignore_self_messages() -> bool:
    """是否忽略本账号发出的消息（默认 true）。"""
    val = load_config().get("collect", {}).get("ignore_self_messages", True)
    if isinstance(val, bool):
        return val
    return str(val).strip().lower() not in ("false", "0", "no", "off", "")


def _self_id_from_dir(db_dir: str) -> str:
    """从企业微信数据目录末段（...\\WXWork\\<账号ID>\\Data）推断自己的账号 ID。"""
    parts = os.path.normpath(str(db_dir or "")).split(os.sep)
    for part in reversed(parts):
        if part.isdigit() and len(part) >= 10:
            return part
    return ""


def _self_from_user_db(decrypted_dir: str, name: str) -> tuple[set[str], set[str]]:
    """从解密后的 user.db 通讯录按姓名反查自己的 sender_id 与姓名变体。"""
    ids, names = set(), set()
    if not name or not decrypted_dir or not os.path.isfile(os.path.join(decrypted_dir, "user.db")):
        return ids, names
    try:
        import sqlite3
        conn = sqlite3.connect(os.path.join(decrypted_dir, "user.db"))
        try:
            for uid, nm, real in conn.execute(
                "SELECT id, name, real_name FROM user_table WHERE name=? OR real_name=?",
                (name, name),
            ):
                ids.add(str(uid))
                for v in (nm, real):
                    if v:
                        names.add(str(v).strip())
        finally:
            conn.close()
    except Exception:
        pass
    return ids, names


def resolve_self_identity(decrypted_dir: str | None = None) -> dict:
    """返回本账号的发送者标识 {'ids': set[str], 'names': set[str]}。

    来源优先级：config.json 手动补充 → identity.name → 数据目录末段账号 ID →
    解密 user.db 通讯录反查；换电脑、换用户名、换企业微信账号目录都能自动跟随。
    """
    cfg = load_config()
    collect = cfg.get("collect") if isinstance(cfg.get("collect"), dict) else {}
    name = str(get_identity().get("name") or "").strip()
    if decrypted_dir is None:
        decrypted_dir = expand_path(str(collect.get("wxwork_decrypted_dir") or ""))
        if decrypted_dir and not os.path.isabs(decrypted_dir):
            decrypted_dir = str(ROOT / decrypted_dir)

    ids, names = set(), set()
    for v in collect.get("self_sender_ids") or []:
        if str(v).strip():
            ids.add(str(v).strip())
    for v in collect.get("self_names") or []:
        if str(v).strip():
            names.add(str(v).strip())
    if name:
        names.add(name)
    sid = _self_id_from_dir(resolve_wxwork_db_dir(str(collect.get("wxwork_db_dir") or "auto")))
    if sid:
        ids.add(sid)
    uids, unames = _self_from_user_db(decrypted_dir, name)
    ids |= uids
    names |= unames
    return {"ids": ids, "names": names}


def atomic_write_json(path: Path, data) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(prefix=".cfg_", suffix=".json", dir=str(path.parent))
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False, indent=4)
        os.replace(tmp, path)
    finally:
        if os.path.exists(tmp):
            try:
                os.remove(tmp)
            except OSError:
                pass


def sync_tools_config() -> bool:
    """由根 config.json 的 collect 段生成 collector/tools/config.json 兼容副本。

    上游开源 tools/ 的 47 个脚本只读自身目录的 config.json，这里保持兼容，
    用户只需编辑根目录一个 config.json。
    """
    collect = get_collect()  # 已展开 %USERPROFILE% 等环境变量
    if not collect:
        return False
    try:
        target = json.loads(TOOLS_CONFIG.read_text(encoding="utf-8"))
        if not isinstance(target, dict):
            target = {}
    except (OSError, ValueError):
        target = {}

    for key in ("wxwork_db_dir", "wxwork_keys_file", "wxwork_decrypted_dir", "wxwork_export_dir"):
        val = collect.get(key)
        if val is None:
            continue
        val = str(val).strip()
        if key == "wxwork_db_dir":
            # auto 解析失败时不把 "auto" 字面值写进工具副本，避免下游当成路径或误判自身账号 ID
            resolved = resolve_wxwork_db_dir(val)
            if resolved and os.path.isdir(resolved):
                target[key] = resolved
            else:
                target.pop(key, None)
            continue
        if val and not os.path.isabs(val):
            # 根配置相对路径如 data/xxx → 相对 collector/tools 为 ../../data/xxx
            val = "../../" + val.replace("\\", "/").lstrip("/")
        target[key] = val
    for key in ("ignore_self_messages", "self_sender_ids", "self_names"):
        if key in collect:
            target[key] = collect[key]
    atomic_write_json(TOOLS_CONFIG, target)
    return True
