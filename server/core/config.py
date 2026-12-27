# -*- coding: utf-8 -*-
"""服务端配置加载器：只读映射目录内的 config/server.json 与 config/clients.json。"""
import json
import os
import re
from pathlib import Path

SERVER_DIR = Path(__file__).resolve().parent.parent   # /app（群晖映射目录）
CONFIG_FILE = SERVER_DIR / "config" / "server.json"
CLIENTS_FILE = SERVER_DIR / "config" / "clients.json"
CERTS_DIR = SERVER_DIR / "certs"
DATA_DIR = SERVER_DIR / "data"

_ENV_RE = re.compile(r"^\$\{([A-Za-z_][A-Za-z0-9_]*)\}$")


def read_json(path: Path, default):
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return default


def atomic_write_json(path: Path, data) -> None:
    import tempfile
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(prefix=".cfg_", suffix=".json", dir=str(path.parent))
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False, indent=2)
        os.replace(tmp, path)
    finally:
        if os.path.exists(tmp):
            try:
                os.remove(tmp)
            except OSError:
                pass


def resolve_secret(raw: str) -> str:
    """支持直接填密钥，或填 ${环境变量名} 从容器环境变量读取。"""
    raw = str(raw or "").strip()
    m = _ENV_RE.match(raw)
    if m:
        return os.environ.get(m.group(1), "").strip()
    return raw


def load_server_config() -> dict:
    cfg = read_json(CONFIG_FILE, {})
    return cfg if isinstance(cfg, dict) else {}


def get_tls_config() -> dict:
    cfg = load_server_config()
    tls = cfg.get("tls") if isinstance(cfg.get("tls"), dict) else {}
    return {
        "host": str(tls.get("host", "0.0.0.0")),
        "port": int(tls.get("port", 60443)),
        "ca": str(CERTS_DIR / str(tls.get("ca_file", "ca.crt"))),
        "cert": str(CERTS_DIR / str(tls.get("cert_file", "server.crt"))),
        "key": str(CERTS_DIR / str(tls.get("key_file", "server.key"))),
        "min_version": str(tls.get("min_version", "TLSv1.2")),
        "max_body_bytes": int(tls.get("max_body_bytes", 8 * 1024 * 1024)),
    }


def get_deepseek_config() -> dict:
    cfg = load_server_config()
    ds = cfg.get("deepseek") if isinstance(cfg.get("deepseek"), dict) else {}
    batch = ds.get("batch") if isinstance(ds.get("batch"), dict) else {}
    return {
        "enabled": bool(ds.get("enabled", True)),
        "api_key": resolve_secret(ds.get("api_key", "")),
        "base_url": str(ds.get("base_url", "https://api.deepseek.com/v1")).strip().rstrip("/"),
        "model": str(ds.get("model", "deepseek-chat")).strip(),
        "temperature": float(ds.get("temperature", 0.2)),
        "max_tokens": int(ds.get("max_tokens", 800)),
        "timeout": int(ds.get("timeout", 60)),
        "max_retries": max(0, min(5, int(ds.get("max_retries", 2)))),
        "response_format_json_object": bool(ds.get("response_format_json_object", False)),
        "batch": {
            "min_pending": int(batch.get("min_pending", 1)),
            "max_messages": max(1, int(batch.get("max_messages", 120))),
            "max_chars": max(500, int(batch.get("max_chars", 24000))),
            "auto_on_receive": bool(batch.get("auto_on_receive", True)),
        },
    }


def get_identity() -> dict:
    cfg = load_server_config()
    ident = cfg.get("identity") if isinstance(cfg.get("identity"), dict) else {}
    return ident


def get_security_config() -> dict:
    cfg = load_server_config()
    s = cfg.get("security") if isinstance(cfg.get("security"), dict) else {}
    return {
        "rate_limit_per_min": max(0, int(s.get("rate_limit_per_min", 120))),
    }


def get_merge_config() -> dict:
    cfg = load_server_config()
    m = cfg.get("merge") if isinstance(cfg.get("merge"), dict) else {}
    return {
        "strict_mark_match": bool(m.get("strict_mark_match", True)),
        "max_todos": max(50, int(m.get("max_todos", 2000))),
        "max_raw_messages": max(500, int(m.get("max_raw_messages", 20000))),
    }


def load_clients_config() -> dict:
    cfg = read_json(CLIENTS_FILE, {})
    if not isinstance(cfg, dict):
        cfg = {}
    cfg.setdefault("enforce_allowlist", True)
    cfg.setdefault("allowed_fingerprints", {})
    return cfg


def save_clients_config(cfg: dict) -> None:
    atomic_write_json(CLIENTS_FILE, cfg)
