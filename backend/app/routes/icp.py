from flask_restx import Namespace, fields
from app.utils import get_logger, auth, build_ret, curr_date, conn_db
from app.modules import TaskStatus, ErrorMsg
from . import XingxunResource, get_xingxun_parser, base_query_fields
from app import celerytask
import bson
import html
import re
import uuid

ns = Namespace('icp', description="ICP 备案查询")
logger = get_logger()

# 基础搜索字段
base_search_icp_task_fields = {
    'name': fields.String(required=False, description="任务名"),
    'target': fields.String(description="公司名称"),
    'status': fields.String(description="任务状态"),
    'query_type': fields.String(description="查询类型"),
    '_id': fields.String(description="任务ID")
}
base_search_icp_task_fields.update(base_query_fields)
search_icp_task_fields = ns.model('SearchIcpTask', base_search_icp_task_fields)

# 新建任务参数
add_icp_task_fields = ns.model('AddIcpTask', {
    'name': fields.String(required=True, example="腾讯备案查询", description="任务名"),
    'target': fields.String(required=True, example="深圳市腾讯计算机系统有限公司", description="目标公司"),
    'query_type': fields.List(fields.String, required=True, example=["web", "app"], description="查询类型列表(web/app/mapp/kapp)")
})

add_company_task_fields = ns.model('AddCompanyTask', {
    'name': fields.String(required=True, example="腾讯企业查询", description="任务名"),
    'riskbird_entid': fields.String(required=False, description="兼容手动提交的风鸟企业ID"),
    'company_name': fields.String(required=False, description="目标公司名称"),
    'providers': fields.List(fields.String, required=False, description="数据源列表，仅支持 riskbird"),
    'provider_ids': fields.Raw(required=False, description="各数据源企业ID"),
    'query_type': fields.List(fields.String, required=True, example=["invest", "trademark", "web", "phone", "email"], description="查询类型列表")
})

ICP_QUERY_TYPES = {"web", "app", "mapp", "kapp"}
RISKBIRD_QUERY_TYPES = {"invest", "trademark", "web", "app", "mapp", "kapp", "phone", "email"}
COMPANY_QUERY_TYPES = RISKBIRD_QUERY_TYPES
COMPANY_PROVIDERS = {"riskbird"}


def _provider_config_status(provider):
    from app.config import Config

    if provider != "riskbird":
        return {
            "enabled": False,
            "valid": False,
            "message": "不支持的企业数据源",
            "supported_types": [],
        }
    enabled = bool(Config.RISKBIRD_ENABLED)
    configured = bool(Config.RISKBIRD_TOKEN)
    message = "风鸟 Token 已配置" if configured else "未配置风鸟 Cookie Token"
    if not enabled:
        message = "数据源未启用"
    return {
        "enabled": enabled,
        "valid": enabled and configured,
        "message": message,
        "supported_types": sorted(RISKBIRD_QUERY_TYPES),
    }


def _normalize_company_name(value):
    return re.sub(r"[\s()（）\[\]【】]", "", _clean_company_name(value)).lower()


def _clean_company_name(value):
    value = re.sub(r"<[^>]+>", "", str(value or ""))
    return html.unescape(value).strip()


def _normalize_company_asset(item):
    """兼容接入字段修正前已经保存的风鸟小程序数据。"""
    if item.get("query_type") not in {"mapp", "kapp"}:
        return item
    riskbird = ((item.get("provider_data") or {}).get("riskbird") or {})
    service_name = (
        item.get("serviceName")
        or item.get("name")
        or riskbird.get("servicename")
        or riskbird.get("serviceName")
    )
    filing_number = (
        item.get("serviceFilingNumber")
        or riskbird.get("icpnumS")
        or riskbird.get("icpnum")
    )
    if service_name:
        item["name"] = item.get("name") or service_name
        item["serviceName"] = service_name
    if filing_number:
        item["serviceFilingNumber"] = filing_number
    return item


