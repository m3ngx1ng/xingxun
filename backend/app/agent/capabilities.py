"""能力注册表：内置工具、工作空间、工具库与外部 MCP 的统一登记与开关。

设计要点：
- 注册表只做「登记、分组、开关」，执行分别落到 tools / workspace / toolbox_tools / MCP Bundle；
- 定义里可以按「能力组」选择，避免逐项勾选几十个工具；
- 风险等级由平台判定：readonly 不触达目标，controlled 会执行外部动作，write 只写平台数据。
"""
import time

from app.agent import actions, manage_tools, policy_tools, shell_exec, toolbox_tools, tools, workspace
from app.utils.conn import conn_db

KIND_BUILTIN = 'builtin'
KIND_MCP = 'mcp'
KIND_TOOLBOX = 'toolbox'
KINDS = (KIND_BUILTIN, KIND_MCP, KIND_TOOLBOX)
KIND_LABELS = {
    KIND_BUILTIN: '平台内置',
    KIND_MCP: '外部 MCP',
    KIND_TOOLBOX: '工具库',
}

RISK_READONLY = 'readonly'
RISK_CONTROLLED = 'controlled'
RISK_WRITE = 'write'
RISKS = (RISK_READONLY, RISK_CONTROLLED, RISK_WRITE)
RISK_LABELS = {
    RISK_READONLY: '只读',
    RISK_CONTROLLED: '主动执行',
    RISK_WRITE: '写入平台',
}

GROUP_PLATFORM_READ = 'group:platform_read'
GROUP_PLATFORM_WRITE = 'group:platform_write'
GROUP_PLATFORM_ACTION = 'group:platform_action'
GROUP_CONTENT_MANAGE = 'group:content_manage'
GROUP_POLICY_MANAGE = 'group:policy_manage'
GROUP_WORKSPACE = 'group:workspace'
GROUP_SHELL = 'group:shell'
GROUP_PROBE = 'group:probe'
GROUP_TOOLBOX = 'group:toolbox'
GROUP_MCP = 'group:mcp'

GROUPS = (
    {'value': GROUP_PLATFORM_READ, 'label': '平台数据读取',
     'description': '任务、资产、结果、日志、技能正文与扫描策略的只读查询'},
    {'value': GROUP_PLATFORM_ACTION, 'label': '平台任务下发',
     'description': '下发资产发现任务、创建资产分组、计划任务与 GitHub 任务，均需人工确认后执行'},
    {'value': GROUP_CONTENT_MANAGE, 'label': 'POC 与指纹管理',
     'description': '直接增删改查平台 PoC 与指纹规则，写入立即生效'},
    {'value': GROUP_POLICY_MANAGE, 'label': '策略配置管理',
     'description': '读取策略结构说明，直接增删改查扫描策略，写入立即生效'},
    {'value': GROUP_WORKSPACE, 'label': '工作空间文件',
     'description': '在对话工作空间中读写、删除文件'},
    {'value': GROUP_SHELL, 'label': '工作区命令执行',
     'description': '在工作空间执行 shell 命令，运行脚本与安装依赖'},
    {'value': GROUP_TOOLBOX, 'label': '工具库执行',
     'description': '调用工具库中已安装的 nmap、nuclei 等二进制'},
    {'value': GROUP_PLATFORM_WRITE, 'label': '结论写入平台',
     'description': '把确认的问题写入发现库，等待人工复核'},
    {'value': GROUP_PROBE, 'label': '受控目标探测',
     'description': '在授权范围内做单次只读 HTTP 探测'},
    {'value': GROUP_MCP, 'label': '外部 MCP 工具',
     'description': '接入用户在智能体配置中登记的 MCP 服务'},
)


def now_text():
    return time.strftime('%Y-%m-%d %H:%M:%S')


def _collection():
    return conn_db('capability_registry')


def builtin_read_keys():
    names = {item['name'] for item in tools.TOOLS}
    return names | {tools.LOAD_SKILL, tools.READ_SKILL_FILE} | actions.read_keys()


def builtin_write_keys():
    return {tools.RECORD_FINDING}


def action_keys():
    return actions.write_keys()


def content_keys():
    return manage_tools.keys()


def policy_keys():
    return policy_tools.keys()


def workspace_keys():
    return set(workspace.spec_map())


def probe_keys():
    return {tools.HTTP_PROBE}


def shell_keys():
    return {shell_exec.RUN_COMMAND}


def toolbox_keys():
    return set(toolbox_tools.spec_map())


GROUP_RESOLVERS = {
    GROUP_PLATFORM_READ: builtin_read_keys,
    GROUP_PLATFORM_ACTION: action_keys,
    GROUP_CONTENT_MANAGE: content_keys,
    GROUP_POLICY_MANAGE: policy_keys,
    GROUP_PLATFORM_WRITE: builtin_write_keys,
    GROUP_WORKSPACE: workspace_keys,
    GROUP_SHELL: shell_keys,
    GROUP_PROBE: probe_keys,
    GROUP_TOOLBOX: toolbox_keys,
}


