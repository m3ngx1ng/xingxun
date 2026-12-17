"""智能体触发与编排：任务完成后按规则自动发起分析，并用发件箱保证幂等。

链路：扫描任务结束 → on_task_finished 生成发件箱条目（幂等键唯一）
→ Celery 独立任务 dispatch → 创建会话与运行 → 运行结束后按需推送摘要。

设计要点：
- 幂等：发件箱 _id 由「规则 + 任务 + 代次」组成，重复回调不会重复分析。
- 节流：同一规则对同一任务有最短间隔与最大次数。
- 可观测：发件箱保留状态、尝试次数与错误，运营页可直接查看。
"""
import re
import time

from bson import ObjectId
from bson.errors import InvalidId
from pymongo.errors import DuplicateKeyError

from app import utils
from app.agent import definitions, store
from app.utils.conn import conn_db

logger = utils.get_logger()

EVENT_TASK_DONE = 'task_done'
EVENTS = (EVENT_TASK_DONE,)
EVENT_LABELS = {EVENT_TASK_DONE: '扫描任务完成'}

TASK_TYPES = ('', 'domain', 'ip', 'fofa', 'github', 'risk')
TASK_TYPE_LABELS = {
    '': '全部任务',
    'domain': '域名任务',
    'ip': 'IP 任务',
    'fofa': 'FOFA 任务',
    'github': 'GitHub 任务',
    'risk': '风险巡航',
}
# Celery 动作到任务类型的映射，用于按类型过滤触发规则。
ACTION_TYPES = {
    'domain_task': 'domain',
    'domain_exec_task': 'domain',
    'ip_task': 'ip',
    'ip_exec_task': 'ip',
    'fofa_task': 'fofa',
    'github_task_task': 'github',
    'run_risk_cruising': 'risk',
}

STATUS_PENDING = 'pending'
STATUS_RUNNING = 'running'
STATUS_DONE = 'done'
STATUS_FAILED = 'failed'
STATUS_SKIPPED = 'skipped'

MAX_OUTBOX_PER_PAGE = 100
MAX_PROMPT = 2000
MAX_THROTTLE = 86400
MAX_RUNS_PER_TASK = 5
NAME_RE = re.compile(r'^[A-Za-z0-9_\-\u4e00-\u9fa5]{1,32}$')

DEFAULT_PROMPT = (
    '任务 {task_id}（{task_name}）已完成扫描。请汇总本次任务的关键结果：'
    '新发现的站点与端口、命中的漏洞与风险、需要优先复核的条目，'
    '并给出下一步处置建议。结论必须来自工具返回的数据。'
)


def now_text():
    return time.strftime('%Y-%m-%d %H:%M:%S')


def _triggers():
    return conn_db('agent_trigger')


def _outbox():
    return conn_db('agent_outbox')


def _object_id(value, label='ID'):
    try:
        return ObjectId(str(value))
    except (InvalidId, TypeError):
        raise ValueError('{}格式无效'.format(label))