def dispatch_query_task(task_id, run_id, celery_task, options):
    """下发查询任务；失败时保留可见的错误任务记录。"""
    try:
        celery_result = celery_task.delay(options=options)
    except Exception as exc:
        logger.exception(exc)
        conn_db('icp_task').update_one(
            {"_id": bson.ObjectId(task_id), "run_id": run_id},
            {"$set": {
                "status": TaskStatus.ERROR,
                "end_time": curr_date(),
                "error_msg": f"任务下发失败: {exc}",
            }},
        )
        return str(exc)

    try:
        conn_db('icp_task').update_one(
            {"_id": bson.ObjectId(task_id), "run_id": run_id},
            {"$set": {"celery_id": str(celery_result)}},
        )
    except Exception as exc:
        logger.warning("查询任务已下发，但 Celery ID 回写失败: %s", exc)
    return None


@ns.route('/task')
class IcpTask(XingxunResource):
    parser = get_xingxun_parser(search_icp_task_fields, location='args')

    @auth
    @ns.expect(parser)
    def get(self):
        """
        获取 ICP 任务列表
        """
        args = self.parser.parse_args()
        data = self.build_data(args=args, collection='icp_task')
        return data

    @auth
    @ns.expect(add_icp_task_fields)
    def post(self):
        """
        新建 ICP 查询任务
        """
        args = self.parse_args(add_icp_task_fields)
        name = args.get('name')
        target = args.get('target')
        query_type = args.get('query_type')
        if not query_type or not set(query_type).issubset(ICP_QUERY_TYPES):
            return build_ret("查询类型不合法", {})

        task_data = {
            "name": name,
            "target": target,
            "query_type": query_type,
            "task_type": "icp",
            "run_id": uuid.uuid4().hex,
            "status": TaskStatus.WAITING,
            "start_time": curr_date(),
            "end_time": "-",
            "statistic": {
                "asset_cnt": 0
            }
        }

        # 存入数据库
        conn = conn_db('icp_task')
        result = conn.insert_one(task_data)
        task_id = str(result.inserted_id)

        # 异步调度 celery
        options = {
            "task_id": task_id,
            "target": target,
            "query_type": query_type,
            "run_id": task_data["run_id"],
        }

        # 将任务发给 celery
        error = dispatch_query_task(
            task_id,
            task_data["run_id"],
            celerytask.icp_query_task,
            options,
        )
        if error:
            return build_ret(ErrorMsg.Error, {"task_id": task_id, "error": error})

        return build_ret(ErrorMsg.Success, {"task_id": task_id})


@ns.route('/company_provider_check')
class CompanyProviderCheck(XingxunResource):
    @auth
    def get(self):
        """返回风鸟数据源的配置与连通状态。"""
        from app.services.riskbirdClient import RiskbirdClient

        status = _provider_config_status("riskbird")
        if status["valid"]:
            try:
                valid, message = RiskbirdClient().check_token()
                status["valid"] = bool(valid)
                status["message"] = message
            except Exception as exc:
                status["valid"] = False
                status["message"] = "校验异常: {}".format(exc)
        return build_ret(ErrorMsg.Success, {"providers": {"riskbird": status}})


company_search_fields = ns.model('CompanySearch', {
    'keyword': fields.String(required=True, description="企业名称关键字")
})


@ns.route('/company_search')
class CompanySearch(XingxunResource):
    parser = get_xingxun_parser(company_search_fields, location='args')

    @auth
    @ns.expect(parser)
    def get(self):
        args = self.parser.parse_args()
        keyword = (args.get("keyword") or "").strip()
        if not keyword:
            return build_ret("企业名称不能为空", {})

        status = _provider_config_status("riskbird")
        if not status["valid"]:
            return build_ret("企业搜索失败: {}".format(status["message"]), {})

        from app.services.riskbirdClient import RiskbirdClient

        try:
            items = RiskbirdClient().search_company(keyword)
        except Exception as exc:
            logger.error("风鸟企业搜索失败: %s", exc)
            return build_ret("企业搜索失败: {}".format(exc), {})

        merged = {}
        for item in items or []:
            name = _clean_company_name(item.get("name"))
            provider_id = item.get("entid")
            if not name or not provider_id:
                continue
            merge_key = _normalize_company_name(name)
            entry = merged.setdefault(merge_key, {
                "key": merge_key,
                "name": name,
                "providers": ["riskbird"],
                "provider_ids": {},
                "status": item.get("status"),
            })
            entry["provider_ids"]["riskbird"] = str(provider_id)
            if not entry.get("status") and item.get("status"):
                entry["status"] = item.get("status")

        return build_ret(ErrorMsg.Success, {
            "items": list(merged.values()),
            "errors": [],
        })