def expand(allowed):
    """把「能力组 + 具体能力」展开成能力键集合。"""
    result = set()
    for item in allowed or []:
        text = str(item or '').strip()
        if not text:
            continue
        resolver = GROUP_RESOLVERS.get(text)
        if resolver:
            result |= resolver()
        elif text.startswith('group:'):
            # 未知能力组不影响其它项，避免旧定义直接不可用。
            continue
        else:
            result.add(text)
    return result


def wants_mcp(allowed):
    """定义是否需要接入全部外部 MCP 服务。"""
    return any(str(item or '').strip() == GROUP_MCP for item in allowed or [])


def spec_map():
    """全部可执行工具的声明，按名称索引。"""
    result = dict(tools.spec_map())
    result.update(actions.spec_map())
    result.update(manage_tools.spec_map())
    result.update(policy_tools.spec_map())
    result.update(workspace.spec_map())
    result.update(shell_exec.spec_map())
    result.update(toolbox_tools.spec_map())
    return result


def _group_of(key, kind):
    if kind == KIND_MCP:
        return GROUP_MCP
    if kind == KIND_TOOLBOX or key.startswith(toolbox_tools.KEY_PREFIX):
        return GROUP_TOOLBOX
    if key == shell_exec.RUN_COMMAND:
        return GROUP_SHELL
    if key in workspace_keys():
        return GROUP_WORKSPACE
    if key == tools.HTTP_PROBE:
        return GROUP_PROBE
    if key == tools.RECORD_FINDING:
        return GROUP_PLATFORM_WRITE
    if key in action_keys():
        return GROUP_PLATFORM_ACTION
    if key in content_keys():
        return GROUP_CONTENT_MANAGE
    if key in policy_keys():
        return GROUP_POLICY_MANAGE
    return GROUP_PLATFORM_READ


def _upsert(entry):
    """按 key 写入；已有记录只更新描述类字段，保留用户的开关与审批设置。"""
    existing = _collection().find_one({'key': entry['key']})
    if existing:
        _collection().update_one({'_id': existing['_id']}, {'$set': {
            'name': entry['name'],
            'description': entry['description'],
            'kind': entry['kind'],
            'group': entry['group'],
            'source': entry.get('source', ''),
            'updated_at': now_text(),
        }})
        return
    entry.update({
        'enabled': entry.get('enabled', True),
        'requires_approval': entry.get('requires_approval', False),
        'created_at': now_text(),
        'updated_at': now_text(),
    })
    _collection().update_one({'key': entry['key']}, {'$set': entry}, upsert=True)


def sync():
    """把内置工具、工作空间、工具库与外部 MCP 同步进注册表。"""
    for item in tools.describe():
        _upsert({
            'key': item['name'],
            'name': item['name'],
            'description': item['description'],
            'kind': KIND_BUILTIN,
            'group': _group_of(item['name'], KIND_BUILTIN),
            'risk': item.get('risk', RISK_READONLY),
            'source': 'tools',
            'enabled': True,
        })

    for item in actions.describe():
        _upsert({
            'key': item['name'],
            'name': item['name'],
            'description': item['description'],
            'kind': KIND_BUILTIN,
            'group': _group_of(item['name'], KIND_BUILTIN),
            'risk': item.get('risk', RISK_WRITE),
            'source': 'actions',
            'enabled': True,
        })

    for item in manage_tools.describe():
        _upsert({
            'key': item['name'],
            'name': item['name'],
            'description': item['description'],
            'kind': KIND_BUILTIN,
            'group': GROUP_CONTENT_MANAGE,
            'risk': item.get('risk', RISK_WRITE),
            'source': 'manage',
            'enabled': True,
        })

    for item in policy_tools.describe():
        _upsert({
            'key': item['name'],
            'name': item['name'],
            'description': item['description'],
            'kind': KIND_BUILTIN,
            'group': GROUP_POLICY_MANAGE,
            'risk': item.get('risk', RISK_WRITE),
            'source': 'policy',
            'enabled': True,
        })

    for key, spec in workspace.spec_map().items():
        risk = RISK_READONLY if key in (workspace.WORKSPACE_LIST, workspace.WORKSPACE_READ) else RISK_WRITE
        _upsert({
            'key': key,
            'name': key,
            'description': spec['function']['description'],
            'kind': KIND_BUILTIN,
            'group': GROUP_WORKSPACE,
            'risk': risk,
            'source': 'workspace',
            'enabled': True,
        })

    for key, spec in shell_exec.spec_map().items():
        _upsert({
            'key': key,
            'name': '工作区命令执行',
            'description': spec['function']['description'],
            'kind': KIND_BUILTIN,
            'group': GROUP_SHELL,
            'risk': RISK_CONTROLLED,
            'source': 'shell',
            'enabled': True,
        })

    for item in toolbox_tools.describe():
        _upsert({
            'key': item['name'],
            'name': item['name_label'],
            'description': item['description'],
            'kind': KIND_TOOLBOX,
            'group': GROUP_TOOLBOX,
            'risk': RISK_CONTROLLED,
            'source': item.get('source', ''),
            'enabled': True,
        })

    from app.agent import mcp
    for name, entry in (mcp.load().get('mcpServers') or {}).items():
        if not isinstance(entry, dict):
            continue
        _upsert({
            'key': 'mcp:{}'.format(name),
            'name': name,
            'description': str(entry.get('description') or '外部 MCP 服务，工具在运行时动态列出'),
            'kind': KIND_MCP,
            'group': GROUP_MCP,
            'risk': RISK_CONTROLLED,
            'source': entry.get('url') or entry.get('command') or '',
            'enabled': entry.get('enabled', True) is not False,
        })

    _prune_stale(set(spec_map().keys()))


