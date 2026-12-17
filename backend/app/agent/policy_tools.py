"""策略配置工具：让智能体按平台真实规则读取与维护扫描策略。

设计要点：
- 先用 policy_schema 暴露字段、默认值、枚举与约束，避免模型靠猜；
- 写入前做与页面接口一致的校验（端口格式、排除端口、PoC/爆破插件存在且类别匹配、资产组存在）；
- 更新只允许修改明确字段，PoC/爆破配置支持增量启用与停用，避免覆盖丢失；
- 删除前检查是否仍被计划任务（task_schedule）引用，被引用则拒绝。
"""
import re

from bson import ObjectId
from bson.errors import InvalidId

from app import utils
from app.utils.conn import conn_db

SCHEMA = 'policy_schema'
LIST_POLICIES = 'policy_list'
GET_POLICY = 'policy_get'
POLICY_PLUGINS = 'policy_plugins'
CREATE_POLICY = 'policy_create'
UPDATE_POLICY = 'policy_update'
DELETE_POLICY = 'policy_delete'

READONLY_TOOLS = (SCHEMA, LIST_POLICIES, GET_POLICY, POLICY_PLUGINS)
OBJECT_ID_RE = re.compile(r'^[0-9a-fA-F]{24}$')
MAX_LIST_SIZE = 100

DOMAIN_DEFAULT = {
    'domain_brute': True,
    'domain_brute_type': 'big',
    'alt_dns': True,
    'xingxun_search': True,
    'dns_query_plugin': False,
}
DOMAIN_BOOL_KEYS = ('domain_brute', 'alt_dns', 'xingxun_search', 'dns_query_plugin')
DOMAIN_KEYS = ('domain_brute', 'domain_brute_type', 'alt_dns', 'xingxun_search', 'dns_query_plugin')

IP_DEFAULT = {
    'port_scan': True,
    'port_scan_type': 'test',
    'service_detection': False,
    'os_detection': False,
    'ssl_cert': False,
    'skip_scan_cdn_ip': True,
    'port_custom': '80,443',
    'host_timeout_type': 'default',
    'host_timeout': 900,
    'port_parallelism': 4,
    'port_min_rate': 20,
    'exclude_ports': '',
}
IP_BOOL_KEYS = ('port_scan', 'service_detection', 'os_detection', 'ssl_cert', 'skip_scan_cdn_ip')
IP_KEYS = (
    'port_scan', 'port_scan_type', 'service_detection', 'os_detection', 'ssl_cert',
    'skip_scan_cdn_ip', 'port_custom', 'host_timeout_type', 'host_timeout',
    'port_parallelism', 'port_min_rate', 'exclude_ports',
)
PORT_SCAN_TYPES = ('test', 'top100', 'top1000', 'all', 'custom')

SITE_DEFAULT = {
    'site_identify': False,
    'site_capture': False,
    'search_engines': False,
    'site_spider': False,
    'nuclei_scan': False,
    'web_info_hunter': False,
}
SITE_BOOL_KEYS = tuple(SITE_DEFAULT.keys())

DOMAIN_PROPS = {
    'domain_brute': {'type': 'boolean', 'description': '域名爆破，默认 true'},
    'domain_brute_type': {'type': 'string', 'enum': ['test', 'big'],
                          'description': '域名爆破字典：test 测试字典 / big 大字典，默认 big'},
    'alt_dns': {'type': 'boolean', 'description': 'DNS 字典智能生成，默认 true'},
    'xingxun_search': {'type': 'boolean', 'description': '平台历史资产查询，默认 true'},
    'dns_query_plugin': {'type': 'boolean', 'description': '域名查询插件，默认 false'},
}
IP_PROPS = {
    'port_scan': {'type': 'boolean', 'description': '端口扫描，默认 true'},
    'port_scan_type': {'type': 'string', 'enum': list(PORT_SCAN_TYPES),
                       'description': '端口扫描类型：test / top100 / top1000 / all / custom，默认 test'},
    'service_detection': {'type': 'boolean', 'description': '服务识别，默认 false'},
    'os_detection': {'type': 'boolean', 'description': '操作系统识别，默认 false'},
    'ssl_cert': {'type': 'boolean', 'description': 'SSL 证书获取，默认 false'},
    'skip_scan_cdn_ip': {'type': 'boolean', 'description': '跳过 CDN IP 扫描，默认 true'},
    'port_custom': {'type': 'string',
                    'description': '自定义端口，仅 port_scan_type=custom 时生效，如 80,443,1000-2000'},
    'host_timeout_type': {'type': 'string', 'enum': ['default', 'custom'],
                          'description': '主机超时类型：default 默认900秒 / custom 自定义，默认 default'},
    'host_timeout': {'type': 'integer', 'minimum': 1, 'maximum': 86400,
                     'description': '主机超时秒数，仅 custom 时必须 1-86400'},
    'port_parallelism': {'type': 'integer', 'minimum': 1, 'maximum': 1024,
                         'description': '探测报文最大并行度，默认 4；服务/OS 识别启用时系统自动限制为 4'},
    'port_min_rate': {'type': 'integer', 'minimum': 1, 'maximum': 10000,
                      'description': '最少发包速率，默认 20，建议保持默认'},
    'exclude_ports': {'type': 'string',
                      'description': '排除扫描端口，如 9100,9102,1-100；可为空'},
}
SITE_PROPS = {
    'site_identify': {'type': 'boolean', 'description': '站点识别，默认 false'},
    'site_capture': {'type': 'boolean', 'description': '站点截图，默认 false'},
    'search_engines': {'type': 'boolean', 'description': '搜索引擎调用，默认 false'},
    'site_spider': {'type': 'boolean', 'description': '站点爬虫，默认 false'},
    'nuclei_scan': {'type': 'boolean', 'description': 'nuclei 扫描，默认 false'},
    'web_info_hunter': {'type': 'boolean', 'description': 'web JS 信息收集，默认 false'},
}
PLUGIN_ITEM_PROPS = {
    'plugin_name': {'type': 'string', 'description': '插件名称（不含扩展名），来自 poc_list'},
    'enable': {'type': 'boolean', 'description': '是否启用，默认 true'},
}


