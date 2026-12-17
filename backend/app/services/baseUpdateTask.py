from bson import ObjectId
from app import utils


# 用于更新任务状态
class BaseUpdateTask(object):
    def __init__(self, task_id: str):
        self.task_id = task_id

    def update_services(self, service_name: str, elapsed: float):
        elapsed = "{:.2f}".format(elapsed)
        self.update_task_field("status", service_name)
        query = {"_id": ObjectId(self.task_id)}
        update = {
            "$push": {"service": {"name": service_name, "elapsed": float(elapsed)}},
            "$set": {
                "stage_results.{}".format(service_name): {
                    "status": "success",
                    "elapsed": float(elapsed),
                },
                "last_completed_stage": service_name,
                "last_completed_at": utils.curr_date(),
            },
        }
        utils.conn_db('task').update_one(query, update)

    def update_stage_error(self, service_name: str, error):
        if not service_name:
            service_name = "unknown"
        self.update_task_field(
            "stage_results.{}".format(service_name),
            {
                "status": "error",
                "error": str(error)[:1000],
            },
        )

    def update_task_field(self, field=None, value=None):
        query = {"_id": ObjectId(self.task_id)}
        update = {"$set": {field: value}}
        utils.conn_db('task').update_one(query, update)
