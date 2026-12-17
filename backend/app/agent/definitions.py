"""智能体定义与不可变版本：把提示词、技能、能力、上限固化成可发布的快照。

运行时按快照执行，定义后续再被编辑也不会改变已发布版本的语义；
每次运行会把快照整份写入运行记录，便于复盘与追溯。
"""
import re
import time

from app.agent import config as agent_config
from app.agent import store
from app.utils.conn import conn_db

STATUS_DRAFT = 'draft'
STATUS_PUBLISHED = 'published'

NAME_RE = re.compile(r'^[A-Za-z0-9_\-\u4e00-\u9fa5]{1,32}$')
SKILL_NAME_RE = re.compile(r'^[a-z0-9-]{1,64}$')
MODEL_RE = re.compile(r'^[A-Za-z0-9._:\-/]*$')
CAPABILITY_RE = re.compile(r'^[A-Za-z0-9_.\-:]{1,80}$')
MAX_NAME_ITEMS = 50

# 01：没有指定定义时的默认快照，等价于「平台内置只读智能体」。
# 三个清单为 None 表示「平台内全部启用项」，与历史行为保持一致；
# 定义中的空数组表示显式不启用该项。
DEFAULT_SNAPSHOT = {
    'name': '内置只读智能体',
    'system_prompt': '',
    'prompt_mode': '',
    'skills': None,
    'capabilities': None,
    'mcp_servers': None,
    'model': '',
    'temperature': None,
}

DRAFT_DEFAULTS = {
    'system_prompt': '',
    'prompt_mode': '',
    'skills': [],
    'capabilities': [],
    'mcp_servers': [],
    'model': '',
    'temperature': None,
}


def now_text():
    return time.strftime('%Y-%m-%d %H:%M:%S')


def _definitions():
    return conn_db('agent_definition')


def _versions():
    return conn_db('agent_version')


def _name_list(value, label, pattern=None, limit=MAX_NAME_ITEMS):
    """把前端传来的名称数组收敛成去重列表，并逐个校验格式。"""
    if value is None:
        return []
    if not isinstance(value, list):
        raise ValueError('{}必须是数组'.format(label))
    result = []
    for item in value:
        text = str(item or '').strip()
        if not text:
            continue
        if pattern and not pattern.match(text):
            raise ValueError('{}「{}」格式无效'.format(label, text))
        if text not in result:
            result.append(text)
    if len(result) > limit:
        raise ValueError('{}最多 {} 项'.format(label, limit))
    return result


def normalize_draft(value, current=None):
    """校验并整理定义草稿；未提交的字段沿用当前值。"""
    if not isinstance(value, dict):
        raise ValueError('定义内容必须是对象')
    merged = dict(DRAFT_DEFAULTS)
    if isinstance(current, dict):
        merged.update({key: current.get(key, item) for key, item in DRAFT_DEFAULTS.items()})
    merged.update({key: value[key] for key in DRAFT_DEFAULTS if key in value})

    prompt = merged['system_prompt']
    if not isinstance(prompt, str):
        raise ValueError('系统提示词必须是字符串')
    prompt = prompt.strip()
    if len(prompt) > agent_config.MAX_SYSTEM_PROMPT:
        raise ValueError('系统提示词不能超过 {} 字'.format(agent_config.MAX_SYSTEM_PROMPT))

    model = merged['model']
    if not isinstance(model, str):
        raise ValueError('模型名称必须是字符串')
    model = model.strip()
    if model and (len(model) > 200 or not MODEL_RE.match(model)):
        raise ValueError('模型名称只能包含字母、数字与 . _ : - /')

    temperature = merged['temperature']
    if temperature is None or temperature == '':
        temperature = None
    else:
        if type(temperature) not in (int, float) or not 0 <= temperature <= 2:
            raise ValueError('温度必须是 0 到 2 之间的数字')
        temperature = float(temperature)

    prompt_mode = str(merged.get('prompt_mode') or '').strip()
    if prompt_mode and prompt_mode not in ('standard', 'hack'):
        raise ValueError('内置提示词只能是标准分析或渗透测试，留空表示跟随全局设置')

    return {
        'system_prompt': prompt,
        'prompt_mode': prompt_mode,
        'skills': _name_list(merged['skills'], '技能名称', SKILL_NAME_RE),
        'capabilities': _name_list(merged['capabilities'], '能力名称', CAPABILITY_RE, 120),
        'mcp_servers': _name_list(merged['mcp_servers'], '外部工具名称', CAPABILITY_RE, 20),
        'model': model,
        'temperature': temperature,
    }


def serialize(item):
    draft = item.get('draft') or {}
    return {
        'id': str(item['_id']),
        'name': item.get('name', ''),
        'description': item.get('description', ''),
        'status': item.get('status', STATUS_DRAFT),
        'published_version': int(item.get('published_version', 0)),
        'draft': {key: draft.get(key, DRAFT_DEFAULTS[key]) for key in DRAFT_DEFAULTS},
        'created_at': item.get('created_at', ''),
        'updated_at': item.get('updated_at', ''),
        'created_by': item.get('created_by', ''),
    }


def list_definitions():
    cursor = _definitions().find({}).sort('updated_at', -1)
    return [serialize(item) for item in cursor]


def get_definition(definition_id):
    document = _definitions().find_one({'_id': store.to_object_id(definition_id, '定义ID')})
    if not document:
        raise ValueError('智能体定义不存在')
    return document