def tool(name, description, properties, required=()):
    return {
        'type': 'function',
        'function': {
            'name': name,
            'description': description,
            'parameters': {
                'type': 'object',
                'properties': properties,
                'required': list(required),
                'additionalProperties': False,
            },
        },
    }


SPECS = (
    tool(SCHEMA, '读取平台策略配置的完整字段说明、默认值、可选值与约束。配置策略前必须先调用。只读。', {}),
    tool(LIST_POLICIES, '查询平台已有扫描策略的 ID、名称、描述与启用插件数量。只读。',
         {
             'keyword': {'type': 'string', 'description': '按策略名称或描述模糊匹配'},
             'page': {'type': 'integer', 'minimum': 1, 'description': '页码，默认 1'},
             'size': {'type': 'integer', 'minimum': 1, 'maximum': MAX_LIST_SIZE,
                      'description': '每页条数，默认 20'},
         }),
    tool(GET_POLICY, '按策略 ID 读取完整配置（基础字段、域名/IP/站点选项、资产组与插件数量统计）。只读。',
         {'policy_id': {'type': 'string', 'description': '策略 ID，先用 policy_list 查询'}},
         ['policy_id']),
    tool(POLICY_PLUGINS, '查询某个策略已配置的 PoC 或弱口令插件清单与启用状态，可按关键字过滤。只读。',
         {
             'policy_id': {'type': 'string', 'description': '策略 ID'},
             'plugin_type': {'type': 'string', 'enum': ['poc', 'brute'],
                             'description': '插件类别：poc 漏洞插件 / brute 弱口令插件，默认 poc'},
             'keyword': {'type': 'string', 'description': '按插件名或漏洞名模糊匹配'},
             'enabled_only': {'type': 'boolean', 'description': '只返回启用项，默认 false'},
             'page': {'type': 'integer', 'minimum': 1, 'description': '页码，默认 1'},
             'size': {'type': 'integer', 'minimum': 1, 'maximum': MAX_LIST_SIZE,
                      'description': '每页条数，默认 50'},
         },
         ['policy_id']),
    tool(CREATE_POLICY, '新建扫描策略，未填写的字段使用默认值。名称不可重复；插件名和资产组会被校验。写操作，直接生效。',
         {
             'name': {'type': 'string', 'description': '策略名称，1-100 字，不可与已有策略重名'},
             'desc': {'type': 'string', 'description': '策略描述，最多 500 字'},
             'domain_config': {'type': 'object', 'properties': DOMAIN_PROPS,
                               'description': '域名和发现选项，可只填需要覆盖默认值的字段'},
             'ip_config': {'type': 'object', 'properties': IP_PROPS,
                           'description': '端口扫描与 IP 探测选项，可只填需要覆盖默认值的字段'},
             'site_config': {'type': 'object', 'properties': SITE_PROPS,
                             'description': '站点与风险检测选项，可只填需要覆盖默认值的字段'},
             'file_leak': {'type': 'boolean', 'description': '文件泄露检测，默认 false'},
             'npoc_service_detection': {'type': 'boolean',
                                        'description': '服务(python)识别，默认 false'},
             'findvhost': {'type': 'boolean', 'description': 'Host 碰撞检测，默认 false'},
             'poc_config': {'type': 'array', 'items': {'type': 'object', 'properties': PLUGIN_ITEM_PROPS},
                            'description': '启用的 PoC 插件列表，可留空后续再添加'},
             'brute_config': {'type': 'array',
                              'items': {'type': 'object', 'properties': PLUGIN_ITEM_PROPS},
                              'description': '启用的弱口令插件列表，可留空后续再添加'},
             'scope_id': {'type': 'string',
                          'description': '关联资产组 ID（24位），留空表示不关联；先用 list_scopes 查询'},
         },
         ['name']),
    tool(UPDATE_POLICY, '更新已有扫描策略，只修改传入的字段。插件可用 enable/disable 列表做增量启停，'
         '或传 poc_config/brute_config 整体替换（两者不能混用）。写操作，直接生效。',
         {
             'policy_id': {'type': 'string', 'description': '策略 ID，先用 policy_list 查询'},
             'name': {'type': 'string', 'description': '新策略名称，留空表示不改'},
             'desc': {'type': 'string', 'description': '新描述，留空表示不改'},
             'domain_config': {'type': 'object', 'properties': DOMAIN_PROPS,
                               'description': '只传需要修改的字段'},
             'ip_config': {'type': 'object', 'properties': IP_PROPS,
                           'description': '只传需要修改的字段'},
             'site_config': {'type': 'object', 'properties': SITE_PROPS,
                             'description': '只传需要修改的字段'},
             'file_leak': {'type': 'boolean', 'description': '文件泄露检测开关'},
             'npoc_service_detection': {'type': 'boolean', 'description': '服务(python)识别开关'},
             'findvhost': {'type': 'boolean', 'description': 'Host 碰撞检测开关'},
             'enable_poc_plugins': {'type': 'array', 'items': {'type': 'string'},
                                    'description': '要启用的 PoC 插件名称列表（不存在则自动加入）'},
             'disable_poc_plugins': {'type': 'array', 'items': {'type': 'string'},
                                     'description': '要停用的 PoC 插件名称列表'},
             'enable_brute_plugins': {'type': 'array', 'items': {'type': 'string'},
                                      'description': '要启用的弱口令插件名称列表'},
             'disable_brute_plugins': {'type': 'array', 'items': {'type': 'string'},
                                       'description': '要停用的弱口令插件名称列表'},
             'poc_config': {'type': 'array', 'items': {'type': 'object', 'properties': PLUGIN_ITEM_PROPS},
                            'description': '整体替换 PoC 插件列表，不能与 enable/disable_poc_plugins 同用'},
             'brute_config': {'type': 'array',
                              'items': {'type': 'object', 'properties': PLUGIN_ITEM_PROPS},
                              'description': '整体替换弱口令插件列表，不能与 enable/disable_brute_plugins 同用'},
             'scope_id': {'type': 'string',
                          'description': '关联资产组 ID（24位）；空字符串表示取消关联'},
         },
         ['policy_id']),
    tool(DELETE_POLICY, '按策略 ID 批量删除策略；仍被未结束计划任务引用的策略会被拒绝。写操作，不可恢复。',
         {
             'policy_ids': {'type': 'array', 'items': {'type': 'string'},
                            'description': '要删除的策略 ID 列表，最多 20 个'},
         },
         ['policy_ids']),
)


