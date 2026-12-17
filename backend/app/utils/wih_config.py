import copy

import yaml

from app.utils.conn import conn_db


WIH_RULE_META = {
    "domain": ("域名", "提取页面和JavaScript中的域名，并用于范围内域名增量扫描。"),
    "ip": ("IP地址", "提取页面和JavaScript中的IP地址。"),
    "path": ("接口与路径", "提取JavaScript中的接口路径、相对路径和前端路由。"),
    "domain_url": ("域名URL", "提取主机部分为域名的完整URL。"),
    "ip_url": ("IP URL", "提取主机部分为IP地址的完整URL。"),
    "email": ("邮箱", "提取符合规则的邮箱地址。"),
    "id_card": ("身份证号", "提取疑似中国大陆二代身份证号码。"),
    "phone": ("手机号", "提取疑似中国大陆手机号码。"),
    "jwt_token": ("JWT Token", "提取符合JWT结构的Token。"),
    "Aliyun_AK_ID": ("阿里云AccessKey ID", "提取疑似阿里云AccessKey ID。"),
    "QCloud_AK_ID": ("腾讯云AccessKey ID", "提取疑似腾讯云AccessKey ID。"),
    "JDCloud_AK_ID": ("京东云AccessKey ID", "提取疑似京东云AccessKey ID。"),
    "AWS_AK_ID": ("AWS AccessKey ID", "提取疑似AWS AccessKey ID。"),
    "VolcanoEngine_AK_ID": ("火山引擎AccessKey ID", "提取疑似火山引擎AccessKey ID。"),
    "Kingsoft_AK_ID": ("金山云AccessKey ID", "提取疑似金山云AccessKey ID。"),
    "GCP_AK_ID": ("Google Cloud API Key", "提取疑似Google Cloud API Key。"),
    "secret_key": ("SecretKey", "使用WebInfoHunter内置规则提取疑似SecretKey。"),
    "bearer_token": ("Bearer Token", "提取Authorization中的Bearer Token。"),
    "basic_token": ("Basic Token", "提取Authorization中的Basic凭据。"),
    "auth_token": ("Auth Token", "提取常见Authorization或Token赋值。"),
    "private_key": ("私钥", "提取疑似PEM格式私钥。"),
    "gitlab_v2_token": ("GitLab Token", "提取疑似GitLab访问Token。"),
    "github_token": ("GitHub Token", "提取疑似GitHub访问Token。"),
    "qcloud_api_gateway_appkey": ("腾讯云API网关AppKey", "提取疑似腾讯云API网关AppKey。"),
    "wechat_appid": ("微信AppID", "提取微信公众号或小程序AppID。"),
    "wechat_corpid": ("企业微信CorpID", "提取企业微信CorpID。"),
    "wechat_id": ("微信公众号ID", "提取微信公众号原始ID。"),
    "password": ("前端密码字段", "提取前端代码中疑似硬编码密码的赋值。"),
    "wechat_webhookurl": ("企业微信Webhook", "提取企业微信机器人Webhook地址。"),
    "dingtalk_webhookurl": ("钉钉Webhook", "提取钉钉机器人Webhook地址。"),
    "feishu_webhookurl": ("飞书Webhook", "提取飞书机器人Webhook地址。"),
    "slack_webhookurl": ("Slack Webhook", "提取Slack Webhook地址。"),
    "grafana_api_key": ("Grafana API Key", "提取疑似Grafana API Key。"),
    "grafana_cloud_api_token": ("Grafana Cloud Token", "提取疑似Grafana Cloud API Token。"),
    "grafana_service_account_token": ("Grafana服务账号Token", "提取疑似Grafana服务账号Token。"),
    "app_key": ("前端应用Key", "提取VUE、APP或REACT环境变量中的Key和Token。"),
}
MAX_WIH_RULE_YAML_SIZE = 512 * 1024
MAX_WIH_RULE_COUNT = 500
WIH_BUILTIN_RULE_IDS = {
    "domain", "ip", "path", "domain_url", "ip_url", "secret_key",
}


def load_wih_rule_document(rule_path):
    with open(rule_path, "r", encoding="utf-8") as handle:
        document = yaml.safe_load(handle) or {}
    rules = document.get("rules")
    if not isinstance(rules, list):
        raise ValueError("WIH规则文件缺少rules列表")
    return document


