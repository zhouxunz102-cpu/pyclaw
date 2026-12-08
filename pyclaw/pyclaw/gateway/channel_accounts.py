"""保存已通过官方验证的原生渠道账号与连接凭据。"""

from __future__ import annotations

import ctypes
import json
import sqlite3
import sys
import threading
from contextlib import closing
from ctypes import wintypes
from pathlib import Path
from uuid import uuid4

from ..util import now_iso
from . import channel_readers, gmail_oauth
from .channel_providers import PROVIDERS, ChannelError, credentials_for, send, verify


class DataBlob(ctypes.Structure):
    _fields_ = [("size", wintypes.DWORD), ("data", ctypes.c_void_p)]


# 在 Windows 使用当前网关运行账号的 DPAPI 加密或解密凭据。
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
        raise ChannelError("Windows 无法访问该渠道凭据")
    free = ctypes.windll.kernel32.LocalFree
    free.argtypes = [ctypes.c_void_p]
    free.restype = ctypes.c_void_p
    try:
        return ctypes.string_at(target.data, target.size)
    finally:
        free(target.data)


class ChannelAccounts:
    # 初始化账号存储。Windows 持久化密文，其他系统只保留会话内的凭据。
    def __init__(self, home: Path):
        self.persistent = sys.platform == "win32"
        self.path = home / "channel-accounts.db"
        self._lock = threading.Lock()
        self._memory: dict[str, dict] = {}
        if self.persistent:
            home.mkdir(parents=True, exist_ok=True)
            with closing(sqlite3.connect(self.path, timeout=10)) as db, db:
                db.execute("BEGIN IMMEDIATE")
                columns = {row[1] for row in db.execute("PRAGMA table_info(account)")}
                if columns and "owner" not in columns:
                    db.execute("ALTER TABLE account RENAME TO account_legacy")
                db.execute("""
                    CREATE TABLE IF NOT EXISTS account (
                        id TEXT PRIMARY KEY, channel TEXT NOT NULL,
                        account_id TEXT NOT NULL, name TEXT NOT NULL,
                        verified_at TEXT NOT NULL, credential BLOB NOT NULL, owner TEXT NOT NULL,
                        UNIQUE(owner, channel, account_id)
                    )
                """)
                if columns and "owner" not in columns:
                    db.execute("INSERT INTO account SELECT *, 'local' FROM account_legacy")
                    db.execute("DROP TABLE account_legacy")

    # 读取本人绑定账号。管理员的旧绑定由管理路径单独识别。
    def get(self, identifier: str, owner: str = "local", *, legacy: bool = False) -> dict:
        accepted = {owner, "local"} if legacy else {owner}
        with self._lock:
            if self.persistent:
                with closing(sqlite3.connect(self.path, timeout=10)) as db:
                    db.row_factory = sqlite3.Row
                    row = db.execute("SELECT * FROM account WHERE id=?", (identifier,)).fetchone()
                    account = dict(row) if row else None
            else:
                account = self._memory.get(identifier)
            if account is None or account["owner"] not in accepted:
                raise LookupError("渠道账号不存在")
            return account.copy()

    # 生成客户端允许读取的账号信息。
    @staticmethod
    def _public(account: dict) -> dict:
        keys = ("id", "channel", "account_id", "name", "verified_at")
        return {key: account[key] for key in keys}

    # 查询当前网关已绑定的账号，客户端永远不会收到凭据。
    def list(self, owner: str = "local", *, legacy: bool = False) -> list[dict]:
        alternate = "local" if legacy else owner
        with self._lock:
            if self.persistent:
                with closing(sqlite3.connect(self.path, timeout=10)) as db:
                    db.row_factory = sqlite3.Row
                    rows = db.execute(
                        "SELECT id,channel,account_id,name,verified_at FROM account WHERE owner IN (?,?) "
                        "ORDER BY channel,name", (owner, alternate),
                    )
                    return [dict(row) for row in rows]
            return [self._public(row) for row in self._memory.values() if row["owner"] in {owner, alternate}]

    # 验证真实账号后保存凭据。再次绑定同一账号时更新其凭据。
    def connect(self, channel: str, data: dict, *, owner: str = "local") -> dict:
        provider = PROVIDERS.get(channel)
        if provider is None:
            raise ValueError("该平台当前没有原生接口适配")
        credentials = credentials_for(provider, data)
        return self._save(channel, credentials, owner)

    # 交换桌面发起的 Google 授权，并保存可自动续期的只读绑定。
    def connect_gmail_oauth(self, data: dict, *, owner: str) -> dict:
        return self._save("gmail", gmail_oauth.exchange(data), owner)

    # 先验证访问身份，再保存账号元数据和凭据。
    def _save(self, channel: str, credentials: dict, owner: str) -> dict:
        account_id, name = verify(channel, credentials)
        identifier = uuid4().hex
        account = {"id": identifier, "channel": channel, "account_id": account_id,
                   "name": name, "verified_at": now_iso()}
        if self.persistent:
            encrypted = _windows_protect(json.dumps(credentials).encode())
            with self._lock, closing(sqlite3.connect(self.path, timeout=10)) as db, db:
                db.execute("""
                    INSERT INTO account VALUES (?, ?, ?, ?, ?, ?, ?)
                    ON CONFLICT(owner, channel, account_id) DO UPDATE SET
                      name=excluded.name, verified_at=excluded.verified_at, credential=excluded.credential
                """, (identifier, channel, account_id, name, account["verified_at"], encrypted, owner))
                account["id"] = db.execute("SELECT id FROM account WHERE channel=? AND account_id=? AND owner=?",
                                           (channel, account_id, owner)).fetchone()[0]
        else:
            with self._lock:
                for existing in self._memory.values():
                    if (existing["channel"], existing["account_id"], existing["owner"]) == (channel, account_id, owner):
                        account["id"] = existing["id"]
                        break
                self._memory[account["id"]] = {**account, "credential": credentials, "owner": owner}
        return account

    # 读取凭据仅供当前验证或发送调用使用。
    def _credentials(self, account: dict) -> dict:
        credential = account["credential"]
        raw = json.loads(_windows_protect(credential, decrypt=True)) if self.persistent else credential
        if account["channel"] != "gmail":
            return raw
        updated = gmail_oauth.refresh_if_needed(raw)
        if updated is raw:
            return raw
        with self._lock:
            if self.persistent:
                replacement = _windows_protect(json.dumps(updated).encode())
                with closing(sqlite3.connect(self.path, timeout=10)) as db, db:
                    changed = db.execute("UPDATE account SET credential=? WHERE id=? AND credential=?",
                                         (replacement, account["id"], credential)).rowcount
            else:
                replacement = updated
                row = self._memory.get(account["id"])
                changed = row is not None and row["credential"] is credential
                if changed:
                    row["credential"] = replacement
        if not changed:
            raise LookupError("Gmail 绑定已更新，请重试")
        account["credential"] = replacement
        return updated

    # 用官方接口重新验证同一账号，并记录最近成功验证时间。
    def check(self, identifier: str, *, owner: str = "local") -> dict:
        row = self.get(identifier, owner)
        account_id, name = verify(row["channel"], self._credentials(row))
        if account_id != row["account_id"]:
            raise ChannelError("当前凭据已对应其他账号，请重新绑定")
        verified_at = now_iso()
        with self._lock:
            if self.persistent:
                with closing(sqlite3.connect(self.path, timeout=10)) as db, db:
                    cursor = db.execute(
                        "UPDATE account SET name=?,verified_at=? WHERE id=? AND credential=?",
                        (name, verified_at, identifier, row["credential"]),
                    )
                    updated = bool(cursor.rowcount)
            else:
                current = self._memory.get(identifier)
                updated = current is not None and current["credential"] is row["credential"]
                if updated:
                    current.update(name=name, verified_at=verified_at)
        if not updated:
            raise LookupError("渠道账号已变更，请刷新后重试")
        return self._public({**row, "name": name, "verified_at": verified_at})

    # 删除该账号在 PyClaw 中保存的绑定与凭据。
    def disconnect(self, identifier: str, *, owner: str = "local") -> None:
        with self._lock:
            if self.persistent:
                with closing(sqlite3.connect(self.path, timeout=10)) as db, db:
                    changed = db.execute("DELETE FROM account WHERE id=? AND owner=?", (identifier, owner)).rowcount
            else:
                current = self._memory.get(identifier)
                changed = self._memory.pop(identifier) if current and current["owner"] == owner else None
        if not changed:
            raise LookupError("渠道账号不存在")

    # 通过选定的已绑定账号执行支持的发送动作。
    def send(self, identifier: str, target: str, message: str, *, owner: str = "local") -> None:
        row = self.get(identifier, owner)
        provider = PROVIDERS[row["channel"]]
        if not provider.action:
            raise ValueError("该平台当前支持账号验证，尚无发送动作")
        if not isinstance(target, str) or not target.strip() or len(target) > 200:
            raise ValueError("收件人须为 1 到 200 字符")
        limit = 2000 if provider.action == "discord" else 4000
        if not isinstance(message, str) or not message.strip() or len(message) > limit:
            raise ValueError(f"消息须为 1 到 {limit} 字符")
        send(row["channel"], self._credentials(row), target.strip(), message)

    # 读取当前用户绑定的原生账户，执行有限条数的搜索。
    def search(self, identifier: str, owner: str, query: str, limit: int) -> list[dict]:
        row = self.get(identifier, owner)
        credentials = self._credentials(row)
        return channel_readers.search(
            row["channel"], credentials.get("token", ""), query, limit, credentials=credentials,
        )

    # 从该用户的 Gmail 账号读取指定邮件正文。
    def read(self, identifier: str, owner: str, message_id: str) -> dict:
        row = self.get(identifier, owner)
        return channel_readers.read(row["channel"], self._credentials(row)["token"], message_id)
