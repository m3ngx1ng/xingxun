"""Agent 可下发的平台动作：任务、资产分组、计划任务与 GitHub 任务。

写操作采用「两段式」：
1. 模型调用动作工具时只生成一条 agent_action 待确认记录，不触达平台；
2. 用户在对话页面点击确认后，才由 confirm() 真正落库并下发。

系统设置、模型配置、授权范围、能力开关等管理动作不在此注册任何工具，
模型即使被诱导也无法通过这些工具改动平台配置。
"""
import json
import re
import time
import uuid

from bson import ObjectId
from bson.errors import InvalidId
from pymongo import ReturnDocument

from app import utils
from app.helpers import get_options_by_policy_id, submit_task_task
from app.modules import TaskScheduleStatus, TaskStatus, TaskTag
from app.utils.conn import conn_db

ACTION_TASK = 'create_scan_task'
ACTION_SCOPE = 'create_scope'
ACTION_SCHEDULE = 'create_schedule'
ACTION_GITHUB_TASK = 'create_github_task'
ACTION_ICP_QUERY = 'create_icp_query'
ACTION_COMPANY_QUERY = 'create_company_query'
LIST_POLICIES = 'list_policies'
SEARCH_COMPANY = 'search_company'
CHECK_COMPANY_PROVIDERS = 'check_company_providers'

ACTION_LABELS = {
    ACTION_TASK: '下发资产发现任务',
    ACTION_SCOPE: '创建资产分组',
    ACTION_SCHEDULE: '创建计划任务',
    ACTION_GITHUB_TASK: '创建 GitHub 任务',
    ACTION_ICP_QUERY: '创建企业资产查询任务',
    ACTION_COMPANY_QUERY: '创建企业资产查询（风鸟）',
}

ICP_QUERY_TYPES = ('web', 'app', 'mapp', 'kapp')
# 与 routes/icp.py 保持一致；真正下发前会用那边的常量再校验一次。
COMPANY_PROVIDERS = ('riskbird',)
COMPANY_QUERY_TYPES = (
    'invest', 'trademark', 'web', 'app', 'mapp', 'kapp', 'phone', 'email',
)
DEFAULT_COMPANY_QUERY_TYPES = ['invest', 'trademark', 'web', 'app']
PROVIDER_LABELS = {'riskbird': '风鸟'}

STATUS_PENDING = 'pending'
STATUS_CONFIRMED = 'confirmed'
STATUS_CANCELLED = 'cancelled'
STATUS_FAILED = 'failed'
STATUS_LABELS = {
    STATUS_PENDING: '待确认',
    STATUS_CONFIRMED: '已执行',
    STATUS_CANCELLED: '已取消',
    STATUS_FAILED: '执行失败',
}

# 未指定策略时使用的最小可用配置；策略可在「策略配置」页面维护。
DEFAULT_TASK_OPTIONS = {
    'domain_brute': True,
    'port_scan': True,
    'service_detection': True,
    'site_identify': True,
    'skip_scan_cdn_ip': True,
    'nuclei_scan': False,
    'file_leak': False,
    'site_spider': False,
}

MAX_TEXT = 200
MAX_SCOPE_ITEMS = 200
OBJECT_ID_RE = re.compile(r'^[0-9a-fA-F]{24}$')


def now_text():
    return time.strftime('%Y-%m-%d %H:%M:%S')


def _collection():
    return conn_db('agent_action')


def _text(value, label, required=True, limit=MAX_TEXT):
    text = str(value or '').strip()
    if not text:
        if required:
            raise ValueError('请提供{}'.format(label))
        return ''
    if len(text) > limit:
        raise ValueError('{}不能超过 {} 字'.format(label, limit))
    return text


def _object_id(value, label):
    text = str(value or '').strip()
    if not OBJECT_ID_RE.match(text):
        raise ValueError('{}必须是 24 位十六进制ID'.format(label))
    return text


def _policy_name(policy_id):
    try:
        item = conn_db('policy').find_one({'_id': ObjectId(policy_id)})
    except (InvalidId, TypeError):
        item = None
    return str((item or {}).get('name') or '')


