import hashlib
import json
import re

from bson import ObjectId

from app import utils
from app.modules import TaskStatus


def is_task_run_active(task_id, run_id=None):
    """确认任务仍存在、未停止，并且仍是当前运行代次。"""
    if not task_id or not run_id:
        return False
    try:
        task = utils.conn_db("icp_task").find_one({"_id": ObjectId(task_id)})
    except Exception:
        return False

    if not task or task.get("status") == TaskStatus.STOP:
        return False
    if task.get("run_id") != run_id:
        return False
    return True


def update_task_run(task_id, run_id, update):
    """只允许当前运行代次更新任务，防止旧Worker覆盖重启后的状态。"""
    if not task_id or not run_id:
        return None
    query = {"_id": ObjectId(task_id), "run_id": run_id}
    return utils.conn_db("icp_task").update_one(query, update)


def store_assets_for_run(task_id, run_id, query_type, assets):
    """批量保存资产；若保存期间任务已停止或重启，则回滚本代次数据。"""
    if not assets:
        return 0
    if not is_task_run_active(task_id, run_id):
        return None

    documents = []
    for asset in assets:
        item = dict(asset)
        item["task_id"] = task_id
        item["run_id"] = run_id
        item["query_type"] = query_type
        documents.append(item)

    utils.conn_db("icp_asset").insert_many(documents)

    if not is_task_run_active(task_id, run_id):
        utils.conn_db("icp_asset").delete_many(
            {"task_id": task_id, "run_id": run_id}
        )
        return None
    return len(documents)


def _normalized_text(value):
    return re.sub(r"\s+", "", str(value or "")).strip().lower()


def build_asset_merge_key(query_type, asset):
    """生成跨数据源稳定去重键。"""
    key_fields = {
        "web": ("ym", "domain", "liscense", "mainLicence"),
        "app": ("name", "serviceName", "serviceLicence"),
        "mapp": ("serviceName", "name", "serviceFilingNumber"),
        "kapp": ("serviceName", "name", "serviceFilingNumber"),
        "trademark": ("regNo", "tmName"),
        "invest": ("name", "company_id"),
        "phone": ("phone",),
        "email": ("email",),
        "wechat": ("publicNum", "title"),
        "weibo": ("href", "name"),
    }
    values = []
    for field in key_fields.get(query_type, ("name", "id")):
        value = asset.get(field)
        if value not in (None, ""):
            normalized = _normalized_text(value)
            if query_type == "phone":
                normalized = re.sub(r"[^0-9+]", "", normalized)
            values.append(normalized)
            break
    if values:
        raw_key = "{}:{}".format(query_type, values[0])
    else:
        raw_key = "{}:{}".format(
            query_type,
            json.dumps(asset, sort_keys=True, ensure_ascii=False, default=str),
        )
    return hashlib.sha256(raw_key.encode("utf-8")).hexdigest()


def store_merged_assets_for_run(task_id, run_id, query_type, provider, assets):
    """按资产特征跨数据源合并，同时保留各数据源原始记录。"""
    if not assets:
        return 0
    if not is_task_run_active(task_id, run_id):
        return None

    changed = 0
    collection = utils.conn_db("icp_asset")
    for asset in assets:
        if not is_task_run_active(task_id, run_id):
            collection.delete_many({"task_id": task_id, "run_id": run_id})
            return None

        item = dict(asset)
        raw = item.pop("_provider_raw", dict(asset))
        merge_key = build_asset_merge_key(query_type, item)
        public_fields = {
            key: value
            for key, value in item.items()
            if value not in (None, "", [], {})
        }
        update = {
            "$setOnInsert": {
                "task_id": task_id,
                "run_id": run_id,
                "query_type": query_type,
                "merge_key": merge_key,
            },
            "$set": {
                **public_fields,
                "provider_data.{}".format(provider): raw,
            },
            "$addToSet": {"sources": provider},
        }
        result = collection.update_one(
            {
                "task_id": task_id,
                "run_id": run_id,
                "query_type": query_type,
                "merge_key": merge_key,
            },
            update,
            upsert=True,
        )
        if result.upserted_id is not None or result.modified_count:
            changed += 1

    if not is_task_run_active(task_id, run_id):
        collection.delete_many({"task_id": task_id, "run_id": run_id})
        return None
    return changed
