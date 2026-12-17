"""智能体会话、运行与事件流的 Mongo 存取。"""
import time

from bson import ObjectId
from bson.errors import InvalidId
from pymongo import ReturnDocument

from app.utils.conn import conn_db

RUN_PENDING = 'pending'
RUN_RUNNING = 'running'
RUN_DONE = 'done'
RUN_ERROR = 'error'
RUN_STOPPED = 'stopped'
TERMINAL_STATUSES = (RUN_DONE, RUN_ERROR, RUN_STOPPED)


def now_text():
    return time.strftime('%Y-%m-%d %H:%M:%S')


def to_object_id(value, label='ID'):
    """把前端传来的字符串转成 ObjectId，格式错误时给出可读提示。"""
    try:
        return ObjectId(str(value))
    except (InvalidId, TypeError):
        raise ValueError('{}格式无效'.format(label))


def _collection(name):
    return conn_db(name)


def create_conversation(title='新会话'):
    document = {
        'title': title or '新会话',
        'created_at': now_text(),
        'updated_at': now_text(),
    }
    return str(_collection('agent_conversation').insert_one(document).inserted_id)


def get_conversation(conversation_id):
    document = _collection('agent_conversation').find_one(
        {'_id': to_object_id(conversation_id, '会话ID')}
    )
    if not document:
        raise ValueError('会话不存在')
    return document


def list_conversations(limit=50):
    cursor = _collection('agent_conversation').find({}).sort('updated_at', -1).limit(limit)
    return [{
        'id': str(item['_id']),
        'title': item.get('title', ''),
        'updated_at': item.get('updated_at', ''),
    } for item in cursor]


def delete_conversation(conversation_id):
    """删除会话及其消息、运行、事件与工作空间文件，返回清理统计。"""
    object_id = to_object_id(conversation_id, '会话ID')
    key = str(object_id)
    document = _collection('agent_conversation').find_one({'_id': object_id})
    if not document:
        raise ValueError('会话不存在')
    run_ids = [str(item['_id']) for item in _collection('agent_run').find(
        {'conversation_id': key}, {'_id': 1})]
    events = 0
    if run_ids:
        events = _collection('agent_event').delete_many(
            {'run_id': {'$in': run_ids}}).deleted_count
    runs = _collection('agent_run').delete_many({'conversation_id': key}).deleted_count
    messages = _collection('agent_message').delete_many(
        {'conversation_id': key}).deleted_count
    # 会话删除后，未确认的动作也随之失效，避免留下无法解释的待办。
    _collection('agent_action').delete_many({'conversation_id': key})
    _collection('agent_conversation').delete_one({'_id': object_id})

    from app.agent import workspace
    workspace.delete_conversation(key)
    return {'runs': runs, 'messages': messages, 'events': events}


def touch_conversation(conversation_id, title=None):
    """更新会话时间；首次提问时用问题前 30 字作为标题。"""
    update = {'updated_at': now_text()}
    if title:
        update['title'] = title[:30]
    _collection('agent_conversation').update_one(
        {'_id': to_object_id(conversation_id, '会话ID')}, {'$set': update}
    )


def add_message(conversation_id, run_id, role, content):
    _collection('agent_message').insert_one({
        'conversation_id': conversation_id,
        'run_id': run_id,
        'role': role,
        'content': content,
        'created_at': now_text(),
    })


def list_messages(conversation_id, limit=200):
    cursor = _collection('agent_message').find(
        {'conversation_id': conversation_id}
    ).sort('_id', 1).limit(limit)
    return [{
        'id': str(item['_id']),
        'run_id': item.get('run_id', ''),
        'role': item.get('role', ''),
        'content': item.get('content', ''),
        'created_at': item.get('created_at', ''),
    } for item in cursor]


def recent_history(conversation_id, exclude_run_id, max_chars=8000, after_id=''):
    """从最新消息向前取，累计到字符预算为止；返回 (入选消息, 被丢弃的更早消息)。

    after_id 之前（含）的消息已被压缩进会话摘要，不再重复进入上下文；
    两个列表都按时间正序返回，被丢弃部分供上层生成滚动摘要。
    """
    query = {
        'conversation_id': conversation_id,
        'run_id': {'$ne': exclude_run_id},
        'role': {'$in': ['user', 'assistant']},
    }
    if after_id:
        query['_id'] = {'$gt': to_object_id(after_id, '消息ID')}
    cursor = _collection('agent_message').find(query).sort('_id', -1).limit(500)
    kept = []
    dropped = []
    total = 0
    overflow = False
    for item in cursor:
        content = str(item.get('content') or '')
        if not content:
            continue
        entry = {'id': str(item['_id']), 'role': item.get('role'), 'content': content}
        if not overflow and (not kept or total + len(content) <= max_chars):
            kept.append(entry)
            total += len(content)
        else:
            overflow = True
            dropped.append(entry)
    kept.reverse()
    dropped.reverse()
    return kept, dropped