def spec_map():
    return {item['function']['name']: item for item in SPECS}


def keys():
    return set(spec_map())


def describe():
    return [{
        'name': item['function']['name'],
        'description': item['function']['description'],
        'risk': 'readonly' if item['function']['name'] in READONLY_TOOLS else 'write',
    } for item in SPECS]


def _object_id(value, label='策略ID'):
    text = str(value or '').strip()
    if not OBJECT_ID_RE.match(text):
        raise ValueError('{} 必须是 24 位十六进制 ID'.format(label))
    try:
        return ObjectId(text)
    except InvalidId:
        raise ValueError('{} 格式无效'.format(label))


def _text(value, label, required=True, limit=500):
    if value is None:
        value = ''
    if not isinstance(value, str):
        raise ValueError('{} 必须是字符串'.format(label))
    value = value.strip()
    if required and not value:
        raise ValueError('{} 不能为空'.format(label))
    if len(value) > limit:
        raise ValueError('{} 不能超过 {} 字'.format(label, limit))
    return value


def _schema_payload():
    return {
        '说明': '默认值来自平台策略模型；未填写的字段在创建时使用默认值，更新时保持原值。',
        '顶层字段': {
            'name': '策略名称，1-100 字，不能与已有策略重名',
            'desc': '策略描述，最多 500 字',
            'file_leak': '文件泄露检测，默认 false',
            'npoc_service_detection': '服务(python)识别，默认 false',
            'findvhost': 'Host 碰撞检测，默认 false',
            'scope_id': '关联资产组 ID，可选；用 list_scopes 查询；空表示不关联',
            'poc_config': 'PoC 插件清单 [{plugin_name, enable}]，用 poc_list(plugin_type="poc") 查名称',
            'brute_config': '弱口令插件清单 [{plugin_name, enable}]，用 poc_list(plugin_type="brute") 查名称',
        },
        'domain_config': {
            'description': '域名发现选项',
            'defaults': DOMAIN_DEFAULT,
            'fields': {
                'domain_brute': 'bool，默认 true，域名爆破',
                'domain_brute_type': 'string，可选 test/big，默认 big，域名爆破字典',
                'alt_dns': 'bool，默认 true，DNS 字典智能生成',
                'xingxun_search': 'bool，默认 true，平台历史资产查询',
                'dns_query_plugin': 'bool，默认 false，域名查询插件',
            },
        },
        'ip_config': {
            'description': 'IP 与端口扫描选项',
            'defaults': IP_DEFAULT,
            'fields': {
                'port_scan': 'bool，默认 true，端口扫描',
                'port_scan_type': 'string，可选 test/top100/top1000/all/custom，默认 test',
                'port_custom': 'string，仅 custom 时生效，格式如 80,443,1000-2000',
                'service_detection': 'bool，默认 false，服务识别',
                'os_detection': 'bool，默认 false，操作系统识别',
                'ssl_cert': 'bool，默认 false，SSL 证书获取',
                'skip_scan_cdn_ip': 'bool，默认 true，跳过 CDN IP',
                'host_timeout_type': 'string，可选 default/custom，默认 default',
                'host_timeout': 'int，1-86400，custom 时必填，默认 900',
                'port_parallelism': 'int，1-1024，默认 4；服务/OS识别启用时系统自动限制为 4',
                'port_min_rate': 'int，1-10000，默认 20，建议保持默认',
                'exclude_ports': 'string，排除端口，如 9100,9102,1-100；可为空',
            },
        },
        'site_config': {
            'description': '站点与风险检测选项',
            'defaults': SITE_DEFAULT,
            'fields': {
                'site_identify': 'bool，默认 false，站点识别',
                'site_capture': 'bool，默认 false，站点截图',
                'search_engines': 'bool，默认 false，搜索引擎调用',
                'site_spider': 'bool，默认 false，站点爬虫',
                'nuclei_scan': 'bool，默认 false，nuclei 扫描',
                'web_info_hunter': 'bool，默认 false，web JS 信息收集',
            },
        },
        '约束': [
            'port_scan_type=custom 时 port_custom 必须是合法端口/端口段，不能超出 1-65535',
            'exclude_ports 必须是合法端口或端口段，如 9100,9102,1-100',
            'poc_config / brute_config 中的 plugin_name 必须存在于 poc 集合且类别匹配',
            'scope_id 必须是存在的资产组 ID',
            '删除策略前先确认没有计划任务引用，被引用的策略不能删除',
        ],
        '推荐流程': [
            '1. 调 policy_schema 确认字段与约束',
            '2. 调 policy_list / policy_get 查看已有策略，确认是新建还是修改',
            '3. 插件名称用 poc_list 查询，资产组用 list_scopes 查询',
            '4. 创建用 policy_create，修改用 policy_update（只需提交要改的字段，插件可用 enable/disable 增量）',
        ],
    }


