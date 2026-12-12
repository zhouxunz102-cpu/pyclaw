"""多用户身份、部门与资源权限存储。"""

from __future__ import annotations

import hashlib
import hmac
import secrets
import sqlite3
import time
from contextlib import contextmanager
from pathlib import Path
from uuid import uuid4


SCHEMA = """
CREATE TABLE IF NOT EXISTS users (
    id TEXT PRIMARY KEY, name TEXT UNIQUE NOT NULL,
    admin INTEGER NOT NULL DEFAULT 0, active INTEGER NOT NULL DEFAULT 1,
    password_hash TEXT
);
CREATE TABLE IF NOT EXISTS tokens (
    id TEXT PRIMARY KEY, digest TEXT UNIQUE NOT NULL, user_id TEXT NOT NULL REFERENCES users(id),
    expires INTEGER NOT NULL
);
CREATE TABLE IF NOT EXISTS departments (id TEXT PRIMARY KEY, name TEXT UNIQUE NOT NULL);
CREATE TABLE IF NOT EXISTS members (
    department_id TEXT REFERENCES departments(id), user_id TEXT REFERENCES users(id),
    PRIMARY KEY(department_id, user_id)
);
CREATE TABLE IF NOT EXISTS resources (
    id TEXT PRIMARY KEY, parent_id TEXT REFERENCES resources(id), kind TEXT NOT NULL,
    name TEXT NOT NULL, content TEXT NOT NULL, inherit INTEGER NOT NULL
);
CREATE INDEX IF NOT EXISTS resources_parent ON resources(parent_id);
CREATE TABLE IF NOT EXISTS grants (
    resource_id TEXT REFERENCES resources(id), principal_type TEXT NOT NULL,
    principal_id TEXT NOT NULL, role TEXT NOT NULL,
    PRIMARY KEY(resource_id, principal_type, principal_id)
);
CREATE TABLE IF NOT EXISTS access_epoch (id INTEGER PRIMARY KEY, version INTEGER NOT NULL);
INSERT OR IGNORE INTO access_epoch VALUES (1, 0);
"""

PARENTS = {"document": "knowledge_base", "record": "dataset"}
KINDS = {"knowledge_base", "dataset", *PARENTS}
ROLES = {"read", "write", "manage"}
PASSWORD_ITERATIONS = 600_000
LOGIN_TOKEN_DAYS = 1

# 检查必填文本字段并限制长度。
def required_text(data: dict, key: str) -> str:
    value = data.get(key)
    if not isinstance(value, str) or not value.strip() or len(value) > 200:
        raise ValueError(f"{key} 必须是 1 到 200 字符的文本")
    return value.strip()


# 读取布尔字段，避免字符串在隐式转换时变成真值。
def flag(data: dict, key: str, default: bool) -> bool:
    value = data.get(key, default)
    if not isinstance(value, bool):
        raise ValueError(f"{key} 必须是布尔值")
    return value


# 使用每个账号独立的盐和带迭代次数的 PBKDF2 保存密码摘要。
def encode_password(password: str) -> str:
    if not isinstance(password, str) or not 12 <= len(password) <= 256:
        raise ValueError("密码长度须为 12 到 256 个字符")
    salt = secrets.token_bytes(16)
    digest = hashlib.pbkdf2_hmac("sha256", password.encode(), salt, PASSWORD_ITERATIONS)
    return f"{PASSWORD_ITERATIONS}${salt.hex()}${digest.hex()}"


# 核对密码，未找到账号时也执行相同的派生计算。
def verify_password(password: str, saved: str | None) -> bool:
    if not isinstance(password, str) or not 12 <= len(password) <= 256:
        return False
    if saved:
        iterations, salt, digest = saved.split("$")
        rounds, salt_bytes, expected = int(iterations), bytes.fromhex(salt), bytes.fromhex(digest)
    else:
        rounds, salt_bytes, expected = PASSWORD_ITERATIONS, bytes(16), bytes(32)
    entered = hashlib.pbkdf2_hmac("sha256", password.encode(), salt_bytes, rounds)
    return hmac.compare_digest(entered, expected) and saved is not None


