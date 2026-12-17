def build_task_data_query(task_id, extra=None):
    """构建仅匹配任务原始结果的查询条件。

    资产组数据与任务数据共用同一 MongoDB 集合，资产组副本通过
    scope_id 区分。按 task_id 查询任务详情时必须排除这些副本。
    """
    query = {
        "task_id": task_id,
        "scope_id": {"$in": [None, ""]},
    }
    if extra:
        query.update(extra)
    return query


def build_task_scope_data_query(task_id, extra=None):
    """构建仅匹配已同步到资产组的数据查询条件。"""
    query = {
        "task_id": task_id,
        "scope_id": {"$exists": True, "$nin": [None, ""]},
    }
    if extra:
        query.update(extra)
    return query