def _merge_bool_config(base, patch, bool_keys, label):
    if patch is None:
        return dict(base)
    if not isinstance(patch, dict):
        raise ValueError('{} 必须是对象'.format(label))
    unknown = sorted(set(patch) - set(bool_keys))
    if unknown:
        raise ValueError('{} 不支持字段：{}'.format(label, '、'.join(unknown)))
    result = dict(base)
    for key, value in patch.items():
        if type(value) is not bool:
            raise ValueError('{}.{} 必须是布尔值'.format(label, key))
        result[key] = value
    return result


def _merge_domain(base, patch):
    base = {**DOMAIN_DEFAULT, **(base or {})}
    if patch is None:
        return {key: base.get(key, DOMAIN_DEFAULT[key]) for key in DOMAIN_KEYS}
    if not isinstance(patch, dict):
        raise ValueError('domain_config 必须是对象')
    allowed = set(DOMAIN_BOOL_KEYS) | {'domain_brute_type'}
    unknown = sorted(set(patch) - allowed)
    if unknown:
        raise ValueError('domain_config 不支持字段：{}'.format('、'.join(unknown)))
    result = {key: base.get(key, DOMAIN_DEFAULT[key]) for key in DOMAIN_KEYS}
    for key, value in patch.items():
        if key in DOMAIN_BOOL_KEYS:
            if type(value) is not bool:
                raise ValueError('domain_config.{} 必须是布尔值'.format(key))
            result[key] = value
        else:
            if value not in ('test', 'big'):
                raise ValueError('domain_config.domain_brute_type 只能是 test 或 big')
            result[key] = value
    return result


