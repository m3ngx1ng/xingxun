import os
import re
from urllib.parse import urlparse

from flask_restx import Namespace, Resource, fields
from app.utils.security_policy import get_security_policy, update_security_policy
from app.utils.performance_config import (
    PERFORMANCE_SETTINGS,
    get_performance_config,
    get_performance_limits,
    get_performance_settings,
    update_performance_settings,
)
from app.utils.wih_config import (
    dump_wih_rule_document,
    get_stored_wih_rule_document,
    get_wih_rule_settings,
    get_wih_rule_defaults,
    merge_wih_rule_document,
    normalize_wih_rule_config,
    parse_wih_rule_yaml,
)
from . import XingxunResource
from app.utils import auth, get_logger

ns = Namespace("system_config", description="系统配置API")
logger = get_logger()

SECRET_MASK = "********"
SENSITIVE_KEYS = ("key", "token", "password", "secret", "cookie", "webhook")


def _mask_secret(value):
    return SECRET_MASK if value else value


def _mask_connection_url(value):
    if not value:
        return value
    return re.sub(r"(://[^:/@]+:)[^@]+(@)", r"\1********\2", value)


def _normalize_proxy_url(value, current=""):
    value = str(value or "").strip()
    if value == _mask_connection_url(current):
        value = current
    if not value:
        return ""
    if SECRET_MASK in value:
        raise ValueError("代理密码已隐藏，修改地址时请重新输入完整代理地址")

    parsed = urlparse(value)
    if parsed.scheme not in {"http", "https"} or not parsed.hostname:
        raise ValueError("代理地址必须是 http:// 或 https:// 地址")
    try:
        port = parsed.port
    except ValueError:
        raise ValueError("代理端口不合法")
    if port is not None and not 1 <= port <= 65535:
        raise ValueError("代理端口必须在1到65535之间")
    if parsed.path not in {"", "/"} or parsed.params or parsed.query or parsed.fragment:
        raise ValueError("代理地址不允许携带路径、查询参数或片段")
    return value


def _normalize_nmap_proxy_url(value):
    """Nmap 原生代理仅接受单个无认证 HTTP/SOCKS4 地址。"""
    value = str(value or "").strip()
    if not value:
        return ""
    parsed = urlparse(value)
    if parsed.scheme not in {"http", "socks4"} or not parsed.hostname:
        raise ValueError("Nmap 原生代理必须是 http:// 或 socks4:// 地址")
    if parsed.username is not None or parsed.password is not None:
        raise ValueError("Nmap 原生代理不支持用户名密码认证")
    try:
        port = parsed.port
    except ValueError:
        raise ValueError("Nmap 原生代理端口不合法")
    if port is None or not 1 <= port <= 65535:
        raise ValueError("Nmap 原生代理必须指定1到65535之间的端口")
    if (parsed.path not in {"", "/"} or parsed.params or parsed.query or parsed.fragment
            or "," in value or any(char.isspace() for char in value)):
        raise ValueError("Nmap 原生代理只支持单个地址，不允许路径、查询参数、片段或空白字符")
    return value.rstrip("/")


def _mask_nested(value, key=""):
    if isinstance(value, dict):
        return {k: _mask_nested(v, k) for k, v in value.items()}
    if any(word in key.lower() for word in SENSITIVE_KEYS):
        return _mask_secret(value)
    return value


def _restore_masked(value, current):
    if value == SECRET_MASK:
        return current
    if isinstance(value, dict):
        current = current if isinstance(current, dict) else {}
        return {
            key: _restore_masked(item, current.get(key))
            for key, item in value.items()
        }
    return value


def _set_secret(doc, key, value):
    if value != SECRET_MASK:
        doc[key] = value


def _normalize_search_templates(value, label):
    lines = []
    for raw_line in str(value or "").splitlines():
        line = raw_line.strip()
        if not line:
            continue
        if "{domain}" not in line:
            raise ValueError(f"{label}每一行都必须包含 {{domain}} 占位符")
        if len(line) > 300:
            raise ValueError(f"{label}单行不能超过300个字符")
        if line not in lines:
            lines.append(line)
    if not lines:
        raise ValueError(f"{label}至少需要一条有效语法")
    return "\n".join(lines[:20])


# 定义输入模型用于Swagger和校验
security_policy_model = ns.model('SecurityPolicy', {
    'black_ips': fields.List(fields.String, required=True, description='IP黑名单(CIDR格式)'),
    'forbidden_domains': fields.List(fields.String, required=True, description='禁止扫描域名(后缀)')
})