# ---------------------------------------------------------------------------
# 工具声明
# ---------------------------------------------------------------------------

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
    tool(LIST_POLICIES, '列出平台已有的扫描策略（ID 与名称），供下发任务或计划任务时选择 policy_id。只读。',
         {'keyword': {'type': 'string', 'description': '按名称包含匹配，可留空'}}),
    tool(ACTION_TASK,
         '下发资产发现任务（域名或 IP）。写操作：调用后只生成待确认动作，用户确认后才会真正下发。',
         {
             'target': {'type': 'string', 'description': '目标，域名、IP 或 CIDR，多个用空格分隔'},
             'name': {'type': 'string', 'description': '任务名称'},
             'policy_id': {'type': 'string', 'description': '扫描策略 ID，可留空使用默认配置'},
         },
         ['target', 'name']),
    tool(ACTION_SCOPE,
         '创建资产分组（资产范围），可同时设置黑名单。写操作：调用后只生成待确认动作。',
         {
             'name': {'type': 'string', 'description': '资产分组名称'},
             'scope': {'type': 'string', 'description': '范围，域名或 IP/CIDR，多个用空格或逗号分隔'},
             'black_scope': {'type': 'string', 'description': '排除范围，可留空'},
         },
         ['name', 'scope']),
    tool(ACTION_SCHEDULE,
         '创建计划任务：一次性（future_scan）或周期（recurrent_scan）。写操作：调用后只生成待确认动作。',
         {
             'name': {'type': 'string', 'description': '计划任务名称'},
             'target': {'type': 'string', 'description': '目标，域名、IP 或 URL'},
             'policy_id': {'type': 'string', 'description': '扫描策略 ID，可先用 list_policies 查询'},
             'schedule_type': {'type': 'string', 'enum': ['future_scan', 'recurrent_scan'],
                               'description': 'future_scan 定时一次性，recurrent_scan 周期'},
             'cron': {'type': 'string', 'description': '周期任务的 Cron 表达式，future_scan 时留空'},
             'start_date': {'type': 'string', 'description': '一次性任务的开始时间，格式 YYYY-MM-DD HH:mm:ss'},
             'task_tag': {'type': 'string', 'enum': ['task', 'risk_cruising'],
                          'description': 'task 资产发现，risk_cruising 风险巡航'},
         },
         ['name', 'target', 'policy_id', 'schedule_type', 'task_tag']),
    tool(ACTION_GITHUB_TASK,
         '创建 GitHub 关键字监控任务。写操作：调用后只生成待确认动作。',
         {
             'name': {'type': 'string', 'description': '任务名称'},
             'keyword': {'type': 'string', 'description': '监控关键字，如企业域名或品牌词'},
         },
         ['name', 'keyword']),
    tool(ACTION_ICP_QUERY,
         '创建企业资产查询（ICP 备案）任务，按公司名称查备案站点与 App。写操作：调用后只生成待确认动作。',
         {
             'name': {'type': 'string', 'description': '任务名称'},
             'target': {'type': 'string', 'description': '目标公司全称'},
             'query_type': {
                 'type': 'array',
                 'items': {'type': 'string', 'enum': list(ICP_QUERY_TYPES)},
                 'description': '查询类型，web 网站、app 应用；默认 web 与 app',
             },
         },
         ['name', 'target']),
    tool(CHECK_COMPANY_PROVIDERS,
         '检查风鸟数据源是否已启用、配置完整，并列出支持的查询类型。只读。',
         {}),
    tool(SEARCH_COMPANY,
         '按公司名称关键字搜索企业（风鸟），返回候选企业及其 provider_id，供创建企业资产查询时使用。只读，不创建任务。',
         {
             'keyword': {'type': 'string', 'description': '企业名称关键字，例如「腾讯」'},
         },
         ['keyword']),
    tool(ACTION_COMPANY_QUERY,
         '创建企业资产查询任务（风鸟），按企业查询投资、商标、网站、App、电话、邮箱等资产；'
         '需先用 search_company 拿到 provider_ids。写操作：调用后只生成待确认动作。',
         {
             'name': {'type': 'string', 'description': '任务名称'},
             'company_name': {'type': 'string', 'description': '企业全称'},
             'providers': {
                 'type': 'array',
                 'items': {'type': 'string', 'enum': list(COMPANY_PROVIDERS)},
                 'description': '数据源列表，固定为 ["riskbird"]',
             },
             'provider_ids': {
                 'type': 'object',
                 'description': '各数据源企业ID，如 {"riskbird":"..."}，来自 search_company 返回结果',
             },
             'query_type': {
                 'type': 'array',
                 'items': {'type': 'string', 'enum': list(COMPANY_QUERY_TYPES)},
                 'description': '查询类型，默认 invest、trademark、web、app',
             },
         },
         ['name', 'company_name', 'providers', 'provider_ids']),
)


def spec_map():
    return {item['function']['name']: item for item in SPECS}


READONLY_TOOLS = (LIST_POLICIES, CHECK_COMPANY_PROVIDERS, SEARCH_COMPANY)


def describe():
    return [{
        'name': item['function']['name'],
        'description': item['function']['description'],
        'risk': 'readonly' if item['function']['name'] in READONLY_TOOLS else 'write',
    } for item in SPECS]


