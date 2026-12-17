import json
import re

from app import utils
from app.modules import TaskStatus
from app.services.riskbirdClient import (
    RiskbirdClient,
    RiskbirdRiskControlException,
    RiskbirdTokenExpiredException,
)
from app.tasks.task_control import (
    is_task_run_active,
    store_merged_assets_for_run,
    update_task_run,
)

logger = utils.get_logger()

RISKBIRD_QUERY_TYPES = {
    "invest", "trademark", "web", "app", "mapp", "kapp", "phone", "email"
}

RISKBIRD_DIMENSIONS = {
    "invest": ("companyInvest",),
    "trademark": ("propertyTm",),
    "web": ("propertyIcp",),
    "app": ("propertyApp", "propertyIcpApp"),
    "mapp": ("propertyMiniprogram", "propertyIcpLittle"),
    "kapp": ("propertyIcpQuick",),
}


def _pick(item, *keys):
    for key in keys:
        value = item.get(key)
        if value not in (None, "", [], {}):
            return value
    return ""


def _add_numeric_fields(item, query_type):
    if query_type != "invest":
        return item
    for source, target in (("regCapital", "regCapital_num"), ("percent", "percent_num")):
        match = re.search(r"(\d+(?:\.\d+)?)", str(item.get(source, "")))
        if match:
            item[target] = float(match.group(1))
    return item


def _prepare_riskbird_asset(query_type, raw, company_name):
    item = {"companyName": company_name, "_provider_raw": dict(raw)}
    if query_type == "invest":
        item.update({
            "company_id": _pick(raw, "entid", "entId", "id"),
            "name": _pick(raw, "entName", "entname", "companyName", "name"),
            "legalPersonName": _pick(raw, "personName", "legalPersonName", "legalPerson"),
            "regCapital": _pick(raw, "subConAm", "regCapital", "regcap"),
            "percent": _pick(raw, "funderRatio", "percent", "investRatio"),
        })
    elif query_type == "trademark":
        item.update({
            "tmName": _pick(raw, "tname", "tmName", "name"),
            "regNo": _pick(raw, "tnum", "regNo", "regNum"),
            "intCls": _pick(raw, "tmcatStr", "intCls", "category"),
            "status": _pick(raw, "pstatus", "status"),
        })
    elif query_type == "web":
        item.update({
            "companyName": _pick(raw, "entname", "entName", "companyName") or company_name,
            "companyType": _pick(raw, "etype", "companyType", "natureName"),
            "liscense": _pick(raw, "icpnum", "icpnumE", "liscense", "mainLicence"),
            "ym": _pick(raw, "hostname", "domain", "ym"),
            "webName": _pick(raw, "webname", "webName", "serviceName"),
            "examineDate": _pick(raw, "shdate", "examineDate", "updateTime"),
        })
    elif query_type == "app":
        item.update({
            "name": _pick(raw, "appName", "name", "serviceName", "productName"),
            "unitName": _pick(raw, "entname", "entName", "unitName", "companyName") or company_name,
            "classes": _pick(raw, "category", "appTypeName", "classes"),
            "type": _pick(raw, "type", "appType", "serviceType"),
            "serviceLicence": _pick(raw, "icpnum", "appIcpNum", "serviceLicence", "serviceFilingNumber"),
            "examineDate": _pick(raw, "shdate", "examineDate", "updateTime"),
            "brief": _pick(raw, "intro", "brief", "description"),
            "icon": _pick(raw, "icon", "logo", "appIcon"),
        })
    elif query_type in {"mapp", "kapp"}:
        item.update({
            "name": _pick(
                raw, "servicename", "serviceName", "miniName", "appName", "name"
            ),
            "serviceName": _pick(
                raw, "servicename", "serviceName", "miniName", "appName", "name"
            ),
            "serviceFilingNumber": _pick(
                raw, "icpnumS", "icpnum", "serviceFilingNumber", "filingNumber", "recordNo"
            ),
            "examineDate": _pick(raw, "shdate", "examineDate", "updateTime"),
            "brief": _pick(raw, "intro", "brief", "description"),
        })
    return _add_numeric_fields(item, query_type)


def _contact_values(value, preferred_keys):
    if value in (None, "", [], {}):
        return []
    if isinstance(value, (list, tuple, set)):
        result = []
        for child in value:
            result.extend(_contact_values(child, preferred_keys))
        return result
    if isinstance(value, dict):
        for key in preferred_keys:
            if value.get(key) not in (None, ""):
                return _contact_values(value.get(key), preferred_keys)
        return []
    text = str(value).strip()
    if text.startswith("[") and text.endswith("]"):
        try:
            return _contact_values(json.loads(text), preferred_keys)
        except (TypeError, ValueError):
            pass
    return [part.strip() for part in re.split(r"[,，;；/\n]+", text) if part.strip()]