performance_model = ns.model('Performance', {
    key: fields.Integer(required=False, description=spec['label'])
    for key, spec in PERFORMANCE_SETTINGS.items()
})

@ns.route('/security_policy')
class SecurityPolicy(XingxunResource):
    @auth
    def get(self):
        """
        获取安全策略（IP黑名单与禁止域名）
        """
        black_ips, forbidden_domains = get_security_policy()
        return {
            "code": 200,
            "message": "success",
            "data": {
                "black_ips": black_ips,
                "forbidden_domains": forbidden_domains
            }
        }

    @auth
    @ns.expect(security_policy_model)
    def post(self):
        """
        更新安全策略（IP黑名单与禁止域名）
        """
        args = self.get_parser(security_policy_model).parse_args()
        black_ips = args.get('black_ips', [])
        forbidden_domains = args.get('forbidden_domains', [])

        # 简单过滤空值并去重
        black_ips = list(set([ip.strip() for ip in black_ips if ip.strip()]))
        forbidden_domains = list(set([domain.strip() for domain in forbidden_domains if domain.strip()]))

        update_security_policy(black_ips, forbidden_domains)

        return {
            "code": 200,
            "message": "安全策略更新成功"
        }

@ns.route('/performance')
class Performance(XingxunResource):
    @auth
    def get(self):
        """
        获取性能配置
        """
        values, options = get_performance_settings()
        limits = get_performance_limits()
        return {
            "code": 200,
            "message": "success",
            "data": {
                **values,
                "options": options,
                "max_celery_concurrency": limits["max_celery_concurrency"],
                "cpu_capacity": limits["cpu_capacity"],
            }
        }

    @auth
    @ns.expect(performance_model)
    def post(self):
        """
        更新性能配置；扫描 Worker 并发支持热扩缩容，其余启动参数重启生效。
        """
        from flask import request

        request_data = request.get_json(silent=True) or {}
        if not isinstance(request_data, dict):
            return {"code": 400, "message": "性能配置格式错误"}

        values = {}
        for key in PERFORMANCE_SETTINGS:
            if key not in request_data:
                continue
            value = request_data[key]
            if isinstance(value, bool):
                return {"code": 400, "message": f"{key} 必须是整数"}
            try:
                values[key] = int(value)
            except (TypeError, ValueError):
                return {"code": 400, "message": f"{key} 必须是整数"}

        if not values:
            return {"code": 400, "message": "没有可保存的性能配置"}

        old_concurrency = get_performance_config()
        old_values, _ = get_performance_settings()
        normalized = update_performance_settings(values)
        new_concurrency = normalized.get("celery_concurrency", old_concurrency)
        diff = new_concurrency - old_concurrency

        messages = ["性能配置更新成功"]
        if "syslog_retention_days" in normalized:
            try:
                from app.utils.syslog_retention import ensure_syslog_retention
                deleted = ensure_syslog_retention(
                    normalized["syslog_retention_days"]
                )
                messages.append(
                    "页面日志保留时间已更新为{}天，清理超期日志{}条".format(
                        normalized["syslog_retention_days"], deleted
                    )
                )
            except Exception as exc:
                logger.exception(exc)
                messages.append("页面日志保留时间已保存，但TTL索引更新失败")
        if "celery_concurrency" in normalized and diff != 0:
            try:
                from app.celerytask import celery as celery_app
                active_nodes = celery_app.control.inspect(timeout=1.0).ping()
                if active_nodes:
                    target_nodes = [
                        node for node in active_nodes.keys()
                        if node.startswith("xingxuntask@")
                    ]
                    if target_nodes:
                        if diff > 0:
                            celery_app.control.broadcast('pool_grow', n=diff, destination=target_nodes)
                            messages.append(f"扫描 Worker 已热扩容 {diff} 个进程")
                        else:
                            celery_app.control.broadcast('pool_shrink', n=abs(diff), destination=target_nodes)
                            messages.append(f"扫描 Worker 已热回收 {abs(diff)} 个进程")
                    else:
                        messages.append("未找到扫描 Worker，扫描并发将在重启后生效")
                else:
                    messages.append("Celery 未响应，扫描并发将在重启后生效")
            except Exception:
                messages.append("扫描 Worker 热更新失败，请重启 xingxun-worker")

        restart_keys = [
            key for key in normalized
            if PERFORMANCE_SETTINGS[key]["restart"]
            and old_values.get(key) != normalized[key]
            and key != "celery_concurrency"
        ]
        if restart_keys:
            messages.append("进程启动参数已保存，重启对应容器后生效")

        current_values, options = get_performance_settings()

        return {
            "code": 200,
            "message": "；".join(messages),
            "data": {
                **current_values,
                "options": options,
            },
        }


