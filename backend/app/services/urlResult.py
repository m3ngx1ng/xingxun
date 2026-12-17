from app import utils


def save_url_result(task_id, url, source, page_data=None, fetch_message=""):
    """保存URL发现结果；抓取失败的候选不覆盖已有成功记录。"""
    source = source or "unknown"
    fetched = page_data is not None
    page_data = dict(page_data or {})
    item = {
        "site": url,
        "url": url,
        "task_id": task_id,
        "fetch_failed": not fetched,
        "fetch_message": "" if fetched else (fetch_message or "页面抓取失败"),
        "title": "",
        "status_code": None,
        "content_length": 0,
    }
    parsed = utils.domain_parsed(url)
    if parsed:
        item["fld"] = parsed["fld"]
    item.update(page_data)

    query = {
        "task_id": task_id,
        "scope_id": {"$in": [None, ""]},
        "url": url,
    }
    collection = utils.conn_db("url")
    existing = collection.find_one(
        query,
        {"fetch_failed": 1, "status_code": 1, "sources": 1},
    )
    if (
        item["fetch_failed"]
        and existing
        and not existing.get("fetch_failed")
        and existing.get("status_code") is not None
    ):
        collection.update_one(
            query,
            {"$addToSet": {"sources": source}},
        )
        return

    collection.update_one(
        query,
        {
            "$set": item,
            "$setOnInsert": {"source": source},
            "$addToSet": {"sources": source},
        },
        upsert=True,
    )
