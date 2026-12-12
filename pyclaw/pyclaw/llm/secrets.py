"""本机保存模型密钥。Windows 用当前用户的 DPAPI，不写入配置文件。"""

from __future__ import annotations

import ctypes
import sqlite3
import sys
from contextlib import closing
from ctypes import wintypes
from pathlib import Path


class DataBlob(ctypes.Structure):
    _fields_ = [("size", wintypes.DWORD), ("data", ctypes.c_void_p)]


def _windows_protect(value: bytes, *, decrypt: bool = False) -> bytes:
    source_buffer = ctypes.create_string_buffer(value)
    source = DataBlob(len(value), ctypes.cast(source_buffer, ctypes.c_void_p))
    target = DataBlob()
    crypt = ctypes.windll.crypt32
    operation = crypt.CryptUnprotectData if decrypt else crypt.CryptProtectData
    operation.argtypes = [ctypes.POINTER(DataBlob), ctypes.c_void_p, ctypes.c_void_p,
                          ctypes.c_void_p, ctypes.c_void_p, wintypes.DWORD, ctypes.POINTER(DataBlob)]
    operation.restype = wintypes.BOOL
    if not operation(ctypes.byref(source), None, None, None, None, 1, ctypes.byref(target)):
        raise ValueError("Windows 无法保存模型密钥")
    free = ctypes.windll.kernel32.LocalFree
    free.argtypes = [ctypes.c_void_p]
    free.restype = ctypes.c_void_p
    try:
        return ctypes.string_at(target.data, target.size)
    finally:
        free(target.data)


class ModelSecrets:
    # Windows 把密钥加密后放在数据目录；其他系统只留在当前进程。
    def __init__(self, home: Path):
        self.persistent = sys.platform == "win32"
        self.path = home / "model-keys.db"
        self._memory: dict[str, str] = {}
        if self.persistent:
            home.mkdir(parents=True, exist_ok=True)
            with closing(sqlite3.connect(self.path, timeout=10)) as db, db:
                db.execute("""
                    CREATE TABLE IF NOT EXISTS model_key (
                        provider TEXT PRIMARY KEY, secret BLOB NOT NULL
                    )
                """)

    def put(self, provider: str, secret: str) -> None:
        if self.persistent:
            blob = _windows_protect(secret.encode("utf-8"))
            with closing(sqlite3.connect(self.path, timeout=10)) as db, db:
                db.execute(
                    "INSERT INTO model_key(provider, secret) VALUES (?, ?) "
                    "ON CONFLICT(provider) DO UPDATE SET secret=excluded.secret",
                    (provider, blob),
                )
            return
        self._memory[provider] = secret

    def get(self, provider: str) -> str:
        if self.persistent:
            with closing(sqlite3.connect(self.path, timeout=10)) as db:
                row = db.execute("SELECT secret FROM model_key WHERE provider=?", (provider,)).fetchone()
            if not row:
                return ""
            return _windows_protect(row[0], decrypt=True).decode("utf-8")
        return self._memory.get(provider, "")

    def has(self, provider: str) -> bool:
        return bool(self.get(provider))

    def delete(self, provider: str) -> None:
        if self.persistent:
            with closing(sqlite3.connect(self.path, timeout=10)) as db, db:
                db.execute("DELETE FROM model_key WHERE provider=?", (provider,))
            return
        self._memory.pop(provider, None)