@ns.route('/general')
class GeneralConfig(XingxunResource):
    @auth
    def get(self):
        """
        获取常规全局配置 (混合数据库与yaml默认配置)
        """
        from app.config import Config
        from app.agent import config as agent_config

        wih_rule_config, wih_rule_options = get_wih_rule_settings(
            Config.WIH_RULE_PATH
        )
        agent_current = agent_config.load()

        data = {
            "celery_broker_url": _mask_connection_url(Config.CELERY_BROKER_URL),
            "mongo_url": _mask_connection_url(Config.MONGO_URL),
            "mongo_db": Config.MONGO_DB,
            "geoip_city": Config.GEOIP_CITY,
            "geoip_asn": Config.GEOIP_ASN,

            # 三方API配置页使用密码输入框隐藏凭证，用户可通过
            # 小眼睛显示真实值。该接口已强制登录鉴权。
            "fofa_key": Config.FOFA_KEY,
            "fofa_url": Config.FOFA_URL,
            "fofa_max_page": Config.FOFA_MAX_PAGE,
            "fofa_page_size": Config.FOFA_PAGE_SIZE,
            "so_search_cookie": Config.SO_SEARCH_COOKIE,
            "bing_search_cookie": Config.BING_SEARCH_COOKIE,
            "search_engine_user_agent": Config.SEARCH_ENGINE_USER_AGENT,
            "so_search_query_templates": Config.SO_SEARCH_QUERY_TEMPLATES,
            "bing_search_query_templates": Config.BING_SEARCH_QUERY_TEMPLATES,
            "github_token": Config.GITHUB_TOKEN,

            "riskbird_enabled": bool(Config.RISKBIRD_ENABLED),
            "riskbird_token": Config.RISKBIRD_TOKEN,
            "company_query_proxy_url": _mask_connection_url(Config.COMPANY_QUERY_PROXY_URL),
            "external_command_proxy_url": _mask_connection_url(Config.EXTERNAL_COMMAND_PROXY_URL),
            "nmap_proxy_url": Config.NMAP_PROXY_URL,
            "github_proxy_url": _mask_connection_url(Config.GITHUB_PROXY_URL),

            "proxy_url": _mask_connection_url(Config.PROXY_URL),
            "port_top_10": Config.TOP_10,
            "domain_brute_concurrent": Config.DOMAIN_BRUTE_CONCURRENT,
            "alt_dns_concurrent": Config.ALT_DNS_CONCURRENT,

            "file_leak_dict": Config.FILE_LEAK_TOP_2k,
            "domain_dict": Config.DOMAIN_DICT_2W,

            "auth": Config.AUTH,
            "api_key": _mask_secret(Config.API_KEY),

            "webhook_url": _mask_secret(Config.WEB_HOOK_URL),
            "webhook_token": _mask_secret(Config.WEB_HOOK_TOKEN),

            "dingding": {
                "secret": _mask_secret(Config.DINGDING_SECRET),
                "access_token": _mask_secret(Config.DINGDING_ACCESS_TOKEN)
            },
            "feishu": {
                "webhook_url": _mask_secret(Config.FEISHU_WEBHOOK),
                "secret": _mask_secret(Config.FEISHU_SECRET)
            },
            "wxwork": {
                "webhook_url": _mask_secret(Config.WX_WORK_WEBHOOK)
            },
            "telegram": {
                "bot_token": _mask_secret(Config.TG_BOT_TOKEN),
                "chat_id": Config.TG_CHAT_ID
            },
            "email": {
                "host": Config.EMAIL_HOST,
                "port": Config.EMAIL_PORT,
                "username": Config.EMAIL_USERNAME,
                "password": _mask_secret(Config.EMAIL_PASSWORD),
                "to": Config.EMAIL_TO
            },
            "query_plugin_config": Config.QUERY_PLUGIN_CONFIG,
            "mcp_config": _mask_nested(Config.MCP_CONFIG),
            # 02：agent_config.masked 已按字段掩码，不能再走 _mask_nested，
            # 否则 max_output_tokens / daily_token_limit 等含 token 的数值字段会被掩成字符串。
            "agent_config": agent_config.masked(agent_current),
            "agent_ready": agent_config.is_ready(agent_current),
            "wih_rule_config": wih_rule_config,
            "wih_rule_options": wih_rule_options,
            "push_options": Config.PUSH_OPTIONS
        }

        return {
            "code": 200,
            "message": "success",
            "data": data
        }

    @auth
    def post(self):
        """
        保存常规全局配置
        """
        from flask import request
        from app.utils.conn import conn_db
        from app.config import Config, clear_system_config_cache

        req_data = request.json
        if not req_data:
            return {"code": 400, "message": "请求体为空"}

        doc = {}
        # 外部API
        if "fofa_key" in req_data: _set_secret(doc, "fofa_key", req_data["fofa_key"])
        if "fofa_url" in req_data: doc["fofa_url"] = req_data["fofa_url"]
        if "fofa_max_page" in req_data and req_data["fofa_max_page"] is not None: doc["fofa_max_page"] = int(req_data["fofa_max_page"] or 0)
        if "fofa_page_size" in req_data and req_data["fofa_page_size"] is not None: doc["fofa_page_size"] = int(req_data["fofa_page_size"] or 0)
        
        if "so_search_cookie" in req_data: _set_secret(doc, "so_search_cookie", req_data["so_search_cookie"])
        if "bing_search_cookie" in req_data: _set_secret(doc, "bing_search_cookie", req_data["bing_search_cookie"])
        if "search_engine_user_agent" in req_data:
            doc["search_engine_user_agent"] = str(
                req_data["search_engine_user_agent"] or ""
            ).strip()[:500]
        for key, label in (
            ("so_search_query_templates", "360搜索语法"),
            ("bing_search_query_templates", "必应搜索语法"),
        ):
            if key not in req_data:
                continue
            try:
                doc[key] = _normalize_search_templates(req_data[key], label)
            except ValueError as exc:
                return {"code": 400, "message": str(exc)}
        if "github_token" in req_data: _set_secret(doc, "github_token", req_data["github_token"])

        if "riskbird_enabled" in req_data: doc["riskbird_enabled"] = bool(req_data["riskbird_enabled"])
        if "riskbird_token" in req_data: _set_secret(doc, "riskbird_token", req_data["riskbird_token"])
        if "company_query_proxy_url" in req_data:
            try:
                doc["company_query_proxy_url"] = _normalize_proxy_url(
                    req_data["company_query_proxy_url"],
                    Config.COMPANY_QUERY_PROXY_URL,
                )
            except ValueError as exc:
                return {"code": 400, "message": str(exc)}
        for key, config_value in (
            ("external_command_proxy_url", Config.EXTERNAL_COMMAND_PROXY_URL),
            ("github_proxy_url", Config.GITHUB_PROXY_URL),
            ("proxy_url", Config.PROXY_URL),
        ):
            if key not in req_data:
                continue
            try:
                doc[key] = _normalize_proxy_url(req_data[key], config_value)
            except ValueError as exc:
                return {"code": 400, "message": str(exc)}

        if "nmap_proxy_url" in req_data:
            try:
                doc["nmap_proxy_url"] = _normalize_nmap_proxy_url(req_data["nmap_proxy_url"])
            except ValueError as exc:
                return {"code": 400, "message": str(exc)}

        # 代理与并发
        if "port_top_10" in req_data: doc["port_top_10"] = req_data["port_top_10"]
        dns_concurrency_fields = {
            "domain_brute_concurrent": "常规域名爆破并发数",
            "alt_dns_concurrent": "DNS智能生成并发数",
        }
        for key, label in dns_concurrency_fields.items():
            if key not in req_data or req_data[key] is None:
                continue
            try:
                value = int(req_data[key])
            except (TypeError, ValueError):
                return {"code": 400, "message": f"{label}必须是整数"}
            if not 1 <= value <= 5000:
                return {"code": 400, "message": f"{label}必须在1到5000之间"}
            doc[key] = value

        # 字典
        if "file_leak_dict" in req_data: doc["file_leak_dict"] = req_data["file_leak_dict"]
        if "domain_dict" in req_data: doc["domain_dict"] = req_data["domain_dict"]

        # 认证
        if "auth" in req_data:
            if not req_data["auth"] and os.getenv("XINGXUN_ALLOW_DISABLE_AUTH") != "1":
                return {"code": 400, "message": "服务器部署默认禁止关闭身份认证"}
            doc["auth"] = bool(req_data["auth"])
        if "api_key" in req_data: _set_secret(doc, "api_key", req_data["api_key"])

        # Webhook
        if "webhook_url" in req_data: _set_secret(doc, "webhook_url", req_data["webhook_url"])
        if "webhook_token" in req_data: _set_secret(doc, "webhook_token", req_data["webhook_token"])

        # 消息推送
        if "dingding" in req_data:
            _set_secret(doc, "dingding_secret", req_data["dingding"].get("secret"))
            _set_secret(doc, "dingding_access_token", req_data["dingding"].get("access_token"))
        if "feishu" in req_data:
            _set_secret(doc, "feishu_webhook", req_data["feishu"].get("webhook_url"))
            _set_secret(doc, "feishu_secret", req_data["feishu"].get("secret"))
        if "wxwork" in req_data:
            _set_secret(doc, "wx_work_webhook", req_data["wxwork"].get("webhook_url"))
        if "telegram" in req_data:
            _set_secret(doc, "tg_bot_token", req_data["telegram"].get("bot_token"))
            doc["tg_chat_id"] = req_data["telegram"].get("chat_id")
        if "email" in req_data:
            doc["email_host"] = req_data["email"].get("host")
            doc["email_port"] = req_data["email"].get("port")
            doc["email_username"] = req_data["email"].get("username")
            _set_secret(doc, "email_password", req_data["email"].get("password"))
            doc["email_to"] = req_data["email"].get("to")
        if "query_plugin_config" in req_data:
            doc["query_plugin_config"] = _restore_masked(
                req_data["query_plugin_config"],
                Config.QUERY_PLUGIN_CONFIG,
            )
        if "mcp_config" in req_data:
            from app.mcp import normalize_settings
            try:
                current_mcp = conn_db('system_config').find_one(
                    {"_id": "general_config"}, {"mcp_config": 1}
                ) or {}
                doc["mcp_config"] = normalize_settings(
                    req_data["mcp_config"], current_mcp.get("mcp_config", {})
                )
            except ValueError as exc:
                return {"code": 400, "message": str(exc)}
        if "agent_config" in req_data:
            from app.agent import config as agent_settings
            try:
                current_agent = conn_db('system_config').find_one(
                    {"_id": "general_config"}, {"agent_config": 1}
                ) or {}
                doc["agent_config"] = agent_settings.normalize_settings(
                    req_data["agent_config"], current_agent.get("agent_config", {})
                )
            except ValueError as exc:
                return {"code": 400, "message": str(exc)}
        if "wih_rule_config" in req_data:
            try:
                current_document = get_stored_wih_rule_document(
                    Config.WIH_RULE_PATH
                )
                defaults = get_wih_rule_defaults(current_document)
                doc["wih_rule_config"] = normalize_wih_rule_config(
                    req_data["wih_rule_config"], defaults, strict=True
                )
                doc["wih_rule_yaml"] = dump_wih_rule_document(
                    merge_wih_rule_document(
                        current_document, doc["wih_rule_config"]
                    )
                )
            except ValueError as exc:
                return {"code": 400, "message": str(exc)}
        if "push_options" in req_data: doc["push_options"] = req_data["push_options"]

        conn_db('system_config').update_one(
            {"_id": "general_config"},
            {"$set": doc},
            upsert=True
        )

        # 清除缓存
        clear_system_config_cache()
        logger.info(
            "系统全局配置已更新",
            extra={"log_title": "配置更新", "important": True},
        )

        return {
            "code": 200,
            "message": "全局配置更新成功"
        }


