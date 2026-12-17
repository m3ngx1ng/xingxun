#coding: utf-8

from flask import make_response, request
from flask_restx import Resource, Namespace
from openpyxl import Workbook
from bson import ObjectId
from io import BytesIO
import base64
import json
import os
import re
from collections import Counter
from openpyxl.drawing.image import Image as ExcelImage
from openpyxl.styles import Alignment, Font
from app.utils import get_logger, auth
from app import utils
from app.config import Config
from . import XingxunResource
from urllib.parse import quote

ns = Namespace('export', description="任务报告导出接口")

logger = get_logger()



# 每类结果只生成一个经过清洗的工作表。任务总导出与详情单类导出共用此顺序
# 和同一套清洗逻辑，避免出现“站点/站点详情”这类重复页。
CLEAN_EXPORT_SHEETS = (
    ("site", "站点"),
    ("domain", "域名"),
    ("ip", "IP"),
    ("service", "系统服务"),
    ("cert", "SSL证书"),
    ("fileleak", "文件泄露"),
    ("url", "URL信息"),
    ("vuln", "风险"),
    ("npoc_service", "服务识别"),
    ("cip", "C段统计"),
    ("nuclei_result", "Nuclei风险"),
    ("stat_finger", "指纹统计"),
    ("wih", "WIH信息收集"),
    ("syslog", "任务日志"),
)

# 任务详情页使用的单类型表格导出白名单。只允许导出实际资产集合，
# 避免把任意 MongoDB 集合名暴露为接口参数。
DETAIL_EXPORT_COLLECTIONS = {
    "site": "站点",
    "domain": "域名",
    "ip": "IP",
    "service": "系统服务",
    "cert": "SSL证书",
    "fileleak": "文件泄露",
    "url": "URL信息",
    "vuln": "风险",
    "npoc_service": "服务识别",
    "cip": "C段统计",
    "nuclei_result": "Nuclei风险",
    "stat_finger": "指纹统计",
    "wih": "WIH信息收集",
    "syslog": "任务日志",
}

DETAIL_EXPORT_FILTER_FIELDS = {
    "site": {"site", "hostname", "title", "http_server", "status", "headers", "finger", "favicon.hash", "tag"},
    "domain": {"domain", "resolve_failed", "record", "type", "ips", "source"},
    "ip": {"ip", "port_info.port_id", "os_info.name", "domain", "cdn_name", "ip_type"},
    "cert": {"ip", "cert.issuer_dn", "cert.subject_dn", "cert.fingerprint.sha1", "cert.extensions.subjectAltName"},
    "service": {"service_name", "service_info.ip", "service_info.port_id", "service_info.product"},
    "fileleak": {"url", "title", "status_code", "content_length"},
    "url": {"url", "fetch_failed", "title", "status_code", "content_length", "source"},
    "vuln": {"vul_name", "plg_type", "app_name", "target"},
    "npoc_service": {"scheme", "host", "port", "target"},
    "cip": {"cidr_ip"},
    "nuclei_result": {"template_id", "target", "vuln_url", "vuln_name"},
    "stat_finger": {"name"},
    "wih": {"record_type", "content", "source", "site"},
    "syslog": {"level", "title", "message"},
}
DETAIL_EXPORT_INTEGER_FIELDS = {
    "status", "status_code", "content_length", "port",
    "port_info.port_id", "service_info.port_id",
}
DETAIL_EXPORT_BOOLEAN_FIELDS = {"resolve_failed", "fetch_failed"}
GLOBAL_EXPORT_COLLECTIONS = {
    key: value for key, value in DETAIL_EXPORT_COLLECTIONS.items()
    if key != "syslog"
}

MAX_EXCEL_CELL_LENGTH = 32767


@ns.route('/<string:task_id>')
class XingxunExport(Resource):
    @auth
    def get(self, task_id):
        """
        报告导出
        """
        task_data = get_task_data(task_id)
        if not task_data:
            return "not found"

        domain = task_data["target"].replace("/", "_")[:20]
        filename = "醒巡引擎资产导出报告_{}.xlsx".format(domain)

        excel_data = export_xingxun(task_id)
        response = make_response(excel_data)
        response.headers['Content-Type'] = (
            'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet'
        )
        response.headers["Content-Disposition"] = "attachment; filename={}".format(quote(filename))
        response.headers['Access-Control-Expose-Headers'] = 'Content-Disposition'

        return response