def _riskbird_contacts(company_name, basic_info, query_type):
    if query_type == "phone":
        values = _contact_values(
            [basic_info.get("tel"), basic_info.get("telList")],
            ("tel", "phone", "value", "content"),
        )
        key = "phone"
    else:
        values = _contact_values(
            [basic_info.get("email"), basic_info.get("emailList")],
            ("email", "value", "content"),
        )
        key = "email"

    assets = []
    seen = set()
    for value in values:
        normalized = value.lower() if key == "email" else re.sub(r"[^0-9+]", "", value)
        if key == "email" and not re.fullmatch(r"[^@\s]+@[^@\s]+\.[^@\s]+", normalized):
            continue
        if key == "phone" and len(re.sub(r"\D", "", normalized)) < 5:
            continue
        if not normalized or normalized in seen:
            continue
        seen.add(normalized)
        assets.append({
            key: value,
            "companyName": company_name,
            "_provider_raw": {key: value},
        })
    return assets


def _run_riskbird_provider(options, query_types):
    query_types = [item for item in query_types if item in RISKBIRD_QUERY_TYPES]
    if not query_types:
        return [], False
    task_id = options["task_id"]
    run_id = options["run_id"]
    provider_ids = options.get("provider_ids") or {}
    entid = str(provider_ids.get("riskbird") or options.get("riskbird_entid") or "")
    company_name = (options.get("company_name") or "").strip()
    if not entid or not company_name:
        raise ValueError("未提供风鸟企业 ID 或企业名称")

    client = RiskbirdClient()
    context = client.get_company_context(company_name, entid)
    order_no = context["order_no"]
    basic_info = context["basic_info"]
    errors = []
    successful_queries = 0

    for query_type in query_types:
        if query_type not in RISKBIRD_QUERY_TYPES:
            continue
        if not is_task_run_active(task_id, run_id):
            return errors, successful_queries > 0
        try:
            if query_type in {"phone", "email"}:
                prepared = _riskbird_contacts(company_name, basic_info, query_type)
            else:
                raw_items = []
                for dimension in RISKBIRD_DIMENSIONS[query_type]:
                    raw_items.extend(client.get_dimension_list(order_no, dimension))
                prepared = [
                    _prepare_riskbird_asset(query_type, item, company_name)
                    for item in raw_items
                    if isinstance(item, dict)
                ]
            store_merged_assets_for_run(task_id, run_id, query_type, "riskbird", prepared)
            successful_queries += 1
        except (RiskbirdTokenExpiredException, RiskbirdRiskControlException):
            raise
        except Exception as exc:
            logger.error("风鸟查询 %s 失败: %s", query_type, exc)
            errors.append("风鸟 {} 查询异常: {}".format(query_type, str(exc)[:80]))
    return errors, successful_queries > 0


def _task_statistics(task_id, run_id, query_types):
    collection = utils.conn_db("icp_asset")
    counts = {
        query_type: collection.count_documents({
            "task_id": task_id,
            "run_id": run_id,
            "query_type": query_type,
        })
        for query_type in query_types
    }
    return sum(counts.values()), counts


def run_company_query(options):
    """执行风鸟企业资产查询。"""
    task_id = options.get("task_id")
    run_id = options.get("run_id")
    query_types = options.get("query_type") or []
    if isinstance(query_types, str):
        query_types = [query_types]

    if not is_task_run_active(task_id, run_id):
        return
    update_task_run(
        task_id,
        run_id,
        {"$set": {"status": "running", "start_time": utils.curr_date()}},
    )

    errors = []
    successful_providers = []
    try:
        provider_errors, provider_succeeded = _run_riskbird_provider(options, query_types)
        errors.extend(provider_errors)
        if provider_succeeded:
            successful_providers.append("riskbird")
    except Exception as exc:
        logger.error("企业数据源 riskbird 执行失败: %s", exc)
        errors.append("风鸟数据源失败: {}".format(str(exc)[:100]))

    if not is_task_run_active(task_id, run_id):
        return
    total_assets, counts = _task_statistics(task_id, run_id, query_types)
    status = TaskStatus.DONE if successful_providers else TaskStatus.ERROR
    update_fields = {
        "status": status,
        "end_time": utils.curr_date(),
        "statistic": {
            "asset_cnt": total_assets,
            **{"{}_cnt".format(key): value for key, value in counts.items()},
        },
        "successful_providers": successful_providers,
        "error_msg": "; ".join(dict.fromkeys(errors)),
    }
    update_task_run(task_id, run_id, {"$set": update_fields})
    logger.info(
        "[企业资产查询 %s] 完成，数据源=风鸟，资产=%s",
        task_id,
        total_assets,
    )