@ns.route('/wih_rules')
class WihRules(XingxunResource):
    @auth
    def get(self):
        """读取当前生效的WIH完整YAML规则。"""
        from app.config import Config

        document = get_stored_wih_rule_document(Config.WIH_RULE_PATH)
        values, options = get_wih_rule_settings(Config.WIH_RULE_PATH)
        document = merge_wih_rule_document(document, values)
        return {
            "code": 200,
            "message": "success",
            "data": {
                "content": dump_wih_rule_document(document),
                "values": values,
                "options": options,
            },
        }

    @auth
    def post(self):
        """校验并保存WIH完整YAML规则。"""
        from flask import request
        from app.utils.conn import conn_db

        request_data = request.get_json(silent=True) or {}
        try:
            document = parse_wih_rule_yaml(request_data.get("content"))
            values = get_wih_rule_defaults(document)
            content = dump_wih_rule_document(document)
        except ValueError as exc:
            return {"code": 400, "message": str(exc)}

        conn_db("system_config").update_one(
            {"_id": "general_config"},
            {"$set": {
                "wih_rule_yaml": content,
                "wih_rule_config": values,
            }},
            upsert=True,
        )
        logger.info(
            "WIH完整规则已更新，共%s条", len(document["rules"]),
            extra={"log_title": "配置更新", "important": True},
        )
        return {
            "code": 200,
            "message": "WIH规则保存成功，新执行任务即时生效",
            "data": {
                "content": content,
                "values": values,
            },
        }