@ns.route('/detail/<string:task_id>/<string:collection>')
class XingxunDetailExport(Resource):
    """导出任务详情中的某一类结果为 Excel 表格。"""

    @auth
    def get(self, task_id, collection):
        title = DETAIL_EXPORT_COLLECTIONS.get(collection)
        if not title:
            return {"code": 400, "message": "不支持的导出类型"}, 400
        if not get_task_data(task_id):
            return {"code": 404, "message": "任务不存在"}, 404

        query = build_detail_export_query(task_id, collection)
        excel_data = export_collection(task_id, collection, title, query=query)
        if excel_data is None:
            return {"code": 404, "message": "该任务暂无此类数据"}, 404

        filename = "醒巡引擎_{}_{}.xlsx".format(title, task_id[:8])
        response = make_response(excel_data)
        response.headers['Content-Type'] = (
            'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet'
        )
        response.headers['Content-Disposition'] = 'attachment; filename={}'.format(quote(filename))
        response.headers['Access-Control-Expose-Headers'] = 'Content-Disposition'
        return response


@ns.route('/global/<string:collection>')
class XingxunGlobalExport(Resource):
    """导出资产搜索当前标签和筛选条件下的全局去重结果。"""

    @auth
    def get(self, collection):
        title = GLOBAL_EXPORT_COLLECTIONS.get(collection)
        if not title:
            return {"code": 400, "message": "不支持的导出类型"}, 400

        if collection == "stat_finger":
            from .stat_finger import build_global_finger_stats
            documents, _ = build_global_finger_stats(
                name=request.args.get("name", ""),
                page=1,
                size=100000,
                include_sites=True,
            )
        else:
            query = build_export_filter_query(collection)
            projection = {"body": 0}
            documents, _ = XingxunResource().build_global_dedup_data(
                collection, query, projection, [("_id", -1)], 1, 100000
            )
        excel_data = export_documents(collection, title, documents)
        if excel_data is None:
            return {"code": 404, "message": "当前筛选条件下暂无数据"}, 404

        filename = "醒巡引擎_资产搜索_{}.xlsx".format(title)
        response = make_response(excel_data)
        response.headers['Content-Type'] = (
            'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet'
        )
        response.headers['Content-Disposition'] = (
            'attachment; filename={}'.format(quote(filename))
        )
        response.headers['Access-Control-Expose-Headers'] = 'Content-Disposition'
        return response




def get_task_data(task_id):
    try:
        task_data = utils.conn_db('task').find_one({'_id': ObjectId(task_id)})
        return task_data
    except Exception as e:
        pass


def build_export_filter_query(collection):
    """按页面当前筛选条件构建结果查询。"""
    allowed_fields = DETAIL_EXPORT_FILTER_FIELDS[collection]
    filters = {}
    for field in allowed_fields:
        keys = [field]
        if field in DETAIL_EXPORT_INTEGER_FIELDS:
            keys.extend([field + "__gt", field + "__lt"])

        for key in keys:
            raw_value = request.args.get(key)
            if raw_value in (None, ""):
                continue
            if field in DETAIL_EXPORT_BOOLEAN_FIELDS:
                filters[key] = str(raw_value).lower() in ("1", "true", "yes", "on")
            elif field in DETAIL_EXPORT_INTEGER_FIELDS:
                try:
                    filters[key] = int(raw_value)
                except (TypeError, ValueError):
                    continue
            else:
                filters[key] = raw_value

    extra_query = XingxunResource().build_db_query(filters)
    if collection == "domain" and "source" in extra_query:
        source_query = extra_query.pop("source")
        extra_query["$or"] = [
            {"source": source_query},
            {"sources": source_query},
        ]
    return extra_query


def build_detail_export_query(task_id, collection):
    """按详情页当前筛选条件构建任务结果查询。"""
    extra_query = build_export_filter_query(collection)
    if collection == "syslog":
        extra_query["task_id"] = task_id
        return extra_query
    return utils.build_task_data_query(task_id, extra_query)