def _prune_stale(valid_keys):
    """清理历史遗留项：早期 toolbox:xxx 命名、已卸载工具与已删除的 MCP 服务。"""
    from app.agent import mcp
    mcp_keys = {'mcp:{}'.format(name) for name in (mcp.load().get('mcpServers') or {})}
    for item in _collection().find({'key': {'$regex': '^(?:toolbox|mcp:)'}}):
        key = item.get('key', '')
        if key in valid_keys or key in mcp_keys:
            continue
        _collection().delete_one({'_id': item['_id']})


def serialize(item):
    return {
        'id': str(item['_id']),
        'key': item.get('key', ''),
        'name': item.get('name', ''),
        'description': item.get('description', ''),
        'kind': item.get('kind', KIND_BUILTIN),
        'kind_label': KIND_LABELS.get(item.get('kind'), item.get('kind', '')),
        'group': item.get('group', ''),
        'group_label': next((g['label'] for g in GROUPS if g['value'] == item.get('group')), ''),
        'risk': item.get('risk', RISK_READONLY),
        'risk_label': RISK_LABELS.get(item.get('risk'), item.get('risk', '')),
        'source': item.get('source', ''),
        'enabled': bool(item.get('enabled', True)),
        'requires_approval': bool(item.get('requires_approval', False)),
        'updated_at': item.get('updated_at', ''),
    }


def list_capabilities():
    cursor = _collection().find({}).sort([('group', 1), ('key', 1)])
    return [serialize(item) for item in cursor]


def update_capability(key, value):
    """只允许调整启用状态与审批要求；风险等级由平台判定。"""
    if not isinstance(value, dict):
        raise ValueError('能力配置必须是对象')
    document = _collection().find_one({'key': str(key or '').strip()})
    if not document:
        raise ValueError('能力不存在')
    update = {'updated_at': now_text()}
    if 'enabled' in value:
        if type(value['enabled']) is not bool:
            raise ValueError('启用状态必须是布尔值')
        update['enabled'] = value['enabled']
    if 'requires_approval' in value:
        if type(value['requires_approval']) is not bool:
            raise ValueError('审批开关必须是布尔值')
        update['requires_approval'] = value['requires_approval']
    _collection().update_one({'_id': document['_id']}, {'$set': update})
    document.update(update)
    return serialize(document)


def enabled_keys():
    """当前启用的能力键；首次运行或同步失败时退回全部可执行工具。"""
    try:
        sync()
    except Exception:
        pass
    cursor = _collection().find({'enabled': True}, {'key': 1})
    keys = {item.get('key', '') for item in cursor}
    if not keys:
        return set(spec_map().keys())
    return keys


def specs(allowed=None):
    """按定义与注册表生成工具声明。"""
    keys = enabled_keys()
    if allowed is not None:
        keys &= expand(allowed)
    return [spec for key, spec in spec_map().items() if key in keys]


def check_callable(name):
    """调用前校验能力是否登记并启用。"""
    key = str(name or '').strip()
    document = _collection().find_one({'key': key})
    if not document:
        return
    if not document.get('enabled', True):
        raise ValueError('能力「{}」已在能力注册表中停用'.format(key))


def call(name, arguments, skill_names=None, context=None):
    """统一执行入口：按能力类型分派，避免出现两套调用路径。"""
    check_callable(name)
    key = str(name or '').strip()
    if key == shell_exec.RUN_COMMAND:
        return shell_exec.call(arguments, context)
    if key.startswith(toolbox_tools.KEY_PREFIX):
        return toolbox_tools.call(key, arguments, context)
    if key in actions.spec_map():
        return actions.call(key, arguments, context)
    if key in manage_tools.spec_map():
        return manage_tools.call(key, arguments, context)
    if key in policy_tools.spec_map():
        return policy_tools.call(key, arguments)
    if key in workspace.spec_map():
        return workspace.call(key, arguments, context)
    return tools.call(key, arguments, skill_names=skill_names, context=context)
