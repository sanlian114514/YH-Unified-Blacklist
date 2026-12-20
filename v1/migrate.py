"""将旧版 SQLite 和早期迁移产生的嵌套键转换为统一的黑名单记录。"""
from contextlib import closing
from datetime import datetime
from pathlib import Path
import sqlite3
import time

LEGACY_DB = Path(__file__).resolve().parents[1] / "blacklist.db"
MIGRATION_FLAG = "__v1_flat_import_done__"


def record_key(uid, category):
    return f"b:{uid}:{category}"


def _timestamp(value):
    if value is None:
        return time.time()
    if isinstance(value, (int, float)):
        return float(value)
    return datetime.fromisoformat(value).timestamp()


def _import_sqlite(data, updates):
    # 旧标记可能仅代表启动时自动创建过空库，不能据此跳过导入。
    if data.get(MIGRATION_FLAG) or not LEGACY_DB.is_file():
        return
    with closing(sqlite3.connect(f"{LEGACY_DB.as_uri()}?mode=ro", uri=True)) as db:
        if not db.execute("SELECT 1 FROM sqlite_master WHERE type='table'").fetchone():
            return
        rows = db.execute("SELECT userid, username, reason, operator, created_at FROM blacklist")
        has_records = False
        for uid, name, reason, operator, created in rows:
            has_records = True
            uid = str(uid)
            key = record_key(uid, "default")
            if key not in data and key not in updates:
                updates[key] = {
                    "user_id": uid, "user_name": name or "", "category": "default",
                    "reason": reason or "", "operator": str(operator or ""),
                    "created_at": _timestamp(created),
                }
        tokens = {token: str(bot) for token, bot in db.execute("SELECT token, botid FROM token") if token}
        if tokens:
            updates["token"] = tokens | (data.get("token") or {})
        if tokens or has_records:
            updates[MIGRATION_FLAG] = True


def migrate_from_v1(storage):
    data = storage.get_multi(storage.keys())
    updates = {}
    obsolete = []
    for uid, value in data.items():
        if not uid.isdecimal() or not isinstance(value, dict):
            continue
        record = value.get("default")
        if not isinstance(record, dict) or record.get("user_id") != uid or record.get("category") != "default":
            continue
        key = record_key(uid, "default")
        if key not in data:
            updates[key] = record
        if len(value) == 1:
            obsolete.append(uid)
        else:
            updates[uid] = {k: v for k, v in value.items() if k != "default"}

    _import_sqlite(data, updates)
    if updates or obsolete:
        with storage.transaction():
            for key, value in updates.items():
                if not storage.set(key, value):
                    raise RuntimeError(f"迁移写入失败：{key}")
            for key in obsolete:
                if not storage.delete(key):
                    raise RuntimeError(f"迁移清理失败：{key}")
        data.update(updates)
    return data
