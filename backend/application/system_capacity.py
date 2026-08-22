"""本机浏览器并发容量估算。"""
from __future__ import annotations

import ctypes
import os
import sys
from typing import Optional

PER_RUN_MEMORY_MB = 450
RESERVE_MEMORY_MB = 500
MAX_CONCURRENCY = 20

# ── 主机资源探测 ────────────────────────────────────

def _available_memory_mb() -> Optional[int]:
    """跨平台读取可用物理内存；系统不支持时返回 None。

    Returns:
        处理结果；没有可用结果时返回 `None`。
    """
    try:
        if sys.platform == "win32":
            class _MemoryStatus(ctypes.Structure):
                _fields_ = [
                    ("dwLength", ctypes.c_ulong), ("dwMemoryLoad", ctypes.c_ulong),
                    ("ullTotalPhys", ctypes.c_ulonglong), ("ullAvailPhys", ctypes.c_ulonglong),
                    ("ullTotalPageFile", ctypes.c_ulonglong),
                    ("ullAvailPageFile", ctypes.c_ulonglong),
                    ("ullTotalVirtual", ctypes.c_ulonglong),
                    ("ullAvailVirtual", ctypes.c_ulonglong),
                    ("ullAvailExtendedVirtual", ctypes.c_ulonglong),
                ]
            status = _MemoryStatus()
            status.dwLength = ctypes.sizeof(_MemoryStatus)
            if ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(status)):
                return int(status.ullAvailPhys / (1024 * 1024))
            return None
        pages = os.sysconf("SC_AVPHYS_PAGES")
        page_size = os.sysconf("SC_PAGE_SIZE")
        return int(pages * page_size / (1024 * 1024))
    except Exception:
        return None


def get_system_capacity() -> dict:
    """根据可用内存估算当前允许的浏览器并发数。

    Returns:
        处理得到的结构化数据。
    """
    available = _available_memory_mb()
    if available is None:
        maximum = MAX_CONCURRENCY
    else:
        usable = max(0, available - RESERVE_MEMORY_MB)
        maximum = max(1, min(MAX_CONCURRENCY, int(usable // PER_RUN_MEMORY_MB)))
    return {
        "available_mb": available,
        "per_run_mb": PER_RUN_MEMORY_MB,
        "reserve_mb": RESERVE_MEMORY_MB,
        "max_concurrency": maximum,
    }
