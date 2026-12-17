from app import utils


def get_url_by_task_id(task_id):
    query = utils.build_task_data_query(task_id)
    query["fetch_failed"] = {"$ne": True}
    items = utils.conn_db('url').distinct("url", query)
    return list(items)
