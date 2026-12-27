# -*- coding: utf-8 -*-
"""Windows 单实例锁：防止守护进程、常驻抓取、浮窗被并发拉起多个。

基于命名 Mutex，进程退出或崩溃后由系统自动释放，无需清理锁文件。
"""
import ctypes

_KEEP = []  # 保持句柄引用，避免被 GC 关闭导致锁提前释放


def acquire(name: str) -> bool:
    """返回 True 表示抢到锁（本进程为唯一实例）；False 表示已有同 Name 实例在运行。"""
    try:
        kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
        handle = kernel32.CreateMutexW(None, False, "Local\\" + name)
        if not handle:
            return True
        _KEEP.append(handle)
        return ctypes.get_last_error() != 183  # ERROR_ALREADY_EXISTS
    except Exception:
        return True