def normalize(value, current=None):
    """校验触发规则；未提交字段沿用当前值。"""
    if not isinstance(value, dict):
        raise ValueError('触发规则必须是对象')
    merged = {}
    if isinstance(current, dict):
        merged.update(current)
    merged.update(value)

    name = str(merged.get('name') or '').strip()
    if not NAME_RE.match(name):
        raise ValueError('规则名称只能是 1 到 32 位中文、字母、数字、下划线或短横线')

    event = str(merged.get('event') or EVENT_TASK_DONE).strip()
    if event not in EVENTS:
        raise ValueError('触发事件只能是任务完成')

    task_types = merged.get('task_types') or []
    if not isinstance(task_types, list):
        raise ValueError('任务类型必须是数组')
    cleaned = []
    for item in task_types:
        text = str(item or '').strip()
        if text not in TASK_TYPES:
            raise ValueError('任务类型「{}」不受支持'.format(text))
        if text and text not in cleaned:
            cleaned.append(text)

    throttle = merged.get('throttle_seconds', 0)
    if type(throttle) is not int or not 0 <= throttle <= MAX_THROTTLE:
        raise ValueError('最短间隔必须是 0 到 {} 之间的整数秒'.format(MAX_THROTTLE))

    max_runs = merged.get('max_runs_per_task', 1)
    if type(max_runs) is not int or not 1 <= max_runs <= MAX_RUNS_PER_TASK:
        raise ValueError('同一任务最多触发次数必须是 1 到 {} 之间的整数'.format(MAX_RUNS_PER_TASK))

    prompt = str(merged.get('prompt_template') or '').strip() or DEFAULT_PROMPT
    if len(prompt) > MAX_PROMPT:
        raise ValueError('提示词模板不能超过 {} 字'.format(MAX_PROMPT))

    enabled = merged.get('enabled', True)
    if type(enabled) is not bool:
        raise ValueError('启用状态必须是布尔值')

    notify = merged.get('notify', True)
    if type(notify) is not bool:
        raise ValueError('推送开关必须是布尔值')

    return {
        'name': name,
        'event': event,
        'task_types': cleaned,
        'definition_id': str(merged.get('definition_id') or '').strip(),
        'prompt_template': prompt,
        'throttle_seconds': throttle,
        'max_runs_per_task': max_runs,
        'notify': notify,
        'enabled': enabled,
        'updated_at': now_text(),
    }


def serialize(item):
    return {
        'id': str(item['_id']),
        'name': item.get('name', ''),
        'event': item.get('event', EVENT_TASK_DONE),
        'task_types': item.get('task_types') or [],
        'definition_id': item.get('definition_id', ''),
        'prompt_template': item.get('prompt_template', ''),
        'throttle_seconds': int(item.get('throttle_seconds', 0)),
        'max_runs_per_task': int(item.get('max_runs_per_task', 1)),
        'notify': bool(item.get('notify', True)),
        'enabled': bool(item.get('enabled', True)),
        'last_run_at': item.get('last_run_at', ''),
        'created_at': item.get('created_at', ''),
        'updated_at': item.get('updated_at', ''),
        'created_by': item.get('created_by', ''),
    }


def list_triggers():
    return [serialize(item) for item in _triggers().find({}).sort('updated_at', -1)]


def save_trigger(value, acting=''):
    """新建或更新触发规则；名称唯一。"""
    if not isinstance(value, dict):
        raise ValueError('触发规则必须是对象')
    trigger_id = str(value.get('id') or '').strip()
    current = None
    if trigger_id:
        current = _triggers().find_one({'_id': _object_id(trigger_id, '规则ID')})
        if not current:
            raise ValueError('触发规则不存在')

    document = normalize(value, current)
    duplicate = _triggers().find_one({
        'name': document['name'],
        '_id': {'$ne': current['_id']} if current else {'$exists': True},
    })
    if duplicate:
        raise ValueError('已存在同名触发规则')

    if current:
        _triggers().update_one({'_id': current['_id']}, {'$set': document})
        return str(current['_id'])

    document.update({'created_at': now_text(), 'created_by': acting, 'last_run_at': ''})
    return str(_triggers().insert_one(document).inserted_id)


def delete_trigger(trigger_id):
    result = _triggers().delete_one({'_id': _object_id(trigger_id, '规则ID')})
    if not result.deleted_count:
        raise ValueError('触发规则不存在')
    return True


def _task_document(task_id):
    """读取任务摘要；任务不存在时返回空字典，由调用方决定是否继续。"""
    try:
        object_id = _object_id(task_id, '任务ID')
    except ValueError:
        return {}
    for collection in ('task', 'github_task', 'icp_task'):
        document = conn_db(collection).find_one({'_id': object_id}) or {}
        if document:
            document.setdefault('_source', collection)
            return document
    return {}


