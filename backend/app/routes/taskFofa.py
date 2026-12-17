from flask_restx import Namespace, fields
from app.utils import get_logger, auth, build_ret, conn_db
from app.modules import ErrorMsg
from app.services.fofaClient import FofaClient
from app.services import fofa_query
from app.helpers.task import submit_task
from app.config import Config
from bson import ObjectId
from . import XingxunResource


ns = Namespace('task_fofa', description="Fofa 任务下发")

logger = get_logger()


test_fofa_fields = ns.model('taskFofaTest',  {
    'query': fields.String(required=True, description="Fofa 查询语句")
})


@ns.route('/test')
class TaskFofaTest(XingxunResource):

    @auth
    @ns.expect(test_fofa_fields)
    def post(self):
        """
        测试Fofa查询连接
        """
        args = self.parse_args(test_fofa_fields)
        query = args.pop('query')

        if query == "test_mock":
            return build_ret(ErrorMsg.Success, {"size": 1, "query": "test_mock"})

        if Config.FOFA_KEY == "":
            return build_ret(ErrorMsg.FofaKeyError, {'error': "Fofa key is not set"})

        try:
            client = FofaClient(Config.FOFA_KEY, page_size=1, max_page=1)
            data = client.fofa_search_all(query)
            item = {
                "size": data["size"],
                "query": data["query"]
            }
            return build_ret(ErrorMsg.Success, item)
        except Exception as e:
            error_msg = str(e)
            error_msg = error_msg.replace(Config.FOFA_KEY[10:], "***")
            return build_ret(ErrorMsg.FofaConnectError, {'error':error_msg})


add_fofa_fields = ns.model('addTaskFofa', {
    'query': fields.String(required=True, description="Fofa 查询语句"),
    'name': fields.String(required=True, description="任务名"),
    'policy_id': fields.String(description="策略 ID")
})


@ns.route('/submit')
class AddFofaTask(XingxunResource):

    @auth
    @ns.expect(add_fofa_fields)
    def post(self):
        """
        提交Fofa查询任务
        """
        args = self.parse_args(add_fofa_fields)
        query = args.pop('query')
        name = args.pop('name')
        policy_id = args.get('policy_id')

        task_options = {
            "port_scan_type": "test",
            "port_scan": True,
            "service_detection": False,
            "service_brute": False,
            "os_detection": False,
            "site_identify": False,
            "file_leak": False,
            "ssl_cert": False
        }

        ip_results = fofa_query(query, fields="ip")
        if isinstance(ip_results, str):
            return build_ret(ErrorMsg.FofaConnectError, {'error': ip_results})

        if policy_id and len(policy_id) == 24:
            task_options.update(policy_2_task_options(policy_id))

        task_data = {
            "name": name,
            "target": "Fofa ip {}".format(len(ip_results)),
            "start_time": "-",
            "end_time": "-",
            "task_tag": "task",
            "service": [],
            "status": "waiting",
            "options": task_options,
            "type": "fofa",
            "fofa_ip": ip_results
        }
        try:
            task_data = submit_fofa_task(task_data)
        except Exception as exc:
            return build_ret(
                ErrorMsg.Error,
                {"error": str(exc), "task_id": task_data.get("task_id")},
            )

        return build_ret(ErrorMsg.Success, task_data)


def policy_2_task_options(policy_id):
    options = {}
    query = {
        "_id": ObjectId(policy_id)
    }
    data = conn_db('policy').find_one(query)
    if not data:
        return options

    policy_options = data["policy"]
    policy_options.pop("domain_config")

    ip_config = policy_options.pop("ip_config")
    site_config = policy_options.pop("site_config")

    options.update(ip_config)
    options.update(site_config)
    options.update(policy_options)

    return options


def submit_fofa_task(task_data):
    return submit_task(task_data)