def save_definition(value, acting=''):
    """新建或按 id 更新定义草稿；名称唯一。"""
    if not isinstance(value, dict):
        raise ValueError('定义内容必须是对象')
    definition_id = str(value.get('id') or '').strip()
    current = None
    if definition_id:
        current = get_definition(definition_id)

    name = str(value.get('name') or '').strip()
    if not name and current:
        name = current.get('name', '')
    if not NAME_RE.match(name):
        raise ValueError('名称只能是 1 到 32 位中文、字母、数字、下划线或短横线')

    description = str(value.get('description') or '').strip()
    if len(description) > 300:
        raise ValueError('描述不能超过 300 字')

    duplicate = _definitions().find_one({
        'name': name,
        '_id': {'$ne': current['_id']} if current else {'$exists': True},
    })
    if duplicate:
        raise ValueError('已存在同名智能体定义')

    draft = normalize_draft(value.get('draft') if isinstance(value.get('draft'), dict) else value,
                            (current or {}).get('draft'))
    fields = {
        'name': name,
        'description': description,
        'draft': draft,
        'updated_at': now_text(),
    }
    if current:
        _definitions().update_one({'_id': current['_id']}, {'$set': fields})
        return str(current['_id'])

    fields.update({
        'status': STATUS_DRAFT,
        'published_version': 0,
        'created_at': now_text(),
        'created_by': acting,
    })
    return str(_definitions().insert_one(fields).inserted_id)


def publish(definition_id, note='', acting=''):
    """把当前草稿固化为新版本；版本内容不可修改。"""
    document = get_definition(definition_id)
    draft = document.get('draft') or {}
    version_no = int(document.get('published_version', 0)) + 1
    snapshot = {
        'name': document.get('name', ''),
        'system_prompt': draft.get('system_prompt', ''),
        'prompt_mode': draft.get('prompt_mode', ''),
        'skills': list(draft.get('skills') or []),
        'capabilities': list(draft.get('capabilities') or []),
        'mcp_servers': list(draft.get('mcp_servers') or []),
        'model': draft.get('model', ''),
        'temperature': draft.get('temperature'),
    }
    version_id = _versions().insert_one({
        'definition_id': str(document['_id']),
        'version_no': version_no,
        'snapshot': snapshot,
        'note': str(note or '').strip()[:300],
        'published_at': now_text(),
        'published_by': acting,
    }).inserted_id
    _definitions().update_one({'_id': document['_id']}, {'$set': {
        'status': STATUS_PUBLISHED,
        'published_version': version_no,
        'updated_at': now_text(),
    }})
    return {'version_id': str(version_id), 'version_no': version_no}


def list_versions(definition_id):
    document = get_definition(definition_id)
    cursor = _versions().find({'definition_id': str(document['_id'])}).sort('version_no', -1)
    return [{
        'id': str(item['_id']),
        'version_no': int(item.get('version_no', 0)),
        'note': item.get('note', ''),
        'published_at': item.get('published_at', ''),
        'published_by': item.get('published_by', ''),
        'snapshot': item.get('snapshot') or {},
    } for item in cursor]


def delete_definition(definition_id):
    document = get_definition(definition_id)
    _versions().delete_many({'definition_id': str(document['_id'])})
    _definitions().delete_one({'_id': document['_id']})
    return True


def snapshot_for(definition_id, version_no=None):
    """取运行时快照：指定版本取历史版本，否则取最新发布版本，未发布时用草稿。"""
    document = get_definition(definition_id)
    definition_key = str(document['_id'])
    query = {'definition_id': definition_key}
    if version_no:
        query['version_no'] = int(version_no)
    else:
        query['version_no'] = int(document.get('published_version', 0))
    if query['version_no'] <= 0:
        draft = normalize_draft(document.get('draft') or {})
        return {
            'snapshot': dict(DEFAULT_SNAPSHOT, **draft, name=document.get('name', '')),
            'version_id': '',
            'version_no': 0,
            'status': STATUS_DRAFT,
        }

    version = _versions().find_one(query)
    if not version:
        raise ValueError('指定的智能体版本不存在')
    snapshot = dict(DEFAULT_SNAPSHOT)
    snapshot.update(version.get('snapshot') or {})
    return {
        'snapshot': snapshot,
        'version_id': str(version['_id']),
        'version_no': int(version.get('version_no', 0)),
        'status': STATUS_PUBLISHED,
    }


def mcp_scope(snapshot):
    """外部 MCP 服务范围：None 表示全部启用服务。

    定义里选择「外部 MCP 工具」能力组时，等价于放开全部已配置服务。
    """
    servers = (snapshot or {}).get('mcp_servers')
    if servers is None:
        return None
    for item in servers:
        if str(item or '').strip().startswith('group:'):
            return None
    return servers


def merge_config(base, snapshot):
    """把快照中的模型参数叠加到全局配置上；未设置的项沿用全局值。"""
    config = dict(base)
    snapshot = snapshot or {}
    model = str(snapshot.get('model') or '').strip()
    if model:
        config['model'] = model
    temperature = snapshot.get('temperature')
    if type(temperature) in (int, float):
        config['temperature'] = float(temperature)
    # 02：只有定义里带有提示词字段时才覆盖全局提示词；未指定定义的运行沿用全局设置。
    if 'system_prompt' in snapshot:
        config['system_prompt'] = str(snapshot.get('system_prompt') or '').strip()
    # 03：定义未指定模板时沿用全局 prompt_mode。
    if str(snapshot.get('prompt_mode') or '').strip():
        config['prompt_mode'] = str(snapshot['prompt_mode']).strip()
    return config