@ns.route('/company_task')
class CompanyTask(XingxunResource):
    @auth
    @ns.expect(add_company_task_fields)
    def post(self):
        """
        新建企业资产查询任务（风鸟）
        """
        args = self.parse_args(add_company_task_fields)
        name = args.get('name')
        providers = args.get('providers') or ['riskbird']
        provider_ids = args.get('provider_ids') or {}
        if not isinstance(provider_ids, dict):
            return build_ret("企业数据源ID格式不合法", {})
        riskbird_entid = str(provider_ids.get('riskbird') or args.get('riskbird_entid') or '')
        provider_ids = {"riskbird": riskbird_entid} if riskbird_entid else {}
        company_name = (args.get('company_name') or '').strip()
        query_type = args.get('query_type')
        if not providers or not set(providers).issubset(COMPANY_PROVIDERS):
            return build_ret("企业数据源不合法", {})
        if not query_type or not set(query_type).issubset(COMPANY_QUERY_TYPES):
            return build_ret("查询类型不合法", {})
        status = _provider_config_status("riskbird")
        if not status["valid"]:
            return build_ret("风鸟: {}".format(status["message"]), {})
        if not riskbird_entid:
            return build_ret("未选择风鸟对应的企业", {})

        task_data = {
            "name": name,
            "target": company_name,
            "company_name": company_name,
            "riskbird_entid": riskbird_entid,
            "providers": ["riskbird"],
            "provider_ids": provider_ids,
            "query_type": query_type,
            "task_type": "company",
            "run_id": uuid.uuid4().hex,
            "status": TaskStatus.WAITING,
            "start_time": curr_date(),
            "end_time": "-",
            "statistic": {
                "asset_cnt": 0
            }
        }

        conn = conn_db('icp_task')
        result = conn.insert_one(task_data)
        task_id = str(result.inserted_id)

        options = {
            "task_id": task_id,
            "riskbird_entid": riskbird_entid,
            "providers": ["riskbird"],
            "provider_ids": provider_ids,
            "company_name": company_name,
            "query_type": query_type,
            "run_id": task_data["run_id"],
        }

        error = dispatch_query_task(
            task_id,
            task_data["run_id"],
            celerytask.company_query_task,
            options,
        )
        if error:
            return build_ret(ErrorMsg.Error, {"task_id": task_id, "error": error})

        return build_ret(ErrorMsg.Success, {"task_id": task_id})


# 资产搜索字段
base_search_icp_asset_fields = {
    'task_id': fields.String(description="任务ID"),
    'unitName': fields.String(description="主办单位名称"),
    'domain': fields.String(description="域名"),
    'mainLicence': fields.String(description="主备案号"),
    'companyName': fields.String(description="企业查询主办单位"),
    'ym': fields.String(description="企业查询域名"),
    'liscense': fields.String(description="企业查询主备案号"),
    'webName': fields.String(description="企业查询网站名称"),
    'serviceName': fields.String(description="企业查询小程序名称"),
    'serviceLicence': fields.String(description="工信部APP/小程序/快应用备案号"),
    'serviceFilingNumber': fields.String(description="企业查询小程序备案号"),
    'updateRecordTime': fields.String(description="工信部备案更新时间"),
    'name': fields.String(description="企业查询名称(APP/投资/微博)"),
    'classes': fields.String(description="企业查询分类"),
    'type': fields.String(description="企业查询应用类型"),
    'legalPersonName': fields.String(description="企业查询法定代表人"),
    'title': fields.String(description="企业查询公众号名称"),
    'publicNum': fields.String(description="企业查询公众号"),
    'tmName': fields.String(description="企业查询商标名称"),
    'regNo': fields.String(description="企业查询商标注册号"),
    'phone': fields.String(description="企业电话"),
    'email': fields.String(description="企业邮箱"),
    'regCapital_num': fields.Float(description="企业查询注册资本数字(等于)"),
    'regCapital_num__ngt': fields.Float(description="企业查询注册资本数字(大于)"),
    'regCapital_num__nlt': fields.Float(description="企业查询注册资本数字(小于)"),
    'percent_num': fields.Float(description="企业查询投资比例数字(等于)"),
    'percent_num__ngt': fields.Float(description="企业查询投资比例数字(大于)"),
    'percent_num__nlt': fields.Float(description="企业查询投资比例数字(小于)"),
    'query_type': fields.String(description="查询类型"),
    '_id': fields.String(description="资产ID")
}
base_search_icp_asset_fields.update(base_query_fields)
search_icp_asset_fields = ns.model('SearchIcpAsset', base_search_icp_asset_fields)