def update_conversation_summary(conversation_id, summary, before_id):
    """保存滚动摘要及已覆盖到的最后一条消息 ID，供下轮增量压缩。"""
    _collection('agent_conversation').update_one(
        {'_id': to_object_id(conversation_id, '会话ID')},
        {'$set': {'summary': summary, 'summary_before': before_id}},
    )


def create_run(conversation_id, input_text, forced_skill='', definition_id='',
               version_id='', version_no=0, config_snapshot=None,
               notify=False, outbox_id='', continuation=False):
    """新建一次运行；定义快照随运行记录落库，后续改定义不影响已提交的运行。"""
    document = {
        'conversation_id': conversation_id,
        'status': RUN_PENDING,
        'input': input_text,
        'forced_skill': forced_skill or '',
        'output': '',
        'error': '',
        'usage': {},
        'tool_calls': 0,
        'seq': 0,
        'stop_requested': False,
        'created_at': now_text(),
        'started_at': '',
        'ended_at': '',
    }
    if continuation:
        document['is_continuation'] = True
    if definition_id:
        document.update({
            'definition_id': str(definition_id),
            'version_id': str(version_id or ''),
            'version_no': int(version_no or 0),
            'config_snapshot': config_snapshot or {},
        })
    if notify or outbox_id:
        # 04：自动触发产生的运行需要回写来源并决定是否推送结果。
        document['notify'] = bool(notify)
        document['outbox_id'] = str(outbox_id or '')
    return str(_collection('agent_run').insert_one(document).inserted_id)


def get_run(run_id):
    document = _collection('agent_run').find_one({'_id': to_object_id(run_id, '运行ID')})
    if not document:
        raise ValueError('运行记录不存在')
    return document


def update_run(run_id, **fields):
    _collection('agent_run').update_one(
        {'_id': to_object_id(run_id, '运行ID')}, {'$set': fields}
    )


def finish_run(run_id, status, output=None, error='', usage=None):
    fields = {
        'status': status,
        'ended_at': now_text(),
        'error': error or '',
    }
    if output is not None:
        fields['output'] = output
    if usage:
        fields['usage'] = usage
    update_run(run_id, **fields)


def request_stop(run_id):
    """停止请求只打标记，由执行循环在轮次之间安全退出。"""
    document = get_run(run_id)
    if document.get('status') in TERMINAL_STATUSES:
        return False
    update_run(run_id, stop_requested=True)
    if document.get('status') == RUN_PENDING:
        finish_run(run_id, RUN_STOPPED, error='')
    return True


def is_stop_requested(run_id):
    document = _collection('agent_run').find_one(
        {'_id': to_object_id(run_id, '运行ID')}, {'stop_requested': 1}
    ) or {}
    return bool(document.get('stop_requested'))


def interrupt_active_runs(conversation_id, reason=''):
    """有新的用户消息插队时，立即终止同会话里尚未结束的运行。"""
    cursor = list(_collection('agent_run').find({
        'conversation_id': conversation_id,
        'status': {'$in': [RUN_PENDING, RUN_RUNNING]},
    }, {'_id': 1, 'status': 1}))
    interrupted = []
    for item in cursor:
        run_id = str(item['_id'])
        interrupted.append(run_id)
        if item.get('status') == RUN_PENDING:
            _collection('agent_run').update_one(
                {'_id': item['_id']},
                {'$set': {
                    'superseded': True,
                    'status': RUN_STOPPED,
                    'error': reason,
                    'ended_at': now_text(),
                }},
            )
        else:
            _collection('agent_run').update_one(
                {'_id': item['_id']},
                {'$set': {
                    'superseded': True,
                    'stop_requested': True,
                    'error': reason,
                }},
            )
    return interrupted


def add_event(run_id, event_type, payload=None):
    """事件序号用运行记录上的原子自增，保证前端增量拉取不乱序。"""
    document = _collection('agent_run').find_one_and_update(
        {'_id': to_object_id(run_id, '运行ID')},
        {'$inc': {'seq': 1}},
        return_document=ReturnDocument.AFTER,
        projection={'seq': 1},
    )
    seq = int((document or {}).get('seq', 0))
    _collection('agent_event').insert_one({
        'run_id': run_id,
        'seq': seq,
        'type': event_type,
        'payload': payload or {},
        'created_at': now_text(),
    })
    return seq


def list_events(run_id, after_seq=0, limit=200):
    cursor = _collection('agent_event').find({
        'run_id': run_id,
        'seq': {'$gt': int(after_seq or 0)},
    }).sort('seq', 1).limit(limit)
    return [{
        'seq': item.get('seq', 0),
        'type': item.get('type', ''),
        'payload': item.get('payload') or {},
        'created_at': item.get('created_at', ''),
    } for item in cursor]
