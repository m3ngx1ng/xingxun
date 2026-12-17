from datetime import datetime, timedelta

from app.utils.conn import conn_db


TTL_INDEX_NAME = "syslog_created_at_ttl"


def ensure_syslog_retention(retention_days):
    """创建或更新页面日志TTL索引，并立即清理已超过期限的日志。"""
    retention_days = max(1, int(retention_days))
    expire_seconds = retention_days * 24 * 60 * 60
    collection = conn_db("syslog")
    expected_key = [("created_at", 1)]
    index_ready = False

    for index in collection.list_indexes():
        key = list(index.get("key", {}).items())
        if key != expected_key:
            continue
        if index.get("expireAfterSeconds") == expire_seconds:
            index_ready = True
            continue
        collection.drop_index(index["name"])

    if not index_ready:
        collection.create_index(
            expected_key,
            name=TTL_INDEX_NAME,
            expireAfterSeconds=expire_seconds,
            background=True,
        )

    cutoff = datetime.now() - timedelta(days=retention_days)
    result = collection.delete_many({
        "$or": [
            {"created_at": {"$lt": cutoff}},
            {
                "created_at": {"$exists": False},
                "create_time": {"$lt": cutoff.strftime("%Y-%m-%d %H:%M:%S")},
            },
        ]
    })
    return result.deleted_count