def write_keys():
    return {name for name in spec_map() if name not in READONLY_TOOLS}


def read_keys():
    return set(READONLY_TOOLS)


# ---------------------------------------------------------------------------
# 待确认动作
# ---------------------------------------------------------------------------

def _payload_for(action_type, arguments):
    """把模型参数收敛成可展示、可执行的载荷；非法参数直接抛错。"""
    if action_type == ACTION_TASK:
        policy_id = _text(arguments.get('policy_id'), '策略ID', required=False, limit=64)
        if policy_id:
            _object_id(policy_id, '策略ID')
        return {
            'target': _text(arguments.get('target'), '目标', limit=1000),
            'name': _text(arguments.get('name'), '任务名称'),
            'policy_id': policy_id,
            'policy_name': _policy_name(policy_id) if policy_id else '',
        }
    if action_type == ACTION_SCOPE:
        return {
            'name': _text(arguments.get('name'), '资产分组名称'),
            'scope': _text(arguments.get('scope'), '资产范围', limit=2000),
            'black_scope': _text(arguments.get('black_scope'), '排除范围', required=False, limit=2000),
        }
    if action_type == ACTION_SCHEDULE:
        schedule_type = _text(arguments.get('schedule_type'), '计划类型', limit=32)
        if schedule_type not in ('future_scan', 'recurrent_scan'):
            raise ValueError('计划类型只能是 future_scan 或 recurrent_scan')
        task_tag = _text(arguments.get('task_tag'), '任务类别', limit=32)
        if task_tag not in (TaskTag.TASK, TaskTag.RISK_CRUISING):
            raise ValueError('任务类别只能是 task 或 risk_cruising')
        return {
            'name': _text(arguments.get('name'), '计划任务名称'),
            'target': _text(arguments.get('target'), '目标', limit=1000),
            'policy_id': _object_id(arguments.get('policy_id'), '策略ID'),
            'schedule_type': schedule_type,
            'cron': _text(arguments.get('cron'), 'Cron 表达式', required=False, limit=120),
            'start_date': _text(arguments.get('start_date'), '开始时间', required=False, limit=40),
            'task_tag': task_tag,
        }
    if action_type == ACTION_GITHUB_TASK:
        return {
            'name': _text(arguments.get('name'), '任务名称'),
            'keyword': _text(arguments.get('keyword'), '关键字', limit=120),
        }
    if action_type == ACTION_ICP_QUERY:
        raw_types = arguments.get('query_type') or ['web', 'app']
        if not isinstance(raw_types, list) or not raw_types:
            raise ValueError('查询类型必须是非空数组')
        query_type = []
        for item in raw_types:
            value = str(item or '').strip()
            if value not in ICP_QUERY_TYPES:
                raise ValueError('查询类型只能是 {}'.format('、'.join(ICP_QUERY_TYPES)))
            if value not in query_type:
                query_type.append(value)
        return {
            'name': _text(arguments.get('name'), '任务名称'),
            'target': _text(arguments.get('target'), '目标公司', limit=200),
            'query_type': query_type,
        }
    if action_type == ACTION_COMPANY_QUERY:
        return _company_query_payload(arguments)
    raise ValueError('不支持的动作类型：{}'.format(action_type))


def _company_query_payload(arguments):
    providers = arguments.get('providers')
    if not isinstance(providers, list) or not providers:
        raise ValueError('providers 必须是非空的数组')
    provider_list = []
    for item in providers:
        value = str(item or '').strip()
        if value not in COMPANY_PROVIDERS:
            raise ValueError('数据源只能是 {}'.format('、'.join(COMPANY_PROVIDERS)))
        if value not in provider_list:
            provider_list.append(value)

    raw_ids = arguments.get('provider_ids')
    if not isinstance(raw_ids, dict):
        raise ValueError('provider_ids 必须是对象')
    provider_ids = {}
    for provider in provider_list:
        value = str(raw_ids.get(provider) or '').strip()
        if not value:
            raise ValueError('缺少 {} 对应的企业ID，请先调用 {}'.format(
                PROVIDER_LABELS.get(provider, provider), SEARCH_COMPANY))
        if len(value) > 120:
            raise ValueError('企业ID长度不合法')
        provider_ids[provider] = value

    raw_types = arguments.get('query_type') or DEFAULT_COMPANY_QUERY_TYPES
    if not isinstance(raw_types, list) or not raw_types:
        raise ValueError('query_type 必须是非空数组')
    query_type = []
    for item in raw_types:
        value = str(item or '').strip()
        if value not in COMPANY_QUERY_TYPES:
            raise ValueError('查询类型只能是 {}'.format('、'.join(COMPANY_QUERY_TYPES)))
        if value not in query_type:
            query_type.append(value)

    return {
        'name': _text(arguments.get('name'), '任务名称'),
        'company_name': _text(arguments.get('company_name'), '企业名称'),
        'providers': provider_list,
        'provider_ids': provider_ids,
        'query_type': query_type,
    }