@ns.route('/wih_rules/reset')
class WihRulesReset(XingxunResource):
    @auth
    def post(self):
        """恢复镜像内置的WIH默认规则。"""
        from app.config import Config
        from app.utils.conn import conn_db

        conn_db("system_config").update_one(
            {"_id": "general_config"},
            {"$unset": {
                "wih_rule_yaml": "",
                "wih_rule_config": "",
            }},
        )
        document = get_stored_wih_rule_document(Config.WIH_RULE_PATH)
        values, options = get_wih_rule_settings(Config.WIH_RULE_PATH)
        logger.warning(
            "WIH规则已恢复为系统默认",
            extra={"log_title": "配置更新", "important": True},
        )
        return {
            "code": 200,
            "message": "WIH规则已恢复默认",
            "data": {
                "content": dump_wih_rule_document(document),
                "values": values,
                "options": options,
            },
        }

@ns.route('/test_push')
class TestPush(XingxunResource):
    @auth
    def post(self):
        """
        测试消息推送配置
        """
        from flask import request
        from app.utils.push import dingding_send, feishu_send, wx_work_send, send_email, telegram_send
        from app.utils import http_req

        req_data = request.json
        if not req_data:
            return {"code": 400, "message": "请求体为空"}

        push_type = req_data.get("push_type")
        config = req_data.get("config", {})
        from app.config import Config

        saved_config = {
            "dingding": {
                "access_token": Config.DINGDING_ACCESS_TOKEN,
                "secret": Config.DINGDING_SECRET,
            },
            "feishu": {
                "webhook_url": Config.FEISHU_WEBHOOK,
                "secret": Config.FEISHU_SECRET,
            },
            "wxwork": {"webhook_url": Config.WX_WORK_WEBHOOK},
            "telegram": {
                "bot_token": Config.TG_BOT_TOKEN,
                "chat_id": Config.TG_CHAT_ID,
            },
            "email": {
                "host": Config.EMAIL_HOST,
                "port": Config.EMAIL_PORT,
                "username": Config.EMAIL_USERNAME,
                "password": Config.EMAIL_PASSWORD,
                "to": Config.EMAIL_TO,
            },
            "webhook": {
                "webhook_url": Config.WEB_HOOK_URL,
                "webhook_token": Config.WEB_HOOK_TOKEN,
            },
        }
        config = _restore_masked(config, saved_config.get(push_type, {}))
        
        test_msg = "*【醒巡引擎系统通知】这是一条测试消息，您的推送配置一切正常。*"
        test_html = f"<div><b>【醒巡引擎系统通知】</b>这是一条测试消息，您的推送配置一切正常。</div>"

        try:
            if push_type == "dingding":
                access_token = config.get("access_token")
                secret = config.get("secret")
                if not access_token or not secret:
                    return {"code": 400, "message": "钉钉测试失败：Token 或 Secret 不能为空"}
                res = dingding_send(msg=test_msg, access_token=access_token, secret=secret, msgtype="markdown")
                if res.get("errcode") != 0:
                    return {"code": 500, "message": f"钉钉推送失败: {res}"}
                return {"code": 200, "message": "钉钉测试推送成功"}

            elif push_type == "feishu":
                webhook_url = config.get("webhook_url")
                secret = config.get("secret")
                if not webhook_url or not secret:
                    return {"code": 400, "message": "飞书测试失败：Webhook URL 或 Secret 不能为空"}
                res = feishu_send(msg=test_msg, webhook_url=webhook_url, secret=secret)
                if res.get("code") != 0:
                    return {"code": 500, "message": f"飞书推送失败: {res}"}
                return {"code": 200, "message": "飞书测试推送成功"}

            elif push_type == "wxwork":
                webhook_url = config.get("webhook_url")
                if not webhook_url:
                    return {"code": 400, "message": "企业微信测试失败：Webhook URL 不能为空"}
                res = wx_work_send(msg=test_msg, webhook_url=webhook_url)
                if res.get("errcode") != 0:
                    return {"code": 500, "message": f"企业微信推送失败: {res}"}
                return {"code": 200, "message": "企业微信测试推送成功"}
            elif push_type == "telegram":
                bot_token = config.get("bot_token")
                chat_id = config.get("chat_id")
                if not bot_token or not chat_id:
                    return {"code": 400, "message": "Telegram 测试失败：Bot Token 或 Chat ID 不能为空"}
                res = telegram_send(msg=test_msg, bot_token=bot_token, chat_id=chat_id)
                if not res.get("ok"):
                    return {"code": 500, "message": f"Telegram 推送失败: {res}"}
                return {"code": 200, "message": "Telegram 测试推送成功"}

            elif push_type == "email":
                host = config.get("host")
                port = config.get("port")
                username = config.get("username")
                password = config.get("password")
                to = config.get("to")
                if not all([host, port, username, password, to]):
                    return {"code": 400, "message": "邮件测试失败：所有邮件配置字段均不能为空"}
                try:
                    port = int(port)
                except ValueError:
                    return {"code": 400, "message": "邮件测试失败：端口必须为数字"}
                
                send_email(host=host, port=port, mail=username, password=password, to=to, title="[醒巡引擎] 邮件测试推送", html=test_html)
                return {"code": 200, "message": "邮件测试推送成功"}

            elif push_type == "webhook":
                webhook_url = config.get("webhook_url")
                webhook_token = config.get("webhook_token")
                if not webhook_url:
                    return {"code": 400, "message": "Webhook 测试失败：回调 URL 不能为空"}
                
                headers = {}
                if webhook_token:
                    headers["Token"] = webhook_token
                
                payload = {
                    "type": "test_push",
                    "message": "这是一条醒巡引擎系统的 Webhook 测试数据",
                    "timestamp": __import__('time').time()
                }
                conn = http_req(webhook_url, method='post', json=payload, headers=headers, timeout=10)
                if conn.status_code >= 400:
                    return {"code": 500, "message": f"Webhook 请求失败，状态码: {conn.status_code}, 响应: {conn.text[:200]}"}
                return {"code": 200, "message": "Webhook 测试回调成功"}
            
            else:
                return {"code": 400, "message": "不支持的测试推送类型"}

        except Exception as e:
            return {"code": 500, "message": f"测试推送过程中发生异常: {str(e)}"}