def _throttled(trigger, task_id):
    seconds = int(trigger.get('throttle_seconds') or 0)
    if not seconds:
        return False
    last = _outbox().find_one(
        {'trigger_id': str(trigger['_id'])},
        sort=[('created_at', -1)],
    )
    if not last:
        return False
    try:
        previous = time.mktime(time.strptime(last.get('created_at', ''), '%Y-%m-%d %H:%M:%S'))
    except (TypeError, ValueError):
        return False
    return time.time() - previous < seconds


def _enqueue(key):
    """投递发件箱条目；入队失败直接标记为失败，避免条目永远停在待处理。"""
    from app import celerytask
    try:
        celerytask.agent_trigger_task.delay(key)
    except Exception as exc:
        logger.exception('智能体触发入队失败：%s', key)
        _outbox().update_one({'_id': key}, {'$set': {
            'status': STATUS_FAILED,
            'error': '任务入队失败，请检查消息队列服务',
            'updated_at': now_text(),
            'attempts': 1,
        }})
        return False
    return True


def _create_outbox(trigger, task_id, task_type=''):
    """为一条规则生成发件箱条目；达到上限、节流或键重复时返回空字符串。"""
    if _throttled(trigger, task_id):
        return ''
    trigger_key = str(trigger['_id'])
    used = _outbox().count_documents({'trigger_id': trigger_key, 'ref_task_id': task_id})
    if used >= int(trigger.get('max_runs_per_task') or 1):
        return ''
    key = '{}:{}:{}'.format(trigger_key, task_id, used + 1)
    document = {
        '_id': key,
        'trigger_id': trigger_key,
        'definition_id': trigger.get('definition_id', ''),
        'event': EVENT_TASK_DONE,
        'ref_task_id': task_id,
        'task_type': task_type,
        'status': STATUS_PENDING,
        'run_id': '',
        'conversation_id': '',
        'attempts': 0,
        'error': '',
        'created_at': now_text(),
        'updated_at': now_text(),
    }
    try:
        _outbox().insert_one(document)
    except DuplicateKeyError:
        return ''
    _triggers().update_one({'_id': trigger['_id']}, {'$set': {'last_run_at': now_text()}})
    return key


def run_now(trigger_id, task_id):
    """手动触发一次：同样经过节流与次数校验，返回新建条目键列表。"""
    trigger = _triggers().find_one({'_id': _object_id(trigger_id, '规则ID')})
    if not trigger:
        raise ValueError('触发规则不存在')
    task_id = str(task_id or '').strip()
    if not task_id:
        raise ValueError('请提供任务ID')
    key = _create_outbox(trigger, task_id, '')
    if not key:
        return []
    _enqueue(key)
    return [key]


def on_task_finished(task_id, action=''):
    """任务完成钩子：按规则生成发件箱条目并投递，返回新建的条目键。"""
    task_id = str(task_id or '').strip()
    if not task_id:
        return []

    task_type = ACTION_TYPES.get(str(action or ''), '')
    triggers = list(_triggers().find({'enabled': True, 'event': EVENT_TASK_DONE}))
    if not triggers:
        return []

    task = _task_document(task_id)
    if task and str(task.get('status') or '') not in ('done', 'error'):
        # 01：只有真正结束的任务才触发，避免中途重试造成多次分析。
        return []

    created = []
    for trigger in triggers:
        types = trigger.get('task_types') or []
        if types and (not task_type or task_type not in types):
            continue
        key = _create_outbox(trigger, task_id, task_type)
        if key:
            created.append(key)

    for key in created:
        _enqueue(key)
    if created:
        logger.info('任务 %s 生成 %s 条智能体触发', task_id, len(created))
    return created


def _render_prompt(trigger, task_id, task):
    template = str(trigger.get('prompt_template') or DEFAULT_PROMPT)
    try:
        return template.format(
            task_id=task_id,
            task_name=str(task.get('name') or task.get('keyword') or '-'),
            target=str(task.get('target') or task.get('domain') or '-'),
        )
    except (KeyError, IndexError, ValueError):
        # 02：用户模板写错花括号时退回原样文本，不阻断触发。
        return template