def _merge_ip(base, patch):
    base = {**IP_DEFAULT, **(base or {})}
    if patch is not None:
        if not isinstance(patch, dict):
            raise ValueError('ip_config 必须是对象')
        unknown = sorted(set(patch) - set(IP_KEYS))
        if unknown:
            raise ValueError('ip_config 不支持字段：{}'.format('、'.join(unknown)))
        base.update(patch)
    result = {key: base.get(key, IP_DEFAULT[key]) for key in IP_KEYS}
    for key in IP_BOOL_KEYS:
        if type(result[key]) is not bool:
            raise ValueError('ip_config.{} 必须是布尔值'.format(key))
    if result['port_scan_type'] not in PORT_SCAN_TYPES:
        raise ValueError('ip_config.port_scan_type 只能是 {}'.format(' / '.join(PORT_SCAN_TYPES)))
    if result['host_timeout_type'] not in ('default', 'custom'):
        raise ValueError('ip_config.host_timeout_type 只能是 default 或 custom')

    port_custom = result.get('port_custom')
    if port_custom is None:
        port_custom = ''
    if not isinstance(port_custom, str):
        raise ValueError('ip_config.port_custom 必须是字符串')
    port_custom = port_custom.strip()
    if result['port_scan_type'] == 'custom':
        if not port_custom:
            raise ValueError('port_scan_type=custom 时必须填写 port_custom')
        port_list = utils.xingxun.build_port_custom(port_custom)
        if isinstance(port_list, str):
            raise ValueError('自定义端口不合法：{}'.format(port_list))
        port_custom = ','.join(port_list)
    result['port_custom'] = port_custom

    exclude_ports = result.get('exclude_ports')
    if exclude_ports is None:
        exclude_ports = ''
    if not isinstance(exclude_ports, str):
        raise ValueError('ip_config.exclude_ports 必须是字符串')
    exclude_ports = exclude_ports.strip()
    if exclude_ports and not utils.is_valid_exclude_ports(exclude_ports):
        raise ValueError('exclude_ports 不合法，示例：9100,9102,1-100')
    result['exclude_ports'] = exclude_ports

    host_timeout = result.get('host_timeout')
    if type(host_timeout) is not int:
        raise ValueError('ip_config.host_timeout 必须是整数')
    if result['host_timeout_type'] == 'custom':
        if not 1 <= host_timeout <= 86400:
            raise ValueError('ip_config.host_timeout 范围是 1-86400')
    elif not 0 <= host_timeout <= 86400:
        raise ValueError('ip_config.host_timeout 范围是 0-86400')

    parallelism = result.get('port_parallelism')
    if type(parallelism) is not int or not 1 <= parallelism <= 1024:
        raise ValueError('ip_config.port_parallelism 必须是 1-1024 的整数')
    min_rate = result.get('port_min_rate')
    if type(min_rate) is not int or not 1 <= min_rate <= 10000:
        raise ValueError('ip_config.port_min_rate 必须是 1-10000 的整数')
    return result


def _merge_site(base, patch):
    base = {**SITE_DEFAULT, **(base or {})}
    result = _merge_bool_config(base, patch, SITE_BOOL_KEYS, 'site_config')
    return {key: result.get(key, SITE_DEFAULT[key]) for key in SITE_BOOL_KEYS}


def _require_plugin(kind, name, cache):
    name = str(name or '').strip()
    if not name:
        raise ValueError('插件名称不能为空')
    key = (kind, name)
    if key in cache:
        return cache[key]
    doc = conn_db('poc').find_one({'plugin_name': name})
    if not doc:
        raise ValueError('{} 插件不存在：{}，请先用 poc_list 查询'.format(
            'PoC' if kind == 'poc' else '弱口令', name))
    plugin_type = doc.get('plugin_type')
    if plugin_type and plugin_type != kind:
        raise ValueError('插件 {} 属于 {} 类别，不能放入 {} 配置'.format(name, plugin_type, kind))
    cache[key] = doc
    return doc