@ns.route('/asset')
class IcpAsset(XingxunResource):
    parser = get_xingxun_parser(search_icp_asset_fields, location='args')

    @auth
    @ns.expect(parser)
    def get(self):
        """
        获取 ICP 资产列表
        """
        args = self.parser.parse_args()
        data = self.build_data(args=args, collection='icp_asset')
        data["items"] = [_normalize_company_asset(item) for item in data.get("items", [])]
        return data


@ns.route('/stop/<string:task_id>')
class IcpTaskStop(XingxunResource):
    @auth
    def get(self, task_id):
        """停止 ICP 任务 (单任务)"""
        try:
            query = {"_id": bson.ObjectId(task_id)}
            update = {"$set": {"status": TaskStatus.STOP, "end_time": curr_date()}}
            conn_db('icp_task').update_one(query, update)
            return build_ret(ErrorMsg.Success, {"task_id": task_id})
        except Exception as e:
            return build_ret(ErrorMsg.Error, {"error": str(e)})


@ns.route('/delete/')
class IcpTaskBatchDelete(XingxunResource):
    @auth
    def post(self):
        """批量删除 ICP 任务"""
        try:
            from flask import request as flask_request
            args = flask_request.json or {}
            task_ids = args.get('task_ids', [])
            if not isinstance(task_ids, list):
                return build_ret(ErrorMsg.Error, {"error": "task_ids must be a list"})

            import bson
            for tid in task_ids:
                conn_db('icp_task').delete_one({"_id": bson.ObjectId(tid)})
                conn_db('icp_asset').delete_many({"task_id": tid})

            return build_ret(ErrorMsg.Success, {"msg": f"成功删除 {len(task_ids)} 个任务"})
        except Exception as e:
            return build_ret(ErrorMsg.Error, {"error": str(e)})

@ns.route('/delete/<string:task_id>')
class IcpTaskDelete(XingxunResource):
    @auth
    def get(self, task_id):
        """删除 ICP 任务 (单任务)"""
        try:
            # 删任务和资产
            query = {"_id": bson.ObjectId(task_id)}
            conn_db('icp_task').delete_one(query)
            conn_db('icp_asset').delete_many({"task_id": task_id})
            return build_ret(ErrorMsg.Success, {"task_id": task_id})
        except Exception as e:
            return build_ret(ErrorMsg.Error, {"error": str(e)})


@ns.route('/restart/<string:task_id>')
class IcpTaskRestart(XingxunResource):
    @auth
    def get(self, task_id):
        """重启 ICP 任务 (单任务)"""
        try:
            task = conn_db('icp_task').find_one({"_id": bson.ObjectId(task_id)})
            if not task:
                return build_ret(ErrorMsg.NotFoundTask, {"task_id": task_id})

            # 删除旧资产
            conn_db('icp_asset').delete_many({"task_id": task_id})

            # 更新任务状态
            update = {
                "$set": {
                    "status": TaskStatus.WAITING,
                    "start_time": curr_date(),
                    "end_time": "-",
                    "statistic": {"asset_cnt": 0},
                    "error_msg": "",
                    "run_id": uuid.uuid4().hex
                }
            }
            conn_db('icp_task').update_one({"_id": bson.ObjectId(task_id)}, update)

            # 重新发起
            if task.get("task_type") != "icp":
                provider_ids = task.get("provider_ids") or {}
                riskbird_entid = str(
                    provider_ids.get("riskbird") or task.get("riskbird_entid") or ""
                )
                options = {
                    "task_id": task_id,
                    "riskbird_entid": riskbird_entid,
                    "providers": ["riskbird"],
                    "provider_ids": {"riskbird": riskbird_entid} if riskbird_entid else {},
                    "company_name": task.get("company_name") or task.get("target"),
                    "query_type": task.get("query_type", ["web"]),
                    "run_id": update["$set"]["run_id"],
                }
                celery_task = celerytask.company_query_task
            else:
                options = {
                    "task_id": task_id,
                    "target": task.get("target"),
                    "query_type": task.get("query_type", ["web"]),
                    "run_id": update["$set"]["run_id"],
                }
                celery_task = celerytask.icp_query_task

            error = dispatch_query_task(
                task_id,
                update["$set"]["run_id"],
                celery_task,
                options,
            )
            if error:
                return build_ret(ErrorMsg.Error, {"task_id": task_id, "error": error})

            return build_ret(ErrorMsg.Success, {"task_id": task_id})
        except Exception as e:
            return build_ret(ErrorMsg.Error, {"error": str(e)})


