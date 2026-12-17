import requests
from app import utils
from app.config import Config
from app.modules import TaskStatus

from app.tasks.task_control import (
    is_task_run_active,
    store_assets_for_run,
    update_task_run,
)

logger = utils.get_logger()


def _fetch_icp_assets(query_type, target, timeout=30):
    url = f"http://icp_query:16181/query/{query_type}"
    payload = {"search": target}
    proxy_url = (Config.COMPANY_QUERY_PROXY_URL or "").strip()
    if proxy_url:
        payload["proxy"] = proxy_url

    response = requests.post(
        url,
        json=payload,
        timeout=timeout,
        proxies={"http": None, "https": None},
    )
    response.raise_for_status()
    data = response.json()

    if data.get("code") != 200:
        return data, []

    params = data.get("params", {})
    asset_list = params.get("list", []) if isinstance(params, dict) else params
    all_assets = list(asset_list) if isinstance(asset_list, list) else []

    return data, all_assets


def run_icp_task(options):
    task_id = options.get("task_id")
    target = options.get("target")
    run_id = options.get("run_id")
    query_types = options.get("query_type", ["web"])
    if isinstance(query_types, str):
        query_types = [query_types]
    
    # 1. 更新任务状态为进行中
    if not is_task_run_active(task_id, run_id):
        return
    update_task_run(
        task_id,
        run_id,
        {"$set": {"status": "running", "start_time": utils.curr_date()}},
    )
    
    total_assets = 0
    error_msg = []
    counts = {"web": 0, "app": 0, "mapp": 0, "kapp": 0}
    
    for qt in query_types:
        if not is_task_run_active(task_id, run_id):
            return
        logger.info(f"Start ICP query for {target}, type={qt}")
        
        try:
            data, asset_list = _fetch_icp_assets(qt, target)
            
            if data.get("code") == 200:
                # 3. 存储资产
                if asset_list and isinstance(asset_list, list):
                    stored_count = store_assets_for_run(
                        task_id, run_id, qt, asset_list
                    )
                    if stored_count is None:
                        return
                    total_assets += stored_count
                    if qt in counts:
                        counts[qt] = stored_count
            else:
                msg = data.get("msg", "Unknown error")
                error_msg.append(f"[{qt}] {msg}")
                logger.error(f"ICP Query error for {qt}: {data}")
                
        except Exception as e:
            logger.error(f"ICP Query exception for {qt}: {e}")
            error_msg.append(f"[{qt}] {str(e)}")
            
    # 4. 更新任务状态和统计
    if error_msg and total_assets == 0:
        # 全部失败
        update_data = {
            "$set": {
                "status": TaskStatus.ERROR, 
                "end_time": utils.curr_date(),
                "error_msg": "; ".join(error_msg),
                "statistic": {
                    "asset_cnt": 0,
                    "web_cnt": 0,
                    "app_cnt": 0,
                    "mapp_cnt": 0,
                    "kapp_cnt": 0
                }
            }
        }
    else:
        # 成功或部分成功
        update_data = {
            "$set": {
                "status": TaskStatus.DONE, 
                "end_time": utils.curr_date(),
                "statistic": {
                    "asset_cnt": total_assets,
                    "web_cnt": counts["web"],
                    "app_cnt": counts["app"],
                    "mapp_cnt": counts["mapp"],
                    "kapp_cnt": counts["kapp"]
                }
            }
        }
        if error_msg:
            update_data["$set"]["error_msg"] = "; ".join(error_msg)
            
    if not is_task_run_active(task_id, run_id):
        return
    update_task_run(task_id, run_id, update_data)
    logger.info(f"ICP query task {task_id} completed.")