def _describe_action(action_type, payload):
    if action_type == ACTION_TASK:
        policy = '，策略：' + payload['policy_name'] if payload.get('policy_name') else '，策略：默认配置'
        return '任务「{}」，目标：{}{}'.format(payload['name'], payload['target'], policy)
    if action_type == ACTION_SCOPE:
        return '资产分组「{}」，范围：{}'.format(payload['name'], payload['scope'])
    if action_type == ACTION_SCHEDULE:
        when = payload.get('cron') or payload.get('start_date') or '未填写'
        return '计划任务「{}」，目标：{}，{}（{}）'.format(
            payload['name'], payload['target'], payload['schedule_type'], when)
    if action_type == ACTION_GITHUB_TASK:
        return 'GitHub 任务「{}」，关键字：{}'.format(payload['name'], payload['keyword'])
    if action_type == ACTION_COMPANY_QUERY:
        return '企业资产查询「{}」，公司：{}，数据源：风鸟，类型：{}'.format(
            payload['name'], payload['company_name'], '、'.join(payload['query_type']))
    return '企业资产查询「{}」，公司：{}，类型：{}'.format(
        payload['name'], payload['target'], '、'.join(payload['query_type']))


def create_pending(action_type, arguments, context=None):
    """生成一条待确认动作；不触达任务、资产组等业务集合。"""
    if action_type not in ACTION_LABELS:
        raise ValueError('不支持的动作类型：{}'.format(action_type))
    payload = _payload_for(action_type, arguments)
    context = context or {}
    document = {
        'action_type': action_type,
        'action_label': ACTION_LABELS[action_type],
        'summary': _describe_action(action_type, payload),
        'payload': payload,
        'status': STATUS_PENDING,
        'run_id': str(context.get('run_id') or ''),
        'conversation_id': str(context.get('conversation_id') or ''),
        'definition_id': str(context.get('definition_id') or ''),
        'error': '',
        'result': {},
        'created_at': now_text(),
        'decided_at': '',
    }
    action_id = str(_collection().insert_one(document).inserted_id)
    return action_id, document


def serialize(item):
    return {
        'id': str(item['_id']),
        'action_type': item.get('action_type', ''),
        'action_label': item.get('action_label', ''),
        'summary': item.get('summary', ''),
        'payload': item.get('payload') or {},
        'status': item.get('status', STATUS_PENDING),
        'status_label': STATUS_LABELS.get(item.get('status'), item.get('status', '')),
        'run_id': item.get('run_id', ''),
        'conversation_id': item.get('conversation_id', ''),
        'error': item.get('error', ''),
        'result': item.get('result') or {},
        'created_at': item.get('created_at', ''),
        'decided_at': item.get('decided_at', ''),
    }


def cancel_pending_for_runs(run_ids):
    """被新消息打断的运行不再保留待确认动作，避免留下过期待办。"""
    ids = [str(item) for item in (run_ids or []) if item]
    if not ids:
        return 0
    result = _collection().update_many(
        {'run_id': {'$in': ids}, 'status': STATUS_PENDING},
        {'$set': {'status': STATUS_CANCELLED, 'decided_at': now_text()}},
    )
    return result.modified_count


def list_actions(conversation_id='', status='', limit=100):
    query = {}
    conversation_id = str(conversation_id or '').strip()
    if conversation_id:
        query['conversation_id'] = conversation_id
    status = str(status or '').strip()
    if status:
        if status not in STATUS_LABELS:
            raise ValueError('动作状态无效')
        query['status'] = status
    cursor = _collection().find(query).sort('_id', -1).limit(max(1, min(int(limit or 100), 200)))
    return [serialize(item) for item in cursor]


def _get(action_id):
    try:
        document = _collection().find_one({'_id': ObjectId(str(action_id))})
    except (InvalidId, TypeError):
        document = None
    if not document:
        raise ValueError('待确认动作不存在')
    return document


def cancel(action_id):
    document = _get(action_id)
    if document.get('status') != STATUS_PENDING:
        raise ValueError('该动作已处理，无法取消')
    decided_at = now_text()
    _collection().update_one({'_id': document['_id']}, {'$set': {
        'status': STATUS_CANCELLED,
        'decided_at': decided_at,
    }})
    document['status'] = STATUS_CANCELLED
    document['decided_at'] = decided_at
    result = serialize(document)
    # 01：用户取消后同样自动续跑，让智能体知道该动作未执行并继续下一步。
    result['resume_run_id'] = _continue_after_action(document)
    return result