from flask import make_response
import io
import csv

@ns.route('/export/<string:task_id>')
class IcpTaskExport(XingxunResource):
    @auth
    def get(self, task_id):
        """导出 ICP 与企业查询资产 (多表单 Excel)"""
        try:
            import openpyxl
            from io import BytesIO

            assets = [
                _normalize_company_asset(item)
                for item in conn_db('icp_asset').find({"task_id": task_id})
            ]
            wb = openpyxl.Workbook()
            wb.remove(wb.active) # 移除默认的 Sheet

            headers = {
                'web': (['主办单位名称', '单位性质', '主备案号', '域名', '网站名称', '服务许可', '更新时间/审核日期', '数据来源'],
                        ['unitName|companyName', 'natureName|companyType', 'mainLicence|liscense', 'domain|ym', 'serviceName|webName', 'serviceLicence', 'updateRecordTime|examineDate', 'sources']),
                'app': (['APP名称', '主办单位名称', '单位性质/分类', '主备案号/应用类型', 'APP备案号', '审核时间', '简介', '数据来源'],
                        ['name|serviceName', 'unitName', 'natureName|classes', 'mainLicence|type', 'serviceLicence', 'updateRecordTime|examineDate', 'brief', 'sources']),
                'invest': (['投资公司名称', '法定代表人', '注册资本', '投资比例(%)', '数据来源'], ['name', 'legalPersonName', 'regCapital', 'percent', 'sources']),
                'trademark': (['商标名称', '注册号', '分类', '状态', '数据来源'], ['tmName', 'regNo', 'intCls', 'status', 'sources']),
                'wechat': (['公众号名称', '微信号', '简介', '数据来源'], ['title', 'publicNum', 'recommend', 'sources']),
                'weibo': (['微博名称', '微博链接', '数据来源'], ['name', 'href', 'sources']),
                'mapp': (['小程序名称', '备案号', '审核日期', '数据来源'], ['name|serviceName', 'serviceLicence|serviceFilingNumber', 'updateRecordTime|examineDate', 'sources']),
                'kapp': (['快应用名称', '备案号', '审核日期', '数据来源'], ['name|serviceName', 'serviceLicence|serviceFilingNumber', 'updateRecordTime|examineDate', 'sources']),
                'phone': (['企业电话', '企业名称', '数据来源'], ['phone', 'companyName', 'sources']),
                'email': (['企业邮箱', '企业名称', '数据来源'], ['email', 'companyName', 'sources']),
            }

            grouped_assets = {}
            for item in assets:
                qt = item.get('query_type', 'unknown')
                if qt not in grouped_assets:
                    grouped_assets[qt] = []
                # 兼容 mapp 的新老接口字段
                if qt == 'mapp' and not item.get('name'):
                    item['name'] = item.get('serviceName', '')
                grouped_assets[qt].append(item)

            for qt, items in grouped_assets.items():
                if qt in headers:
                    h_labels, h_keys = headers[qt]
                else:
                    h_labels = ['数据名称']
                    h_keys = ['name']

                ws = wb.create_sheet(title=qt)
                ws.append(h_labels)
                for item in items:
                    row = []
                    for k in h_keys:
                        if '|' in k:
                            k1, k2 = k.split('|')
                            val = item.get(k1) if item.get(k1) else item.get(k2, '')
                        else:
                            val = item.get(k, '')
                        if k == 'sources' and isinstance(val, list):
                            val = ', '.join(val)
                        row.append(str(val))
                    ws.append(row)

            if len(wb.sheetnames) == 0:
                ws = wb.create_sheet(title='Empty')
                ws.append(['无数据'])

            output = BytesIO()
            wb.save(output)
            output.seek(0)

            response = make_response(output.getvalue())
            response.headers["Content-Disposition"] = f"attachment; filename=export.xlsx"
            response.headers["Content-Type"] = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
            return response
        except Exception as e:
            return build_ret(ErrorMsg.Error, {"error": str(e)})


