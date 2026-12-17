from app import utils


def _domain_value(item):
    if isinstance(item, dict):
        return str(item.get("domain", "")).strip().lower()
    if hasattr(item, "domain"):
        return str(item.domain).strip().lower()
    return str(item).strip().lower()


def add_domain_sources(task_id, domains, source):
    """给任务中已存在的域名补充发现来源，不创建未解析成功的记录。"""
    domain_values = sorted({
        _domain_value(item) for item in domains if _domain_value(item)
    })
    if not domain_values or not source:
        return

    utils.conn_db("domain").update_many(
        {
            "task_id": task_id,
            "scope_id": {"$in": [None, ""]},
            "domain": {"$in": domain_values},
        },
        {"$addToSet": {"sources": source}},
    )


def save_domain_results(task_id, domain_info_list, source):
    """按任务和域名归并结果，并保留全部发现来源。"""
    if not source:
        source = "unknown"

    for domain_info_obj in domain_info_list:
        data = domain_info_obj.dump_json(flag=False)
        domain = data.get("domain", "").strip().lower()
        if not domain:
            continue

        data["domain"] = domain
        data["task_id"] = task_id
        parsed = utils.domain_parsed(domain)
        if parsed:
            data["fld"] = parsed["fld"]

        query = {
            "task_id": task_id,
            "scope_id": {"$in": [None, ""]},
            "domain": domain,
        }
        collection = utils.conn_db("domain")
        existing = collection.find_one(
            query,
            {"resolve_failed": 1, "ips": 1},
        )

        # 只允许从解析失败升级为成功，不允许短暂DNS超时覆盖有效记录。
        if (
            data.get("resolve_failed")
            and existing
            and not existing.get("resolve_failed")
            and existing.get("ips")
        ):
            collection.update_one(
                query,
                {"$addToSet": {"sources": source}},
            )
            continue

        collection.update_one(
            query,
            {
                "$set": data,
                "$setOnInsert": {"source": source},
                "$addToSet": {"sources": source},
            },
            upsert=True,
        )