def confirm(action_id):
    """用户确认后真正执行；执行失败保留失败状态与原因，便于排查。"""
    document = _get(action_id)
    if document.get('status') != STATUS_PENDING:
        raise ValueError('该动作已处理，请勿重复确认')
    handler = HANDLERS.get(document.get('action_type'))
    if not handler:
        raise ValueError('不支持的动作类型')
    decided_at = now_text()
    try:
        result = handler(document.get('payload') or {})
    except Exception as exc:
        utils.get_logger().exception('智能体动作执行失败：%s', document.get('action_type'))
        _collection().update_one({'_id': document['_id']}, {'$set': {
            'status': STATUS_FAILED,
            'error': str(exc),
            'decided_at': decided_at,
        }})
        document.update({'status': STATUS_FAILED, 'error': str(exc), 'decided_at': decided_at})
        data = serialize(document)
        data['resume_run_id'] = _continue_after_action(document)
        return data

    _collection().update_one({'_id': document['_id']}, {'$set': {
        'status': STATUS_CONFIRMED,
        'result': result,
        'error': '',
        'decided_at': decided_at,
    }})
    document.update({'status': STATUS_CONFIRMED, 'result': result,
                     'decided_at': decided_at})
    data = serialize(document)
    data['resume_run_id'] = _continue_after_action(document)
    return data


# ---------------------------------------------------------------------------
# 动作决策后的自动续跑
# ---------------------------------------------------------------------------

RESULT_BRIEF_LIMIT = 1500


def _result_brief(document):
    status = document.get('status')
    if status == STATUS_CONFIRMED:
        text = json.dumps(document.get('result') or {}, ensure_ascii=False, default=str)
        if len(text) > RESULT_BRIEF_LIMIT:
            text = text[:RESULT_BRIEF_LIMIT] + '…'
        return '已执行，结果：{}'.format(text)
    if status == STATUS_FAILED:
        return '执行失败：{}'.format(str(document.get('error') or '未知错误')[:500])
    if status == STATUS_CANCELLED:
        return '已被用户取消'
    return '当前状态：{}'.format(STATUS_LABELS.get(status, status))


def _resume_prompt(decided):
    lines = ['（平台通知）你之前生成的待确认动作已由用户处理：']
    for index, item in enumerate(decided, 1):
        lines.append('{}. {} —— {}'.format(
            index, item.get('summary', ''), _result_brief(item)))
    lines.append(
        '请根据上述执行结果继续下一步：已执行成功的可继续查询任务状态与结果，或直接给出最终结论；'
        '执行失败或被取消的请说明原因，必要时调整参数重新生成待确认动作；'
        '若不需要后续操作，请直接向用户给出最终结论。'
    )
    return '\n'.join(lines)


def _notice_text(decided):
    lines = ['待确认动作已处理：']
    for item in decided:
        lines.append('{}：{}'.format(
            STATUS_LABELS.get(item.get('status'), ''), item.get('summary', '')))
        if item.get('status') == STATUS_FAILED and item.get('error'):
            lines.append('失败原因：{}'.format(str(item.get('error'))[:500]))
    return '\n'.join(lines)


def _start_resume(source_run_id):
    """为已决策的动作发起续跑；同一来源运行只续跑一次。"""
    from app import celerytask
    from app.agent import store

    runs = conn_db('agent_run')
    try:
        oid = ObjectId(str(source_run_id))
    except (InvalidId, TypeError):
        return ''
    source = runs.find_one({'_id': oid})
    if not source or not source.get('resume_requested'):
        return ''
    if source.get('superseded'):
        # 01：来源运行已被用户新消息打断，不再自动续跑。
        return ''
    if source.get('resume_run_id'):
        return str(source.get('resume_run_id'))
    if source.get('status') not in store.TERMINAL_STATUSES:
        # 02：来源运行还在执行，等它在 core 收尾时再触发续跑。
        return ''
    claimed = runs.find_one_and_update(
        {'_id': oid, 'resume_requested': True, 'resume_claimed': {'$ne': True}},
        {'$set': {'resume_claimed': True, 'resume_claimed_at': now_text()}},
        return_document=ReturnDocument.AFTER,
    )
    if not claimed:
        latest = runs.find_one({'_id': oid}, {'resume_run_id': 1}) or {}
        return str(latest.get('resume_run_id') or '')
    conversation_id = str(claimed.get('conversation_id') or '')
    if not conversation_id:
        return ''
    decided = list(_collection().find({
        'run_id': str(source_run_id),
        'status': {'$in': [STATUS_CONFIRMED, STATUS_FAILED, STATUS_CANCELLED]},
    }).sort('_id', 1))
    if not decided:
        return ''
    new_run_id = store.create_run(
        conversation_id, _resume_prompt(decided),
        forced_skill=str(claimed.get('forced_skill') or ''),
        definition_id=str(claimed.get('definition_id') or ''),
        version_id=str(claimed.get('version_id') or ''),
        version_no=int(claimed.get('version_no') or 0),
        config_snapshot=claimed.get('config_snapshot') or None,
        continuation=True,
    )
    runs.update_one({'_id': oid}, {'$set': {'resume_run_id': new_run_id}})
    store.touch_conversation(conversation_id)
    store.add_message(conversation_id, new_run_id, 'system', _notice_text(decided))
    try:
        celerytask.agent_run_task.delay(new_run_id)
    except Exception:
        utils.get_logger().exception('智能体自动续跑入队失败：%s', new_run_id)
        store.finish_run(new_run_id, store.RUN_ERROR, error='任务入队失败，请检查消息队列服务')
    return new_run_id