@ns.route('/sync/<string:task_id>')
class IcpTaskSync(XingxunResource):
    @auth
    def post(self, task_id):
        """将 ICP 与企业查询任务中的网站域名同步至资产分组"""
        try:
            from flask import request as flask_request
            args = flask_request.json or {}
            mode = args.get('mode', 'new') # 'new' or 'existing'
            target_name = args.get('target_name', '').strip()
            scope_id = args.get('scope_id')

            task = conn_db('icp_task').find_one({"_id": bson.ObjectId(task_id)})
            if not task:
                return build_ret(ErrorMsg.NotFoundTask, {"task_id": task_id})

            # 查出当前任务下所有 web 查询的资产 (只取网站)
            assets = list(conn_db('icp_asset').find({"task_id": task_id, "query_type": "web"}))
            domains = set()
            for asset in assets:
                d = asset.get('domain') or asset.get('ym')
                if d and isinstance(d, str):
                    domains.add(d.strip())

            if not domains:
                return build_ret(ErrorMsg.Error, {"error": "未发现网站资产，无法同步"})

            if mode == 'existing' and scope_id:
                # 关联已有资产
                scope = conn_db('asset_scope').find_one({"_id": bson.ObjectId(scope_id)})
                if not scope:
                    return build_ret(ErrorMsg.Error, {"error": "指定的资产组不存在"})
                old_array = scope.get("scope_array", [])
                new_array = list(set(old_array) | domains)
                old_domain_array = scope.get("domain_array")
                if old_domain_array is None:
                    old_domain_array = old_array if scope.get("scope_type", "domain") == "domain" else []
                new_domain_array = list(set(old_domain_array) | domains)
                conn_db('asset_scope').update_one(
                    {"_id": scope["_id"]},
                    {"$set": {
                        "scope_array": new_array,
                        "scope": ",".join(new_array),
                        "domain_array": new_domain_array
                    }}
                )
                target_name = scope.get('name')
            else:
                # 新建资产组
                if not target_name:
                    target_name = task.get('target', '未知公司')

                # 检查是否同名，不再限制 scope_type
                scope = conn_db('asset_scope').find_one({"name": target_name})
                if scope:
                    old_array = scope.get("scope_array", [])
                    new_array = list(set(old_array) | domains)
                    old_domain_array = scope.get("domain_array")
                    if old_domain_array is None:
                        old_domain_array = old_array if scope.get("scope_type", "domain") == "domain" else []
                    new_domain_array = list(set(old_domain_array) | domains)
                    conn_db('asset_scope').update_one(
                        {"_id": scope["_id"]},
                        {"$set": {
                            "scope_array": new_array,
                            "scope": ",".join(new_array),
                            "domain_array": new_domain_array
                        }}
                    )
                else:
                    new_array = list(domains)
                    scope_data = {
                        "name": target_name,
                        "scope_type": "mixed",
                        "scope": ",".join(new_array),
                        "scope_array": new_array,
                        "domain_array": new_array,
                        "ip_array": [],
                        "black_scope": "",
                        "black_scope_array": []
                    }
                    conn_db('asset_scope').insert_one(scope_data)

            return build_ret(ErrorMsg.Success, {"msg": f"成功同步了 {len(domains)} 个域名到资产分组 '{target_name}'"})
        except Exception as e:
            return build_ret(ErrorMsg.Error, {"error": str(e)})