def parse_wih_rule_yaml(yaml_text):
    if not isinstance(yaml_text, str) or not yaml_text.strip():
        raise ValueError("WIH规则YAML不能为空")
    if len(yaml_text.encode("utf-8")) > MAX_WIH_RULE_YAML_SIZE:
        raise ValueError("WIH规则YAML不能超过512KB")
    try:
        document = yaml.safe_load(yaml_text)
    except yaml.YAMLError as exc:
        raise ValueError("WIH规则YAML格式错误：{}".format(exc))
    if not isinstance(document, dict):
        raise ValueError("WIH规则YAML必须是包含rules的对象")
    rules = document.get("rules")
    if not isinstance(rules, list):
        raise ValueError("WIH规则YAML缺少rules列表")
    if len(rules) > MAX_WIH_RULE_COUNT:
        raise ValueError("WIH规则数量不能超过{}条".format(MAX_WIH_RULE_COUNT))

    seen = set()
    for index, rule in enumerate(rules, 1):
        if not isinstance(rule, dict):
            raise ValueError("WIH第{}条规则必须是对象".format(index))
        rule_id = rule.get("id")
        if not isinstance(rule_id, str) or not rule_id.strip():
            raise ValueError("WIH第{}条规则缺少有效id".format(index))
        rule_id = rule_id.strip()
        if len(rule_id) > 100:
            raise ValueError("WIH规则id不能超过100个字符")
        if rule_id in seen:
            raise ValueError("WIH规则id重复：{}".format(rule_id))
        seen.add(rule_id)
        rule["id"] = rule_id
        if not isinstance(rule.get("enabled"), bool):
            raise ValueError("WIH规则{}的enabled必须是布尔值".format(rule_id))
        if "pattern" in rule and not isinstance(rule["pattern"], str):
            raise ValueError("WIH规则{}的pattern必须是字符串".format(rule_id))
        if rule_id not in WIH_BUILTIN_RULE_IDS and not str(
            rule.get("pattern") or ""
        ).strip():
            raise ValueError(
                "自定义WIH规则{}必须配置pattern".format(rule_id)
            )

    exclude_rules = document.get("exclude_rules", [])
    if not isinstance(exclude_rules, list):
        raise ValueError("WIH规则YAML的exclude_rules必须是列表")
    return document


def dump_wih_rule_document(document):
    if not isinstance(document, dict):
        raise ValueError("WIH规则文档必须是对象")
    if not isinstance(document.get("rules"), list):
        raise ValueError("WIH规则文档缺少rules列表")
    return yaml.safe_dump(document, allow_unicode=True, sort_keys=False)


def get_wih_rule_defaults(document):
    defaults = {}
    for rule in document.get("rules", []):
        if not isinstance(rule, dict):
            continue
        rule_id = rule.get("id")
        if isinstance(rule_id, str) and rule_id:
            defaults[rule_id] = bool(rule.get("enabled", False))
    return defaults


def get_stored_wih_rule_document(rule_path, config_doc=None):
    if config_doc is None:
        config_doc = conn_db("system_config").find_one(
            {"_id": "general_config"}
        ) or {}
    yaml_text = config_doc.get("wih_rule_yaml")
    if isinstance(yaml_text, str) and yaml_text.strip():
        return parse_wih_rule_yaml(yaml_text)
    return load_wih_rule_document(rule_path)


def normalize_wih_rule_config(value, defaults, strict=False):
    if value is None:
        value = {}
    if not isinstance(value, dict):
        raise ValueError("WIH规则配置必须是对象")
    unknown = sorted(set(value) - set(defaults))
    if strict and unknown:
        raise ValueError("未知的WIH规则：{}".format(", ".join(unknown)))

    result = dict(defaults)
    for rule_id, enabled in value.items():
        if rule_id not in defaults:
            continue
        if strict and not isinstance(enabled, bool):
            raise ValueError("WIH规则{}的开关必须是布尔值".format(rule_id))
        result[rule_id] = bool(enabled)
    return result


def merge_wih_rule_document(raw_document, enabled_map):
    document = copy.deepcopy(raw_document)
    rules = document.get("rules", [])
    for rule in rules:
        if isinstance(rule, dict) and rule.get("id") in enabled_map:
            rule["enabled"] = bool(enabled_map[rule["id"]])
    return document


def get_wih_rule_settings(rule_path):
    config_doc = conn_db("system_config").find_one(
        {"_id": "general_config"}
    ) or {}
    document = get_stored_wih_rule_document(rule_path, config_doc)
    defaults = get_wih_rule_defaults(document)
    values = normalize_wih_rule_config(
        config_doc.get("wih_rule_config"), defaults
    )
    options = []
    for rule_id, default in defaults.items():
        label, description = WIH_RULE_META.get(
            rule_id, (rule_id, "控制WIH规则{}是否参与信息提取。".format(rule_id))
        )
        if rule_id not in WIH_RULE_META:
            group = "自定义规则"
        elif rule_id in {
                "domain", "ip", "path", "domain_url", "ip_url",
                "email", "id_card", "phone",
        }:
            group = "基础信息"
        else:
            group = "凭证与敏感信息"
        options.append({
            "key": rule_id,
            "label": label,
            "description": description,
            "default": default,
            "group": group,
        })
    return values, options


def validate_wih_rule_config(value, rule_path):
    document = load_wih_rule_document(rule_path)
    return normalize_wih_rule_config(
        value, get_wih_rule_defaults(document), strict=True
    )


def write_runtime_wih_rules(source_path, target_path):
    config_doc = conn_db("system_config").find_one(
        {"_id": "general_config"}
    ) or {}
    document = get_stored_wih_rule_document(source_path, config_doc)
    defaults = get_wih_rule_defaults(document)
    values = normalize_wih_rule_config(
        config_doc.get("wih_rule_config"), defaults
    )

    runtime_document = merge_wih_rule_document(document, values)

    with open(target_path, "w", encoding="utf-8") as handle:
        yaml.safe_dump(
            runtime_document, handle, allow_unicode=True, sort_keys=False
        )
    return values