def _continue_after_action(document):
    """动作确认/取消后触发自动续跑；返回续跑运行 ID，未触发返回空串。"""
    run_id = str(document.get('run_id') or '').strip()
    conversation_id = str(document.get('conversation_id') or '').strip()
    if not run_id or not conversation_id:
        return ''
    # 03：同一运行还有待确认动作时先不续跑，等用户把所有决策做完。
    if _collection().find_one({'run_id': run_id, 'status': STATUS_PENDING}):
        return ''
    try:
        conn_db('agent_run').update_one(
            {'_id': ObjectId(run_id)}, {'$set': {'resume_requested': True}})
    except (InvalidId, TypeError):
        return ''
    return _start_resume(run_id)


def resume_after_run_finish(run_id):
    """供 core 在运行收尾时调用：处理运行期间已确认的动作。"""
    try:
        return _start_resume(run_id)
    except Exception:
        utils.get_logger().exception('智能体动作续跑失败：%s', run_id)
        return ''


# ---------------------------------------------------------------------------
# 执行器
# ---------------------------------------------------------------------------

def _task_options(policy_id):
    if not policy_id:
        return dict(DEFAULT_TASK_OPTIONS)
    options = get_options_by_policy_id(policy_id, TaskTag.TASK)
    if not options:
        raise ValueError('扫描策略不存在，请先用 list_policies 查询')
    return options


def _run_task(payload):
    options = _task_options(payload.get('policy_id'))
    items = submit_task_task(
        target=payload['target'], name=payload['name'], options=options)
    if not items:
        raise ValueError('目标解析为空，请检查域名或 IP 格式')
    return {'items': [{
        'task_id': item.get('task_id', ''),
        'name': item.get('name', ''),
        'type': item.get('type', ''),
        'target': item.get('target', ''),
    } for item in items]}


def _run_scope(payload):
    scope_array = [
        value.lower() for value in re.split(r',|\s', payload['scope']) if value
    ]
    scope_array = list(dict.fromkeys(scope_array))
    if not scope_array:
        raise ValueError('资产范围不能为空')

    domains = []
    ips = []
    for value in scope_array:
        if utils.is_valid_domain(value):
            domains.append(value)
            continue
        transfer = utils.ip.transfer_ip_scope(value)
        if transfer is None:
            raise ValueError('非法的域名或 IP：{}'.format(value))
        ips.append(transfer)

    black_array = [
        value.lower() for value in re.split(r',|\s', payload.get('black_scope') or '') if value
    ]
    document = {
        'name': payload['name'],
        'scope_type': 'mixed',
        'scope': ','.join(domains + ips),
        'scope_array': domains + ips,
        'domain_array': domains,
        'ip_array': ips,
        'black_scope': payload.get('black_scope') or '',
        'black_scope_array': list(dict.fromkeys(black_array)),
    }
    scope_id = str(conn_db('asset_scope').insert_one(document).inserted_id)
    return {'scope_id': scope_id, 'scope': document['scope']}


