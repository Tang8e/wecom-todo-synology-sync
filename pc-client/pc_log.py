# -*- coding: utf-8 -*-
"""电脑端异常落盘日志（pc-client/log/YYYY-MM-DD.log）。

只记时间、标签、异常类型与堆栈、简短错误信息；
绝不记录聊天正文、消息标记或 API 密钥，便于直接把 log/ 下的文件交给 AI 分析。
"""
import datetime as dt
import sys
import threading
import traceback
from pathlib import Path

LOG_DIR = Path(__file__).resolve().parent / "log"
_LOCK = threading.Lock()
MAX_SIZE = 2 * 1024 * 1024


def log_error(tag: str, exc: BaseException | None = None, detail: str = "") -> None:
    try:
        LOG_DIR.mkdir(parents=True, exist_ok=True)
        path = LOG_DIR / (dt.datetime.now().strftime("%Y-%m-%d") + ".log")
        lines = ["[%s] [%s] %s" % (
            dt.datetime.now().strftime("%Y-%m-%d %H:%M:%S"), tag, str(detail)[:300]
        )]
        if exc is not None:
            lines.append("  %s: %s" % (type(exc).__name__, str(exc)[:300]))
            lines.extend("  " + x.rstrip() for x in
                         traceback.format_exception(type(exc), exc, exc.__traceback__))
        text = "\n".join(lines) + "\n"
        with _LOCK:
            if path.exists() and path.stat().st_size > MAX_SIZE:
                tail = path.read_text(encoding="utf-8", errors="replace")[-512 * 1024:]
                path.write_text(tail, encoding="utf-8")
            with open(path, "a", encoding="utf-8") as f:
                f.write(text)
        try:
            print(text.strip(), file=sys.stderr)
        except Exception:
            pass
    except Exception:
        pass


def install_excepthook() -> None:
    """未捕获异常也落盘，避免黑窗一闪而过拿不到堆栈。"""
    def hook(exc_type, exc, tb):
        try:
            log_error("uncaught", exc, "未捕获异常，进程退出")
        finally:
            sys.__excepthook__(exc_type, exc, tb)
    sys.excepthook = hook