def _plugin_entries(kind, value, cache, label):
    if value is None:
        return []
    if not isinstance(value, list):
        raise ValueError('{} 必须是数组'.format(label))
    if len(value) > 5000:
        raise ValueError('{} 条目过多'.format(label))
    result = []
    seen = set()
    for item in value:
        if not isinstance(item, dict):
            raise ValueError('{} 的每一项必须是对象'.format(label))
        unknown = set(item) - {'plugin_name', 'enable'}
        if unknown:
            raise ValueError('{} 不支持字段：{}'.format(label, '、'.join(sorted(unknown))))
        plugin_name = str(item.get('plugin_name') or '').strip()
        if not plugin_name:
            raise ValueError('{} 缺少 plugin_name'.format(label))
        if plugin_name in seen:
            raise ValueError('{} 中插件重复：{}'.format(label, plugin_name))
        enable = item.get('enable', True)
        if type(enable) is not bool:
            raise ValueError('{} 中 {} 的 enable 必须是布尔值'.format(label, plugin_name))
        doc = _require_plugin(kind, plugin_name, cache)
        seen.add(plugin_name)
        result.append({
            'plugin_name': plugin_name,
            'vul_name': doc.get('vul_name', ''),
            'enable': enable,
        })
    return result


def _names_list(value, label):
    if value is None:
        return []
    if not isinstance(value, list):
        raise ValueError('{} 必须是数组'.format(label))
    result = []
    for item in value:
        if not isinstance(item, str) or not item.strip():
            raise ValueError('{} 中的插件名称必须是非空字符串'.format(label))
        name = item.strip()
        if name not in result:
            result.append(name)
    return result


def _apply_plugin_changes(current, kind, enable_names, disable_names, cache, label):
    overlap = sorted(set(enable_names) & set(disable_names))
    if overlap:
        raise ValueError('{} 同时出现在启用与停用列表：{}'.format(label, '、'.join(overlap)))
    entries = []
    mapping = {}
    for item in current or []:
        if not isinstance(item, dict) or not item.get('plugin_name'):
            continue
        item = dict(item)
        item.setdefault('vul_name', '')
        entries.append(item)
        mapping[item['plugin_name']] = item
    for name in disable_names:
        _require_plugin(kind, name, cache)
        if name in mapping:
            mapping[name]['enable'] = False
    for name in enable_names:
        doc = _require_plugin(kind, name, cache)
        if name in mapping:
            mapping[name]['enable'] = True
        else:
            entry = {
                'plugin_name': name,
                'vul_name': doc.get('vul_name', ''),
                'enable': True,
            }
            entries.append(entry)
            mapping[name] = entry
    return entries


def _scope_id(value):
    text = str(value or '').strip()
    if not text:
        return ''
    oid = _object_id(text, '资产组ID')
    if not conn_db('asset_scope').find_one({'_id': oid}):
        raise ValueError('资产组不存在：{}，请先用 list_scopes 查询'.format(text))
    return text


def _summary(document):
    policy = document.get('policy') or {}
    poc_config = policy.get('poc_config') or []
    brute_config = policy.get('brute_config') or []
    scope_id = (policy.get('scope_config') or {}).get('scope_id', '')
    return {
        'policy_id': str(document.get('_id', '')),
        'name': document.get('name', ''),
        'desc': document.get('desc', ''),
        'domain_config': policy.get('domain_config', {}),
        'ip_config': policy.get('ip_config', {}),
        'site_config': policy.get('site_config', {}),
        'file_leak': bool(policy.get('file_leak', False)),
        'npoc_service_detection': bool(policy.get('npoc_service_detection', False)),
        'findvhost': bool(policy.get('findvhost', False)),
        'scope_id': scope_id,
        'poc_enabled': sum(1 for item in poc_config if item.get('enable')),
        'poc_total': len(poc_config),
        'brute_enabled': sum(1 for item in brute_config if item.get('enable')),
        'brute_total': len(brute_config),
        'update_date': document.get('update_date', ''),
    }


def _find_policy(policy_id):
    oid = _object_id(policy_id)
    document = conn_db('policy').find_one({'_id': oid})
    if not document:
        raise ValueError('策略不存在：{}'.format(policy_id))
    return document


def _ensure_unique_name(name, exclude_id=None):
    query = {'name': name}
    if exclude_id:
        query['_id'] = {'$ne': exclude_id}
    if conn_db('policy').find_one(query):
        raise ValueError('策略名称已存在：{}'.format(name))


def _create(arguments):
    name = _text(arguments.get('name'), '策略名称', limit=100)
    _ensure_unique_name(name)
    desc = _text(arguments.get('desc'), '策略描述', required=False, limit=500)
    cache = {}
    domain_config = _merge_domain(None, arguments.get('domain_config'))
    ip_config = _merge_ip(None, arguments.get('ip_config'))
    site_config = _merge_site(None, arguments.get('site_config'))
    flags = {}
    for key in ('file_leak', 'npoc_service_detection', 'findvhost'):
        value = arguments.get(key, False)
        if type(value) is not bool:
            raise ValueError('{} 必须是布尔值'.format(key))
        flags[key] = value
    poc_config = _plugin_entries('poc', arguments.get('poc_config'), cache, 'poc_config')
    brute_config = _plugin_entries('brute', arguments.get('brute_config'), cache, 'brute_config')
    scope_id = _scope_id(arguments.get('scope_id'))
    document = {
        'name': name,
        'desc': desc,
        'policy': {
            'domain_config': domain_config,
            'ip_config': ip_config,
            'site_config': site_config,
            'poc_config': poc_config,
            'brute_config': brute_config,
            'file_leak': flags['file_leak'],
            'npoc_service_detection': flags['npoc_service_detection'],
            'findvhost': flags['findvhost'],
            'scope_config': {'scope_id': scope_id} if scope_id else {},
        },
        'update_date': utils.curr_date(),
    }
    result = conn_db('policy').insert_one(document)
    document['_id'] = result.inserted_id
    return _summary(document)