def _run_schedule(payload):
    schedule_type = payload['schedule_type']
    task_tag = payload['task_tag']
    target = payload['target']

    from app.helpers import task as task_helper

    if task_tag == TaskTag.TASK:
        ip_list, domain_list = task_helper.get_ip_domain_list(target)
        if not ip_list and not domain_list:
            raise ValueError('目标解析为空，请检查域名或 IP 格式')
        target = '{} {}'.format(' '.join(sorted(ip_list)), ' '.join(sorted(domain_list))).strip()
    else:
        targets = task_helper.target2list(target)
        if not targets:
            raise ValueError('目标解析为空，请检查 URL 格式')
        target = ' '.join(targets)

    policy = conn_db('policy').find_one({'_id': ObjectId(payload['policy_id'])})
    if not policy:
        raise ValueError('扫描策略不存在，请先用 list_policies 查询')

    document = {
        'name': payload['name'],
        'target': target,
        'task_tag': task_tag,
        'schedule_type': schedule_type,
        'policy_id': payload['policy_id'],
        'policy_name': policy.get('name', ''),
        'status': TaskScheduleStatus.SCHEDULED,
        'run_number': 0,
        'last_run_time': 0,
        'last_run_date': '-',
    }

    if schedule_type == 'future_scan':
        start_date = payload.get('start_date') or ''
        if not start_date:
            raise ValueError('一次性计划任务需要 start_date')
        try:
            start_time = utils.time.date2time(start_date)
        except Exception:
            raise ValueError('开始时间格式应为 YYYY-MM-DD HH:mm:ss')
        if start_time < time.time():
            raise ValueError('开始时间必须晚于当前时间')
        document.update({'start_time': start_time, 'start_date': start_date,
                         'next_run_date': start_date, 'cron': ''})
    else:
        cron = payload.get('cron') or ''
        if not cron:
            raise ValueError('周期计划任务需要 Cron 表达式')
        check_flag, message = utils.check_cron_interval(cron)
        if not check_flag:
            raise ValueError(str(message))
        _, next_sec, _ = utils.check_cron(cron)
        document.update({'start_date': '', 'start_time': 0, 'cron': cron,
                         'next_run_date': utils.time2date(time.time() + next_sec)})

    schedule_id = str(conn_db('task_schedule').insert_one(document).inserted_id)
    return {'schedule_id': schedule_id, 'name': document['name'], 'target': target}


def _run_github_task(payload):
    from app.celerytask import CeleryAction
    from app.utils.github_task import submit_github_task

    task_data = {
        'name': payload['name'],
        'keyword': payload['keyword'],
        'start_time': '-',
        'end_time': '-',
        'status': TaskStatus.WAITING,
    }
    result = submit_github_task(task_data=task_data, action=CeleryAction.GITHUB_TASK_TASK)
    if isinstance(result, str):
        raise ValueError('GitHub 任务下发失败：{}'.format(result))
    return {'task_id': result.get('task_id', ''), 'keyword': payload['keyword']}


def _run_icp_query(payload):
    from app import celerytask
    from app.routes.icp import dispatch_query_task

    run_id = uuid.uuid4().hex
    task_data = {
        'name': payload['name'],
        'target': payload['target'],
        'query_type': payload['query_type'],
        'task_type': 'icp',
        'run_id': run_id,
        'status': TaskStatus.WAITING,
        'start_time': utils.curr_date(),
        'end_time': '-',
        'statistic': {'asset_cnt': 0},
    }
    task_id = str(conn_db('icp_task').insert_one(task_data).inserted_id)
    options = {
        'task_id': task_id,
        'target': payload['target'],
        'query_type': payload['query_type'],
        'run_id': run_id,
    }
    error = dispatch_query_task(task_id, run_id, celerytask.icp_query_task, options)
    if error:
        raise ValueError('企业资产查询下发失败：{}'.format(error))
    return {'task_id': task_id, 'target': payload['target']}


def _run_company_query(payload):
    """创建风鸟企业资产查询任务；校验与落库逻辑与页面接口保持一致。"""
    from app import celerytask
    from app.routes.icp import (
        COMPANY_PROVIDERS as ROUTE_PROVIDERS,
        COMPANY_QUERY_TYPES as ROUTE_TYPES,
        _provider_config_status,
        dispatch_query_task,
    )

    providers = payload['providers']
    provider_ids = payload['provider_ids']
    query_type = payload['query_type']
    if not providers or not set(providers).issubset(ROUTE_PROVIDERS):
        raise ValueError('企业数据源不合法')
    status = _provider_config_status('riskbird')
    if not status['valid']:
        raise ValueError('风鸟数据源不可用：{}'.format(status['message']))
    if not set(query_type).issubset(ROUTE_TYPES):
        raise ValueError('查询类型不合法')

    riskbird_entid = str(provider_ids.get('riskbird') or '')
    run_id = uuid.uuid4().hex
    task_data = {
        'name': payload['name'],
        'target': payload['company_name'],
        'company_name': payload['company_name'],
        'riskbird_entid': riskbird_entid,
        'providers': ['riskbird'],
        'provider_ids': {'riskbird': riskbird_entid},
        'query_type': query_type,
        'task_type': 'company',
        'run_id': run_id,
        'status': TaskStatus.WAITING,
        'start_time': utils.curr_date(),
        'end_time': '-',
        'statistic': {'asset_cnt': 0},
    }
    task_id = str(conn_db('icp_task').insert_one(task_data).inserted_id)
    options = {
        'task_id': task_id,
        'riskbird_entid': riskbird_entid,
        'providers': ['riskbird'],
        'provider_ids': {'riskbird': riskbird_entid},
        'company_name': payload['company_name'],
        'query_type': query_type,
        'run_id': run_id,
    }
    error = dispatch_query_task(task_id, run_id, celerytask.company_query_task, options)
    if error:
        raise ValueError('企业资产查询下发失败：{}'.format(error))
    return {'task_id': task_id, 'company_name': payload['company_name']}