def get_ip_data(task_id):
    data = utils.conn_db('ip').find(utils.build_task_data_query(task_id))
    return data


def port_service_product_statist(task_id):
    ip_data = get_ip_data(task_id)
    total = 0
    port_info_list = []
    for item in ip_data:
        if not item["port_info"]:
            continue
        port_info_list.extend(item["port_info"])
        total += len(item["port_info"])

    counter = Counter([info["port_id"] for info in port_info_list])
    top_20 = counter.most_common(20)
    port_percent_list = []
    for port_info in top_20:
        port_id, amount = port_info
        item = {
            "port_id" : port_id,
            "amount" : amount,
            "percent" : "{:.2f}%".format((amount *100.0 ) / total)
        }
        port_percent_list.append(item)

    service_name_list = []
    for info in port_info_list:
        if  not  info.get("product"):
            continue
        if info["product"] or info["version"]:
            service_name = info["service_name"]
            if service_name == "https-alt":
                service_name = "https"

            service_name_list.append(service_name)

    service_top_20 = Counter(service_name_list).most_common(20)
    service_percent_list = []
    for port_info in service_top_20:
        service_name, amount = port_info
        item = {
            "service_name" : service_name,
            "amount" : amount,
            "percent" : "{:.2f}%".format((amount *100.0 ) / len(service_name_list))
        }
        service_percent_list.append(item)



    product_name_list = []
    for info in port_info_list:
        if not info.get("product"):
            continue
        product = info["product"]
        if product and "**" not in product:
            product = product.strip()
            product_name_list.append(product)

    product_top_20 = Counter(product_name_list).most_common(20)
    product_percent_list = []
    for info in product_top_20:
        product, amount = info
        item = {
            "product" : product,
            "amount" : amount,
            "percent" : "{:.2f}%".format((amount *100.0 ) / len(product_name_list))
        }
        product_percent_list.append(item)

    statist = {
        "port_total": total, #端口开放总数
        "port_percent_list": port_percent_list, #端口开放 top 20比例详情
        "service_total": len(service_name_list),  #系统服务类别总数
        "service_percent_list": service_percent_list, #系统服务类别 top 20比例详情
        "product_total": len(product_name_list), #产品种类总数
        "product_percent_list": product_percent_list ##产品种类总数 top 20比例详情
    }
    return statist