class AccessStore:
    """通过 SQLite 统一管理身份、部门、知识库和数据集。"""

    # 创建权限数据库及其表结构。
    def __init__(self, path: Path):
        self.path = path
        path.parent.mkdir(parents=True, exist_ok=True)
        with self.connection() as db:
            db.executescript(SCHEMA)
        with self.connection(write=True) as db:
            columns = {row["name"] for row in db.execute("PRAGMA table_info(users)")}
            if "password_hash" not in columns:
                db.execute("ALTER TABLE users ADD COLUMN password_hash TEXT")

    # 打开一个读取快照或写事务，并在退出时释放连接。
    @contextmanager
    def connection(self, *, write: bool = False):
        db = sqlite3.connect(self.path, timeout=15, isolation_level=None)
        db.row_factory = sqlite3.Row
        db.execute("PRAGMA foreign_keys=ON")
        db.execute("BEGIN IMMEDIATE" if write else "BEGIN")
        try:
            yield db
            db.commit()
        except BaseException:
            db.rollback()
            raise
        finally:
            db.close()

    # 根据令牌哈希读取启用的用户和当前权限版本。
    def authenticate(self, token: str) -> dict | None:
        if not token:
            return None
        digest = hashlib.sha256(token.encode()).hexdigest()
        with self.connection() as db:
            row = db.execute(
                "SELECT u.id,u.name,u.admin,u.active,a.version FROM users u JOIN tokens t ON t.user_id=u.id "
                "CROSS JOIN access_epoch a WHERE t.digest=? AND t.expires>? AND u.active=1",
                (digest, int(time.time())),
            ).fetchone()
            return dict(row) if row else None

    # 创建首个管理员，仅允许本机操作员执行。
    def bootstrap(self, name: str, password: str | None = None) -> dict:
        digest = encode_password(password) if password is not None else None
        with self.connection(write=True) as db:
            if db.execute("SELECT 1 FROM users WHERE admin=1").fetchone():
                raise ValueError("管理员已初始化")
            user_id = uuid4().hex
            db.execute("INSERT INTO users (id,name,admin,password_hash) VALUES (?,?,1,?)",
                       (user_id, name, digest))
            return self._issue_token(db, user_id, 30)

    # 创建无部门和资源权限的新账号，并在同一事务中自动签发个人令牌。
    def register(self, data: dict) -> dict:
        name = required_text(data, "name")
        digest = encode_password(data.get("password"))
        with self.connection(write=True) as db:
            user_id = uuid4().hex
            db.execute("INSERT INTO users (id,name,password_hash) VALUES (?,?,?)", (user_id, name, digest))
            return self._issue_token(db, user_id, LOGIN_TOKEN_DAYS)

    # 验证启用账号的密码，每次登录签发独立的短期令牌。
    def login(self, data: dict) -> dict:
        name = required_text(data, "name")
        with self.connection() as db:
            row = db.execute("SELECT id,password_hash FROM users WHERE name=? AND active=1", (name,)).fetchone()
        digest = row["password_hash"] if row else None
        if not verify_password(data.get("password"), digest):
            raise PermissionError("账号或密码不正确")
        with self.connection(write=True) as db:
            current = db.execute(
                "SELECT password_hash FROM users WHERE id=? AND active=1", (row["id"],)
            ).fetchone()
            if not current or current["password_hash"] != digest:
                raise PermissionError("账号或密码不正确")
            return self._issue_token(db, row["id"], LOGIN_TOKEN_DAYS)

    # 为已有账号设置或重置密码，并撤销该账号以前签发的令牌。
    def set_password(self, name: str, password: str) -> None:
        digest = encode_password(password)
        with self.connection(write=True) as db:
            row = db.execute("SELECT id FROM users WHERE name=?", (name,)).fetchone()
            if not row:
                raise LookupError("账号不存在")
            db.execute("UPDATE users SET password_hash=? WHERE id=?", (digest, row["id"]))
            db.execute("DELETE FROM tokens WHERE user_id=?", (row["id"],))

    # 由具有本机数据目录权限的操作员重新签发管理员令牌。
    def recover_admin_token(self, name: str, days: int) -> dict:
        with self.connection(write=True) as db:
            row = db.execute(
                "SELECT id FROM users WHERE name=? AND admin=1 AND active=1", (name,)
            ).fetchone()
            if not row:
                raise LookupError("启用的管理员不存在")
            return self._issue_token(db, row["id"], days)

    # 校验用户和有效期，签发一枚只返回一次明文的令牌。
    def _issue_token(self, db, user_id: str, days: int) -> dict:
        if type(days) is not int or not 1 <= days <= 365:
            raise ValueError("days 必须是 1 到 365 的整数")
        self._actor(db, user_id)
        db.execute("DELETE FROM tokens WHERE user_id=? AND expires<=?", (user_id, int(time.time())))
        token_id = uuid4().hex
        secret = secrets.token_urlsafe(32)
        expires = int(time.time()) + days * 86400
        db.execute("INSERT INTO tokens VALUES (?,?,?,?)",
                   (token_id, hashlib.sha256(secret.encode()).hexdigest(), user_id, expires))
        return {"id": token_id, "user_id": user_id, "token": secret, "expires": expires}

    # 读取活跃用户，并在需要时校验管理员身份。
    def _actor(self, db, user_id: str, *, admin: bool = False):
        user = db.execute("SELECT * FROM users WHERE id=? AND active=1", (user_id,)).fetchone()
        if not user or (admin and not user["admin"]):
            raise PermissionError("没有操作权限")
        return user

    # 提升权限版本，使下次对话使用新的历史隔离区。
    def _invalidate(self, db) -> None:
        db.execute("UPDATE access_epoch SET version=version+1 WHERE id=1")

    # 查询用户、部门、成员或令牌元数据。
    def directory(self, actor: str, collection: str) -> list[dict]:
        queries = {
            "users": "SELECT id,name,admin,active FROM users ORDER BY name",
            "departments": "SELECT id,name FROM departments ORDER BY name",
            "members": "SELECT department_id,user_id FROM members",
            "tokens": "SELECT id,user_id,expires FROM tokens ORDER BY expires",
        }
        with self.connection() as db:
            self._actor(db, actor, admin=True)
            return [dict(row) for row in db.execute(queries[collection])]

    # 创建账号和部门，或管理成员关系、账号状态与令牌。
    def administer(self, actor: str, collection: str, data: dict) -> dict:
        with self.connection(write=True) as db:
            self._actor(db, actor, admin=True)
            if collection in {"users", "departments"}:
                identifier = uuid4().hex
                name = required_text(data, "name")
                sql = ("INSERT INTO users (id,name) VALUES (?,?)" if collection == "users"
                       else "INSERT INTO departments (id,name) VALUES (?,?)")
                db.execute(sql, (identifier, name))
                return {"id": identifier, "name": name}
            if collection == "tokens":
                return self._issue_token(db, required_text(data, "user_id"), data.get("days", 30))
            if collection == "revoke_token":
                deleted = db.execute("DELETE FROM tokens WHERE id=?", (required_text(data, "id"),))
                return {"ok": bool(deleted.rowcount)}
            user_id = required_text(data, "user_id")
            if collection == "members":
                department = required_text(data, "department_id")
                if flag(data, "enabled", True):
                    db.execute("INSERT OR IGNORE INTO members VALUES (?,?)", (department, user_id))
                else:
                    deleted = db.execute(
                        "DELETE FROM members WHERE department_id=? AND user_id=?", (department, user_id)
                    )
                    if deleted.rowcount:
                        self._invalidate(db)
            elif collection == "user_status":
                active = flag(data, "active", True)
                if actor == user_id and not active:
                    raise ValueError("不能停用当前管理员")
                if not db.execute("UPDATE users SET active=? WHERE id=?", (active, user_id)).rowcount:
                    raise LookupError("用户不存在")
                if not active:
                    self._invalidate(db)
            else:
                raise LookupError("未知管理操作")
            return {"ok": True}

    # 在同一个读取快照内取得有指定权限的资源 ID。
    def _allowed(self, db, actor: str, operation: str) -> set[str]:
        if self._actor(db, actor)["admin"]:
            return {row[0] for row in db.execute("SELECT id FROM resources")}
        accepted = {"read": ("read", "write", "manage"), "write": ("write", "manage"),
                    "manage": ("manage",)}[operation]
        placeholders = ",".join("?" for _ in accepted)
        rows = db.execute(
            "WITH direct AS (SELECT resource_id FROM grants WHERE "
            f"role IN ({placeholders}) AND ((principal_type='user' AND principal_id=?) OR "
            "(principal_type='department' AND principal_id IN "
            "(SELECT department_id FROM members WHERE user_id=?)))) "
            "SELECT resource_id FROM direct UNION "
            "SELECT id FROM resources WHERE inherit=1 AND parent_id IN (SELECT resource_id FROM direct)",
            (*accepted, actor, actor),
        )
        return {row[0] for row in rows}

    # 返回有权访问的资源，未知资源和不可见资源均返回同一种错误。
    def _resource(self, db, actor: str, resource_id: str, operation: str = "read"):
        if resource_id not in self._allowed(db, actor, operation):
            raise LookupError("资源不存在或不可访问")
        return db.execute("SELECT * FROM resources WHERE id=?", (resource_id,)).fetchone()

    # 创建知识库、数据集、文档或数据记录。
    def create(self, actor: str, data: dict) -> dict:
        kind = required_text(data, "kind")
        name = required_text(data, "name")
        if kind not in KINDS:
            raise ValueError("无效资源类型")
        parent_id = required_text(data, "parent_id") if kind in PARENTS else None
        content = data.get("content", "")
        if not isinstance(content, str):
            raise ValueError("content 必须是文本")
        inherit = flag(data, "inherit", True)
        resource_id = uuid4().hex
        with self.connection(write=True) as db:
            if parent_id:
                parent = self._resource(db, actor, parent_id, "write")
                if parent["kind"] != PARENTS[kind]:
                    raise ValueError("父资源类型不匹配")
                if not inherit:
                    self._resource(db, actor, parent_id, "manage")
            else:
                self._actor(db, actor, admin=True)
            db.execute("INSERT INTO resources VALUES (?,?,?,?,?,?)",
                       (resource_id, parent_id, kind, name, content, inherit))
        return {"id": resource_id}

    # 更新资源内容，修改继承设置时要求管理权限。
    def update(self, actor: str, resource_id: str, data: dict) -> dict:
        with self.connection(write=True) as db:
            row = self._resource(db, actor, resource_id, "manage" if "inherit" in data else "write")
            name = required_text(data, "name") if "name" in data else row["name"]
            content = data.get("content", row["content"])
            if not isinstance(content, str):
                raise ValueError("content 必须是文本")
            inherit = flag(data, "inherit", bool(row["inherit"]))
            db.execute("UPDATE resources SET name=?,content=?,inherit=? WHERE id=?",
                       (name, content, inherit, resource_id))
            if row["inherit"] and not inherit:
                self._invalidate(db)
        return {"id": resource_id}

    # 为指定用户或部门设置资源角色，空角色表示撤销。
    def grant(self, actor: str, resource_id: str, data: dict) -> dict:
        principal_type = required_text(data, "principal_type")
        principal_id = required_text(data, "principal_id")
        role = data.get("role")
        if principal_type not in {"user", "department"} or (
            role is not None and (not isinstance(role, str) or role not in ROLES)
        ):
            raise ValueError("无效授权主体或角色")
        with self.connection(write=True) as db:
            self._resource(db, actor, resource_id, "manage")
            table = "users" if principal_type == "user" else "departments"
            if not db.execute(f"SELECT 1 FROM {table} WHERE id=?", (principal_id,)).fetchone():
                raise LookupError("授权主体不存在")
            if role is None:
                deleted = db.execute(
                    "DELETE FROM grants WHERE resource_id=? AND principal_type=? AND principal_id=?",
                    (resource_id, principal_type, principal_id),
                )
                if deleted.rowcount:
                    self._invalidate(db)
            else:
                db.execute("INSERT OR REPLACE INTO grants VALUES (?,?,?,?)",
                           (resource_id, principal_type, principal_id, role))
        return {"ok": True}

    # 列出指定资源的直接授权供有管理权限的用户检查。
    def permissions(self, actor: str, resource_id: str) -> list[dict]:
        with self.connection() as db:
            self._resource(db, actor, resource_id, "manage")
            rows = db.execute(
                "SELECT principal_type,principal_id,role FROM grants WHERE resource_id=? "
                "ORDER BY principal_type,principal_id", (resource_id,)
            )
            return [dict(row) for row in rows]

    # 读取单个已授权的文档、数据记录或容器。
    def read(self, actor: str, resource_id: str) -> dict:
        with self.connection() as db:
            return dict(self._resource(db, actor, resource_id))

    # 在授权范围内列出或搜索数据，按需导出同样范围的完整内容。
    def find(self, actor: str, *, query: str = "", parent_id: str | None = None,
             export: bool = False, searchable: bool = False, version: int | None = None) -> list[dict]:
        with self.connection() as db:
            current = db.execute("SELECT version FROM access_epoch WHERE id=1").fetchone()[0]
            if version is not None and version != current:
                raise PermissionError("权限已更新，请重新发起对话")
            allowed = self._allowed(db, actor, "read")
            if parent_id is not None and parent_id not in allowed:
                raise LookupError("资源不存在或不可访问")
            db.execute("CREATE TEMP TABLE visible (id TEXT PRIMARY KEY)")
            db.executemany("INSERT INTO visible VALUES (?)", ((item,) for item in allowed))
            search = query.strip().casefold()
            db.create_function("casefold", 1, str.casefold)
            sql = (
                "SELECT r.* FROM resources r JOIN visible v ON r.id=v.id "
                "WHERE (? IS NULL OR r.parent_id=?) "
                "AND (?=0 OR r.kind IN ('document','record')) "
                "AND (?='' OR instr(casefold(r.name),?) OR instr(casefold(r.content),?)) "
                "ORDER BY r.name,r.id"
            )
            args = (parent_id, parent_id, searchable, search, search, search)
            if not export:
                sql += " LIMIT 100"
            results = [dict(row) for row in db.execute(sql, args)]
            if not export:
                for row in results:
                    if searchable:
                        content = row.pop("content")
                        at = max(0, content.casefold().find(search) - 80) if search else 0
                        row["excerpt"] = content[at:at + 500]
                    else:
                        row.pop("content")
            return results