def _update(arguments):
    document = _find_policy(arguments.get('policy_id'))
    policy = dict(document.get('policy') or {})
    cache = {}
    changed = set()

    if 'name' in arguments and arguments.get('name') is not None:
        name = _text(arguments.get('name'), '策略名称', limit=100)
        if name != document.get('name'):
            _ensure_unique_name(name, exclude_id=document['_id'])
            document['name'] = name
            changed.add('name')
    if 'desc' in arguments and arguments.get('desc') is not None:
        desc = _text(arguments.get('desc'), '策略描述', required=False, limit=500)
        if desc != document.get('desc', ''):
            document['desc'] = desc
            changed.add('desc')

    if 'domain_config' in arguments and arguments.get('domain_config') is not None:
        new_value = _merge_domain(policy.get('domain_config'), arguments['domain_config'])
        if new_value != policy.get('domain_config'):
            policy['domain_config'] = new_value
            changed.add('domain_config')
    if 'ip_config' in arguments and arguments.get('ip_config') is not None:
        new_value = _merge_ip(policy.get('ip_config'), arguments['ip_config'])
        if new_value != policy.get('ip_config'):
            policy['ip_config'] = new_value
            changed.add('ip_config')
    if 'site_config' in arguments and arguments.get('site_config') is not None:
        new_value = _merge_site(policy.get('site_config'), arguments['site_config'])
        if new_value != policy.get('site_config'):
            policy['site_config'] = new_value
            changed.add('site_config')

    for key in ('file_leak', 'npoc_service_detection', 'findvhost'):
        if key in arguments and arguments.get(key) is not None:
            value = arguments[key]
            if type(value) is not bool:
                raise ValueError('{} 必须是布尔值'.format(key))
            if value != bool(policy.get(key, False)):
                policy[key] = value
                changed.add(key)

    if 'scope_id' in arguments and arguments.get('scope_id') is not None:
        scope_id = _scope_id(arguments.get('scope_id'))
        old_scope = (policy.get('scope_config') or {}).get('scope_id', '')
        if scope_id != old_scope:
            policy['scope_config'] = {'scope_id': scope_id} if scope_id else {}
            changed.add('scope_id')

    def _update_plugins(kind, full_key, enable_key, disable_key, label):
        has_full = full_key in arguments and arguments.get(full_key) is not None
        enable_names = _names_list(arguments.get(enable_key), enable_key)
        disable_names = _names_list(arguments.get(disable_key), disable_key)
        if has_full:
            if enable_names or disable_names:
                raise ValueError('{} 不能与 {} / {} 同时使用'.format(
                    full_key, enable_key, disable_key))
            new_value = _plugin_entries(kind, arguments[full_key], cache, full_key)
        elif enable_names or disable_names:
            new_value = _apply_plugin_changes(
                policy.get(full_key), kind, enable_names, disable_names, cache, label)
        else:
            return
        if new_value != policy.get(full_key):
            policy[full_key] = new_value
            changed.add(full_key)

    _update_plugins('poc', 'poc_config', 'enable_poc_plugins', 'disable_poc_plugins', 'PoC 插件')
    _update_plugins('brute', 'brute_config', 'enable_brute_plugins', 'disable_brute_plugins', '弱口令插件')

    if not changed:
        return {'policy_id': str(document['_id']), 'name': document.get('name', ''),
                'changed': [], 'note': '没有字段发生变化'}

    document['policy'] = policy
    document['update_date'] = utils.curr_date()
    conn_db('policy').update_one({'_id': document['_id']}, {'$set': {
        'name': document.get('name', ''),
        'desc': document.get('desc', ''),
        'policy': policy,
        'update_date': document['update_date'],
    }})
    summary = _summary(document)
    summary['changed'] = sorted(changed)
    return summary