class SaveTask(object):
    """docstring for ClassName"""

    def __init__(self, task_id):
        self.task_id = task_id
        self.wb = Workbook()
        self.wb.remove(self.wb.active)
        self.image_streams = []

    def set_style(self, ws):
        font = Font(name="Consolas", color="111111")
        column = "ABCDEFGHIJKLMNO"
        for x in column:
            for y in range(1, 256):
                ws["{}{}".format(x,y)].font = font

    def ignore_illegal(self, content):
        ILLEGAL_CHARACTERS_RE = re.compile(r'[\000-\010]|[\013-\014]|[\016-\037]')
        content = ILLEGAL_CHARACTERS_RE.sub(r'', content)
        return content

    def serialize_cell(self, value):
        if value is None:
            return ""
        if isinstance(value, (int, float, bool)):
            return value
        if isinstance(value, list):
            if all(not isinstance(item, (dict, list)) for item in value):
                value = "\n".join(str(item) for item in value)
            else:
                value = json.dumps(value, ensure_ascii=False, default=str)
        elif isinstance(value, dict):
            value = json.dumps(value, ensure_ascii=False, default=str)
        else:
            value = str(value)

        value = self.ignore_illegal(value)
        if value != "-" and value.startswith(("=", "+", "-", "@")):
            value = "'" + value
        if len(value) > MAX_EXCEL_CELL_LENGTH:
            value = value[:MAX_EXCEL_CELL_LENGTH - 8] + "...[截断]"
        return value

    def join_values(self, values):
        if values in (None, ""):
            return "-"
        if not isinstance(values, (list, tuple, set)):
            values = [values]
        result = []
        for value in values:
            if value in (None, ""):
                continue
            text = str(value).strip()
            if text and text not in result:
                result.append(text)
        return "\n".join(result) or "-"

    def display_value(self, value):
        return "-" if value in (None, "") else value

    def format_sources(self, item):
        raw_sources = item.get("sources") or []
        sources = list(raw_sources) if isinstance(raw_sources, (list, tuple, set)) else [raw_sources]
        if item.get("source"):
            sources.append(item["source"])
        return self.join_values(sources)

    def format_fingers(self, fingers):
        result = []
        if not isinstance(fingers, (list, tuple, set)):
            fingers = [fingers] if fingers else []
        for finger in fingers or []:
            if isinstance(finger, str):
                name = finger.strip()
            elif isinstance(finger, dict):
                name = str(finger.get("name") or "").strip()
            else:
                continue
            if name and name not in result:
                result.append(name)
        return "\n".join(result) or "-"

    def format_tags(self, tags):
        if not isinstance(tags, (list, tuple, set)):
            tags = [tags] if tags else []
        values = []
        for tag in tags:
            if isinstance(tag, dict):
                value = tag.get("name") or tag.get("tag_name")
            else:
                value = tag
            if value not in (None, ""):
                values.append(value)
        return self.join_values(values)

    def format_headers(self, headers):
        if isinstance(headers, dict):
            return "\n".join(
                "{}: {}".format(key, value) for key, value in headers.items()
            ) or "-"
        return str(headers or "-").replace("\r\n", "\n")

    def favicon_stream(self, item):
        favicon = item.get("favicon")
        if isinstance(favicon, dict):
            data = favicon.get("data")
        elif isinstance(favicon, str):
            data = favicon
        else:
            data = None
        if not data:
            return None
        try:
            payload = str(data).split(",", 1)[-1].strip()
            payload += "=" * (-len(payload) % 4)
            stream = BytesIO(base64.b64decode(payload))
            self.image_streams.append(stream)
            return stream
        except Exception:
            return None

    def has_favicon_data(self, item):
        favicon = item.get("favicon")
        if isinstance(favicon, dict):
            return bool(favicon.get("data"))
        return isinstance(favicon, str) and bool(favicon.strip())

    def screenshot_file(self, item):
        screenshot = str(item.get("screenshot") or "").strip()
        if not screenshot:
            return None
        parts = screenshot.strip("/").split("/")
        if len(parts) < 3 or parts[0] != "image":
            return None
        task_id = os.path.basename(parts[-2])
        file_name = os.path.basename(parts[-1])
        if task_id != str(self.task_id) or not file_name.lower().endswith((".jpg", ".png")):
            return None
        image_path = os.path.join(Config.SCREENSHOT_DIR, task_id, file_name)
        if os.path.isfile(image_path):
            return image_path
        if os.path.isfile(Config.SCREENSHOT_FAIL_IMG):
            return Config.SCREENSHOT_FAIL_IMG
        return None

    def add_site_images(self, ws, documents):
        columns = {cell.value: cell.column for cell in ws[1]}
        favicon_column = columns.get("Favicon图标")
        screenshot_column = columns.get("站点截图")
        for row_index, item in enumerate(documents, start=2):
            try:
                stream = self.favicon_stream(item)
                if stream and favicon_column:
                    image = ExcelImage(stream)
                    image.width = 24
                    image.height = 24
                    ws.add_image(image, ws.cell(row=row_index, column=favicon_column).coordinate)
            except Exception as exc:
                logger.warning("导出Favicon图片失败：%s", exc)

            try:
                screenshot = self.screenshot_file(item)
                if screenshot and screenshot_column:
                    image = ExcelImage(screenshot)
                    image.width = 280
                    image.height = 160
                    ws.add_image(image, ws.cell(row=row_index, column=screenshot_column).coordinate)
                    ws.row_dimensions[row_index].height = 122
            except Exception as exc:
                logger.warning("导出站点截图失败：%s", exc)

        if favicon_column:
            ws.column_dimensions[ws.cell(row=1, column=favicon_column).column_letter].width = 12
        if screenshot_column:
            ws.column_dimensions[ws.cell(row=1, column=screenshot_column).column_letter].width = 42

    def finger_site_map(self):
        result = {}
        query = utils.build_task_data_query(self.task_id)
        sites = utils.conn_db("site").find(
            query, {"site": 1, "title": 1, "status": 1, "finger.name": 1}
        )
        for site in sites:
            summary = "{} | {} | {}".format(
                site.get("site") or site.get("url") or "-",
                site.get("title") or "-",
                self.display_value(site.get("status")),
            )
            for finger in site.get("finger") or []:
                if not isinstance(finger, dict):
                    continue
                name = str(finger.get("name") or "").strip().lower()
                if name and summary not in result.setdefault(name, []):
                    result[name].append(summary)
        return result

    def format_ports(self, port_info):
        rows = []
        for port in port_info or []:
            if not isinstance(port, dict):
                continue
            port_id = port.get("port_id", "-")
            protocol = port.get("protocol") or "tcp"
            service = port.get("service_name") or "-"
            product = " ".join(
                str(value).strip() for value in (port.get("product"), port.get("version"))
                if value not in (None, "")
            ) or "-"
            rows.append("{}/{} | {} | {}".format(port_id, protocol, service, product))
        return "\n".join(rows) or "-"

    def format_detail(self, value):
        if value in (None, "", [], {}):
            return "-"
        if isinstance(value, dict):
            lines = []
            for key, child in value.items():
                child_text = self.format_detail(child)
                if "\n" in child_text:
                    child_text = "\n".join("  " + line for line in child_text.splitlines())
                    lines.append("{}:\n{}".format(key, child_text))
                else:
                    lines.append("{}: {}".format(key, child_text))
            return "\n".join(lines) or "-"
        if isinstance(value, (list, tuple, set)):
            return "\n".join(
                "- {}".format(self.format_detail(child)) for child in value
            ) or "-"
        return str(value)

    def clean_document(self, collection, item):
        raw_favicon = item.get("favicon")
        favicon = raw_favicon if isinstance(raw_favicon, dict) else {}
        cert = item.get("cert") or {}
        validity = cert.get("validity") or {}
        fingerprint = cert.get("fingerprint") or {}
        extensions = cert.get("extensions") or {}
        geo_city = item.get("geo_city") or {}
        geo_asn = item.get("geo_asn") or {}

        if collection == "site":
            return {
                "站点": item.get("site") or "-",
                "主机名": item.get("hostname") or "-",
                "关联IP": item.get("ip") or "-",
                "标题": item.get("title") or "-",
                "状态码": self.display_value(item.get("status")),
                "Web服务": item.get("http_server") or "-",
                "响应长度": self.display_value(item.get("body_length")),
                "指纹": self.format_fingers(item.get("finger")),
                "响应头": self.format_headers(item.get("headers")),
                "Favicon图标": "" if self.has_favicon_data(item) else "-",
                "Favicon地址": favicon.get("url") or "-",
                "Favicon Hash": favicon.get("hash") or item.get("favicon_hash") or "-",
                "标签": self.format_tags(item.get("tags") or item.get("tag")),
                "入口站点": "是" if item.get("is_entry") or item.get("isEntry") else "否",
                "站点截图": "" if item.get("screenshot") else "-",
                "截图路径": item.get("screenshot") or "-",
                "根域名": item.get("fld") or "-",
            }
        if collection == "domain":
            return {
                "域名": item.get("domain") or "-",
                "解析状态": "解析失败" if item.get("resolve_failed") else "解析成功",
                "解析类型": item.get("type") or "-",
                "记录值": self.join_values(item.get("record")),
                "关联IP": self.join_values(item.get("ips")),
                "发现来源": self.format_sources(item),
                "状态说明": item.get("resolve_message") or "-",
                "根域名": item.get("fld") or "-",
            }
        if collection == "ip":
            location = self.join_values([
                geo_city.get("country_name"), geo_city.get("region_name"), geo_city.get("city"),
            ])
            return {
                "IP": item.get("ip") or "-",
                "IP类型": item.get("ip_type") or "-",
                "关联域名": self.join_values(item.get("domain")),
                "开放端口数": len(item.get("port_info") or []),
                "端口详情（端口/协议 | 服务 | 产品版本）": self.format_ports(item.get("port_info")),
                "操作系统": (item.get("os_info") or {}).get("name") or "-",
                "操作系统详情": self.format_detail(item.get("os_info")),
                "地理位置": location,
                "地理信息详情": self.format_detail(geo_city),
                "ASN": self.display_value(geo_asn.get("number")),
                "ASN组织": geo_asn.get("organization") or "-",
                "ASN详情": self.format_detail(geo_asn),
                "CDN": item.get("cdn_name") or "-",
            }
        if collection == "service":
            service_info = item.get("service_info") or []
            rows = []
            for info in service_info:
                if not isinstance(info, dict):
                    continue
                rows.append({
                    "服务名称": item.get("service_name") or "-",
                    "IP": info.get("ip") or "-",
                    "端口": self.display_value(info.get("port_id")),
                    "产品": info.get("product") or "-",
                    "版本": info.get("version") or "-",
                })
            return rows or [{
                "服务名称": item.get("service_name") or "-",
                "IP": "-", "端口": "-", "产品": "-", "版本": "-",
            }]
        if collection == "cert":
            return {
                "主机": "{}:{}".format(item.get("ip", "-"), item.get("port", "-")),
                "主题名称": cert.get("subject_dn") or "-",
                "签发者名称": cert.get("issuer_dn") or "-",
                "备用名称": self.join_values(extensions.get("subjectAltName")),
                "序列号": cert.get("serial_number") or "-",
                "生效时间": validity.get("start") or "-",
                "过期时间": validity.get("end") or "-",
                "是否过期": (
                    "-" if "expired" not in validity
                    else ("是" if validity.get("expired") else "否")
                ),
                "证书版本": self.display_value(cert.get("version")),
                "签名算法": cert.get("signature_algorithm") or "-",
                "SHA-256": fingerprint.get("sha256") or "-",
                "SHA-1": fingerprint.get("sha1") or "-",
                "MD5": fingerprint.get("md5") or "-",
                "主题详情": self.format_detail(cert.get("subject")),
                "签发者详情": self.format_detail(cert.get("issuer")),
                "扩展信息": self.format_detail(extensions),
            }
        if collection == "fileleak":
            return {
                "所属站点": item.get("site") or "-",
                "泄露URL": item.get("url") or "-",
                "标题": item.get("title") or "-",
                "状态码": self.display_value(item.get("status_code")),
                "响应长度": self.display_value(item.get("content_length")),
            }
        if collection == "url":
            return {
                "URL": item.get("url") or "-",
                "所属站点": item.get("site") or "-",
                "抓取状态": "抓取失败" if item.get("fetch_failed") else "抓取成功",
                "失败说明": item.get("fetch_message") or "-",
                "标题": item.get("title") or "-",
                "状态码": self.display_value(item.get("status_code")),
                "响应长度": (
                    "-" if item.get("fetch_failed")
                    else self.display_value(item.get("content_length"))
                ),
                "发现来源": self.format_sources(item),
                "根域名": item.get("fld") or "-",
            }
        if collection == "vuln":
            return {
                "漏洞名称": item.get("vul_name") or "-",
                "目标": item.get("target") or "-",
                "插件名称": item.get("plg_name") or "-",
                "类别": item.get("plg_type") or "-",
                "应用名称": item.get("app_name") or "-",
                "验证信息": item.get("verify_data") or item.get("proof") or "-",
                "验证详情": self.format_detail(item.get("verify_obj")),
                "危害等级": item.get("severity") or "-",
                "漏洞描述": item.get("description") or "-",
                "修复建议": item.get("remediation") or "-",
                "参考链接": self.join_values(item.get("references")),
                "发现时间": item.get("save_date") or "-",
            }
        if collection == "npoc_service":
            return {
                "协议": item.get("scheme") or "-",
                "主机": item.get("host") or "-",
                "端口": self.display_value(item.get("port")),
                "目标": item.get("target") or "-",
                "保存时间": item.get("save_date") or "-",
            }
        if collection == "cip":
            return {
                "C段": item.get("cidr_ip") or "-",
                "IP数量": item.get("ip_count", len(item.get("ip_list") or [])),
                "IP列表": self.join_values(item.get("ip_list")),
                "域名数量": item.get("domain_count", len(item.get("domain_list") or [])),
                "域名列表": self.join_values(item.get("domain_list")),
            }
        if collection == "nuclei_result":
            return {
                "漏洞名称": item.get("vuln_name") or "-",
                "危害等级": item.get("vuln_severity") or "-",
                "目标": item.get("target") or "-",
                "漏洞URL": item.get("vuln_url") or "-",
                "模板ID": item.get("template_id") or "-",
                "模板地址": item.get("template_url") or "-",
                "验证命令": item.get("verify_command") or item.get("curl_command") or "-",
                "发现时间": item.get("save_date") or "-",
            }
        if collection == "stat_finger":
            return {
                "指纹名称": item.get("name") or "-",
                "站点数量": item.get("cnt", 0),
                "关联站点（URL | 标题 | 状态码）": self.join_values(
                    item.get("_export_related_sites")
                ),
            }
        if collection == "wih":
            return {
                "记录类型": item.get("record_type") or "-",
                "提取内容": item.get("content") or "-",
                "来源JS/页面": item.get("source") or "-",
                "所属站点": item.get("site") or "-",
            }
        if collection == "syslog":
            utils.format_syslog_item(item)
            return {
                "级别": item.get("level") or "info",
                "时间": item.get("create_time") or "-",
                "标题": item.get("title") or "系统运行",
                "详细信息": item.get("message") or "-",
            }
        return {}

    def build_clean_documents_xl(self, collection, title, documents):
        documents = list(documents)
        if collection == "stat_finger" and self.task_id:
            related_sites = self.finger_site_map()
            for document in documents:
                name = str(document.get("name") or "").strip().lower()
                document["_export_related_sites"] = related_sites.get(name, [])
        rows = []
        for document in documents:
            cleaned = self.clean_document(collection, document)
            if isinstance(cleaned, list):
                rows.extend(row for row in cleaned if row)
            elif cleaned:
                rows.append(cleaned)
        if not rows:
            return False

        columns = []
        for row in rows:
            for column in row:
                if column not in columns:
                    columns.append(column)

        ws = self.wb.create_sheet(title=title[:31])
        ws.append(columns)
        for cell in ws[1]:
            cell.font = Font(name="Consolas", bold=True, color="111111")
            cell.alignment = Alignment(vertical="top", wrap_text=True)
        for row in rows:
            ws.append([self.serialize_cell(row.get(column, "-")) for column in columns])
        for row in ws.iter_rows(min_row=2):
            for cell in row:
                cell.alignment = Alignment(vertical="top", wrap_text=True)
        ws.freeze_panes = "A2"
        ws.auto_filter.ref = ws.dimensions
        for index, column in enumerate(columns, start=1):
            width = len(column) + 2
            for row in rows[:200]:
                value = str(row.get(column, ""))
                width = max(width, max((len(line) for line in value.splitlines()), default=0) + 2)
            ws.column_dimensions[ws.cell(row=1, column=index).column_letter].width = min(width, 60)
        if collection == "site":
            self.add_site_images(ws, documents)
        return True

    def build_clean_collection_xl(self, collection, title, query=None):
        query = query or (
            {"task_id": self.task_id}
            if collection == "syslog"
            else utils.build_task_data_query(self.task_id)
        )
        projection = {"body": 0}
        if collection != "site":
            projection["favicon.data"] = 0
        documents = list(utils.conn_db(collection).find(
            query, projection
        ))
        return self.build_clean_documents_xl(collection, title, documents)

    def build_task_info_xl(self, task_data):
        """将任务本身的配置、状态和统计信息写入表格。"""
        ws = self.wb.create_sheet(title="任务信息", index=0)
        ws.append(["字段", "值"])
        for cell in ws[1]:
            cell.font = Font(name="Consolas", bold=True, color="111111")

        fields = (
            ("任务ID", task_data.get("_id")),
            ("任务名称", task_data.get("name")),
            ("扫描目标", task_data.get("target")),
            ("任务类型", task_data.get("type")),
            ("任务状态", task_data.get("status")),
            ("创建时间", task_data.get("start_time") or task_data.get("create_time")),
            ("结束时间", task_data.get("end_time")),
            ("扫描配置", self.format_detail(task_data.get("options"))),
            ("结果统计", self.format_detail(task_data.get("statistic"))),
            ("阶段耗时", self.format_detail(task_data.get("service"))),
            ("阶段错误", self.format_detail(task_data.get("stage_errors"))),
        )
        for field, value in fields:
            ws.append([field, self.serialize_cell(value if value not in (None, "") else "-")])
        ws.column_dimensions['A'].width = 38
        ws.column_dimensions['B'].width = 80
        ws.freeze_panes = "A2"
        ws.auto_filter.ref = ws.dimensions

    def build_statist(self):
        statist = port_service_product_statist(self.task_id)
        ws = self.wb.create_sheet(title="资产统计")
        ws.column_dimensions['A'].width = 20.0
        ws.column_dimensions['F'].width = 20.0
        ws.column_dimensions['K'].width = 40.0
        ws["A1"] = "端口信息统计"
        ws["F1"] = "系统服务信息统计"
        ws["K1"] = "软件产品信息统计"

        ports = ["端口", "数量", "占比"]
        port_percent_list = statist["port_percent_list"]
        port_total = statist["port_total"]
        for port_info in port_percent_list:
            ports.append(port_info["port_id"])
            ports.append(port_info["amount"])
            ports.append(port_info["percent"])

        cnt = 0
        for row in range(5, 27):
            for col in range(1, 4):
                if cnt >= len(ports):
                    continue
                ws.cell(column=col, row=row, value=ports[cnt])
                cnt += 1

        ws["A27"] = "端口开放总数"
        ws["A28"] = port_total

        services = ["系统服务", "数量", "占比"]
        service_percent_list = statist["service_percent_list"]
        if len(service_percent_list) >= 0:
            service_total = statist["service_total"]
            for port_info in service_percent_list:
                services.append(port_info["service_name"])
                services.append(port_info["amount"])
                services.append(port_info["percent"])
            cnt = 0
            for row in range(5, 27):
                for col in range(6, 9):
                    if cnt >= len(services):
                        continue
                    ws.cell(column=col, row=row, value=services[cnt])
                    cnt += 1
            ws["F27"] = "系统服务类别总数"
            ws["F28"] = service_total

        product = ["产品", "数量", "占比"]
        product_percent_list = statist["product_percent_list"]
        if len(product_percent_list) >= 0:
            product_total = statist["product_total"]
            for port_info in product_percent_list:
                product.append(port_info["product"])
                product.append(port_info["amount"])
                product.append(port_info["percent"])
            cnt = 0
            for row in range(5, 27):
                for col in range(11, 14):
                    if cnt >= len(product):
                        continue
                    ws.cell(column=col, row=row, value=product[cnt])
                    cnt += 1
            ws["K27"] = "产品类别总数"
            ws["K28"] = product_total

        self.set_style(ws)

    def run(self):
        task_data = get_task_data(self.task_id)
        if not task_data:
            print("not found {}".format(self.task_id))
            return

        self.build_task_info_xl(task_data)
        self.build_statist()
        for collection, title in CLEAN_EXPORT_SHEETS:
            self.build_clean_collection_xl(collection, title)

        output = BytesIO()
        self.wb.save(output)
        return output.getvalue()


def export_xingxun(task_id):
    task_id = task_id.strip()
    save = SaveTask(task_id)
    return save.run()


def export_collection(task_id, collection, title, query=None):
    """使用与任务总报告相同的清洗规则导出单类结果。"""
    saver = SaveTask(task_id)
    if not saver.build_clean_collection_xl(collection, title, query=query):
        return None

    output = BytesIO()
    saver.wb.save(output)
    return output.getvalue()


def export_documents(collection, title, documents):
    saver = SaveTask("")
    if not saver.build_clean_documents_xl(collection, title, documents):
        return None

    output = BytesIO()
    saver.wb.save(output)
    return output.getvalue()