HANDLERS = {
    ACTION_TASK: _run_task,
    ACTION_SCOPE: _run_scope,
    ACTION_SCHEDULE: _run_schedule,
    ACTION_GITHUB_TASK: _run_github_task,
    ACTION_ICP_QUERY: _run_icp_query,
    ACTION_COMPANY_QUERY: _run_company_query,
}


# ---------------------------------------------------------------------------
# 统一调用入口
# ---------------------------------------------------------------------------

def _list_policies(arguments):
    keyword = str(arguments.get('keyword') or '').strip()
    query = {}
    if keyword:
        query['name'] = {'$regex': re.escape(keyword), '$options': 'i'}
    cursor = conn_db('policy').find(query, {'name': 1}).sort('name', 1).limit(50)
    items = [{'policy_id': str(item['_id']), 'name': item.get('name', '')} for item in cursor]
    return {'total': len(items), 'items': items}


def _check_company_providers(arguments):
    from app.routes.icp import _provider_config_status

    providers = {}
    for provider in COMPANY_PROVIDERS:
        status = _provider_config_status(provider)
        providers[provider] = {
            'label': PROVIDER_LABELS[provider],
            'enabled': bool(status['enabled']),
            'valid': bool(status['valid']),
            'message': status['message'],
            'supported_types': status['supported_types'],
        }
    return {'providers': providers}


def _search_company(arguments):
    keyword = _text(arguments.get('keyword'), '企业名称关键字', limit=120)
    from app.routes.icp import (
        _clean_company_name, _normalize_company_name, _provider_config_status,
    )
    from app.services.riskbirdClient import RiskbirdClient

    status = _provider_config_status('riskbird')
    if not status['valid']:
        raise ValueError('风鸟数据源不可用：{}'.format(status['message']))

    errors = []
    merged = {}
    try:
        items = RiskbirdClient().search_company(keyword)
    except Exception as exc:
        utils.get_logger().warning('智能体企业搜索失败 riskbird: %s', exc)
        raise ValueError('企业搜索失败：{}'.format(str(exc)[:120]))
    for item in items or []:
        name = _clean_company_name(item.get('name'))
        provider_id = item.get('entid')
        if not name or not provider_id:
            continue
        merge_key = _normalize_company_name(name)
        entry = merged.setdefault(merge_key, {
            'name': name,
            'providers': ['riskbird'],
            'provider_ids': {},
        })
        entry['provider_ids']['riskbird'] = str(provider_id)
    items = list(merged.values())[:20]
    return {
        'total': len(merged),
        'items': items,
        'errors': errors,
        'next': '确认目标企业后，把对应 providers 与 provider_ids 传给 {} 生成待确认任务'.format(
            ACTION_COMPANY_QUERY),
    }


def call(name, arguments, context=None):
    """执行动作工具：只读查询直接返回，写操作生成待确认动作。"""
    if not isinstance(arguments, dict):
        raise ValueError('工具参数必须是对象')
    if name == LIST_POLICIES:
        result = _list_policies(arguments)
        if not result['items']:
            return '平台暂无可用扫描策略，可直接不填 policy_id 使用默认配置。'
        lines = ['可用扫描策略（共 {} 个）：'.format(result['total'])]
        lines.extend('- {}：{}'.format(item['policy_id'], item['name']) for item in result['items'])
        return '\n'.join(lines)
    if name == CHECK_COMPANY_PROVIDERS:
        return _check_company_providers(arguments)
    if name == SEARCH_COMPANY:
        return _search_company(arguments)
    if name not in write_keys():
        raise ValueError('不存在的动作工具：{}'.format(name))

    action_id, document = create_pending(name, arguments, context)
    return (
        '已生成待确认动作（ID：{}）：{}\n'
        '该动作尚未执行。请告知用户该动作正在等待人工确认；'
        '用户确认或取消后，平台会自动把执行结果通知你继续下一步，无需用户再次发消息。'
    ).format(action_id, document['summary'])