@ns.route('/local_version')
class LocalVersion(XingxunResource):
    @auth
    def get(self):
        """
        获取当前本地版本号（通过读取版本文件）
        """
        import os
        try:
            version_file = '/code/version.txt'
            if os.path.exists(version_file):
                with open(version_file, 'r') as f:
                    version = f.read().strip()
                    if version:
                        return {
                            "code": 200,
                            "message": "success",
                            "data": {
                                "version": version,
                                "web_updater_enabled": os.getenv("XINGXUN_ENABLE_WEB_UPDATER") == "1",
                            },
                        }
        except Exception:
            pass
        return {
            "code": 200,
            "message": "success",
            "data": {
                "version": "未知版本",
                "web_updater_enabled": os.getenv("XINGXUN_ENABLE_WEB_UPDATER") == "1",
            },
        }

@ns.route('/request_update_token')
class RequestUpdateToken(XingxunResource):
    @auth
    def post(self):
        """
        请求一个用于进行系统更新的一次性 Token
        """
        import secrets
        if os.getenv("XINGXUN_ENABLE_WEB_UPDATER") != "1":
            return {"code": 403, "message": "Web 在线更新默认关闭，请通过 SSH 执行更新"}

        token = secrets.token_urlsafe(32)
        
        try:
            with open('/tmp/xingxun_update_token', 'w') as f:
                f.write(token)
            os.chmod('/tmp/xingxun_update_token', 0o600)
            return {"code": 200, "message": "Token 生成成功", "data": {"token": token}}
        except Exception as e:
            return {"code": 500, "message": f"生成更新 Token 失败: {str(e)}"}