def dispatch(key):
    """执行一条发件箱记录：创建会话与运行，并把运行交给智能体队列。"""
    document = _outbox().find_one({'_id': str(key)})
    if not document:
        return False
    if document.get('status') in (STATUS_DONE, STATUS_RUNNING):
        return False

    trigger = _triggers().find_one({'_id': _object_id(document.get('trigger_id'), '规则ID')})
    if not trigger or not trigger.get('enabled'):
        _outbox().update_one({'_id': document['_id']}, {'$set': {
            'status': STATUS_SKIPPED, 'error': '触发规则已停用', 'updated_at': now_text(),
        }})
        return False

    _outbox().update_one({'_id': document['_id']}, {
        '$set': {'status': STATUS_RUNNING, 'updated_at': now_text()},
        '$inc': {'attempts': 1},
    })

    task_id = document.get('ref_task_id', '')
    task = _task_document(task_id)
    prompt = _render_prompt(trigger, task_id, task)

    try:
        snapshot = None
        version_id = ''
        version_no = 0
        definition_id = str(trigger.get('definition_id') or '').strip()
        if definition_id:
            resolved = definitions.snapshot_for(definition_id)
            snapshot = resolved['snapshot']
            version_id = resolved['version_id']
            version_no = resolved['version_no']

        title = '{}：任务 {}'.format(trigger.get('name', '自动分析'), task_id)
        conversation_id = store.create_conversation(title)
        run_id = store.create_run(
            conversation_id, prompt, definition_id=definition_id,
            version_id=version_id, version_no=version_no, config_snapshot=snapshot,
            notify=bool(trigger.get('notify', True)), outbox_id=str(document['_id']),
        )
        store.add_message(conversation_id, run_id, 'user', prompt)

        from app import celerytask
        celerytask.agent_run_task.delay(run_id)
    except Exception as exc:
        logger.exception('智能体触发执行失败：%s', key)
        _outbox().update_one({'_id': document['_id']}, {'$set': {
            'status': STATUS_FAILED,
            'error': str(exc)[:300],
            'updated_at': now_text(),
        }})
        return False

    _outbox().update_one({'_id': document['_id']}, {'$set': {
        'status': STATUS_DONE,
        'run_id': run_id,
        'conversation_id': conversation_id,
        'error': '',
        'updated_at': now_text(),
    }})
    return True


def list_outbox(limit=50):
    limit = min(max(int(limit or 50), 1), MAX_OUTBOX_PER_PAGE)
    cursor = _outbox().find({}).sort('created_at', -1).limit(limit)
    return [{
        'id': str(item['_id']),
        'trigger_id': item.get('trigger_id', ''),
        'definition_id': item.get('definition_id', ''),
        'ref_task_id': item.get('ref_task_id', ''),
        'task_type': item.get('task_type', ''),
        'status': item.get('status', ''),
        'run_id': item.get('run_id', ''),
        'conversation_id': item.get('conversation_id', ''),
        'attempts': int(item.get('attempts', 0)),
        'error': item.get('error', ''),
        'created_at': item.get('created_at', ''),
    } for item in cursor]


def notify_run(run_record):
    """运行结束后推送摘要；只在触发规则开启推送时执行。"""
    if not isinstance(run_record, dict) or not run_record.get('notify'):
        return
    status = run_record.get('status', '')
    label = {'done': '已完成', 'error': '失败', 'stopped': '已停止'}.get(status, status)
    title = '智能体自动分析{}'.format(label)
    name = str((run_record.get('config_snapshot') or {}).get('name') or '').strip()
    if name:
        title = '{}：{}'.format(name, title)
    content = str(run_record.get('output') or run_record.get('error') or '无输出')[:1500]
    try:
        utils.unified_push('task_complete', title, content)
    except Exception:
        logger.exception('智能体结果推送失败：%s', run_record.get('_id'))