def _delete(arguments):
    values = arguments.get('policy_ids')
    if not isinstance(values, list) or not values:
        raise ValueError('policy_ids 不能为空')
    if len(values) > 20:
        raise ValueError('一次最多删除 20 个策略')
    oids = []
    for value in values:
        oid = _object_id(value)
        if oid not in oids:
            oids.append(oid)
    found = {item['_id']: item for item in conn_db('policy').find({'_id': {'$in': oids}})}
    missing = [str(oid) for oid in oids if oid not in found]
    if missing:
        raise ValueError('以下策略不存在：{}'.format('、'.join(missing)))
    ids = [str(oid) for oid in oids]
    referenced = list(conn_db('task_schedule').find({
        'policy_id': {'$in': ids},
        'status': 'scheduled',
    }, {'policy_id': 1, 'name': 1}))
    if referenced:
        names = []
        for item in referenced:
            policy_name = found.get(ObjectId(item.get('policy_id')), {}).get('name', item.get('policy_id'))
            names.append('{}（计划任务：{}）'.format(policy_name, item.get('name', '')))
        raise ValueError('策略仍被未结束的计划任务引用，请先删除或停用计划任务：{}'.format(
            '；'.join(dict.fromkeys(names))))
    conn_db('policy').delete_many({'_id': {'$in': oids}})
    return {
        'deleted': len(oids),
        'policies': [found[oid].get('name', '') for oid in oids],
    }


def call(name, arguments):
    if not isinstance(arguments, dict):
        raise ValueError('工具参数必须是对象')
    if name == SCHEMA:
        return _schema_payload()
    if name == LIST_POLICIES:
        keyword = str(arguments.get('keyword') or '').strip()
        page = arguments.get('page', 1)
        size = arguments.get('size', 20)
        if type(page) is not int or page < 1:
            raise ValueError('page 必须是大于等于 1 的整数')
        if type(size) is not int or not 1 <= size <= MAX_LIST_SIZE:
            raise ValueError('size 必须是 1 到 {} 的整数'.format(MAX_LIST_SIZE))
        query = {}
        if keyword:
            query = {'$or': [
                {'name': {'$regex': re.escape(keyword), '$options': 'i'}},
                {'desc': {'$regex': re.escape(keyword), '$options': 'i'}},
            ]}
        collection = conn_db('policy')
        total = collection.count_documents(query)
        cursor = collection.find(query).sort([('update_date', -1)]).skip((page - 1) * size).limit(size)
        items = []
        for document in cursor:
            summary = _summary(document)
            items.append({
                'policy_id': summary['policy_id'],
                'name': summary['name'],
                'desc': summary['desc'],
                'scope_id': summary['scope_id'],
                'poc_enabled': summary['poc_enabled'],
                'brute_enabled': summary['brute_enabled'],
                'update_date': summary['update_date'],
            })
        return {'total': total, 'page': page, 'size': size, 'items': items}
    if name == GET_POLICY:
        return _summary(_find_policy(arguments.get('policy_id')))
    if name == POLICY_PLUGINS:
        document = _find_policy(arguments.get('policy_id'))
        plugin_type = arguments.get('plugin_type', 'poc')
        if plugin_type not in ('poc', 'brute'):
            raise ValueError('plugin_type 只能是 poc 或 brute')
        keyword = str(arguments.get('keyword') or '').strip().lower()
        enabled_only = arguments.get('enabled_only', False)
        if type(enabled_only) is not bool:
            raise ValueError('enabled_only 必须是布尔值')
        page = arguments.get('page', 1)
        size = arguments.get('size', 50)
        if type(page) is not int or page < 1:
            raise ValueError('page 必须是大于等于 1 的整数')
        if type(size) is not int or not 1 <= size <= MAX_LIST_SIZE:
            raise ValueError('size 必须是 1 到 {} 的整数'.format(MAX_LIST_SIZE))
        entries = (document.get('policy') or {}).get('{}_config'.format(plugin_type)) or []
        filtered = []
        for item in entries:
            if not isinstance(item, dict):
                continue
            if enabled_only and not item.get('enable'):
                continue
            if keyword:
                haystack = '{} {}'.format(
                    item.get('plugin_name', ''), item.get('vul_name', '')).lower()
                if keyword not in haystack:
                    continue
            filtered.append({
                'plugin_name': item.get('plugin_name', ''),
                'vul_name': item.get('vul_name', ''),
                'enable': bool(item.get('enable')),
            })
        start = (page - 1) * size
        return {
            'policy_id': str(document['_id']),
            'policy_name': document.get('name', ''),
            'plugin_type': plugin_type,
            'total': len(filtered),
            'page': page,
            'size': size,
            'items': filtered[start:start + size],
        }
    if name == CREATE_POLICY:
        return _create(arguments)
    if name == UPDATE_POLICY:
        return _update(arguments)
    if name == DELETE_POLICY:
        return _delete(arguments)
    raise ValueError('不存在的策略工具：{}'.format(name))
