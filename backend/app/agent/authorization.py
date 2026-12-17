"""授权记录：登记可测范围、时间窗与审批状态，所有受控探测都必须先过这里。

状态机：待审批 → 生效 →（撤销 / 到期）。
记录一旦生效就带不可变快照，后续修改会生成新的审批痕迹，
便于回答「当时是按什么范围授权的」。
"""
import time

from app.agent import scope, store
from app.utils.conn import conn_db

STATUS_PENDING = 'pending'
STATUS_ACTIVE = 'active'
STATUS_REVOKED = 'revoked'
STATUS_EXPIRED = 'expired'
STATUSES = (STATUS_PENDING, STATUS_ACTIVE, STATUS_REVOKED, STATUS_EXPIRED)
STATUS_LABELS = {
    STATUS_PENDING: '待审批',
    STATUS_ACTIVE: '生效中',
    STATUS_REVOKED: '已撤销',
    STATUS_EXPIRED: '已到期',
}

TIME_FMT = '%Y-%m-%d %H:%M:%S'
MAX_REQUESTS_LIMIT = 100000
MAX_NAME = 64
MAX_NOTE = 500

# 授权模式：manual 只放行登记并审批过的范围；full 为「全授权（Hack 模式）」，
# 适合演练或用户明确要求放开时使用，所有目标都不再做范围校验。
MODE_MANUAL = 'manual'
MODE_FULL = 'full'
MODES = (MODE_MANUAL, MODE_FULL)
MODE_LABELS = {
    MODE_MANUAL: '按授权范围',
    MODE_FULL: '全授权（Hack 模式）',
}
FULL_SCOPE = {
    'name': '全授权模式',
    'full': True,
    'targets': {},
    'capabilities': [],
    'max_requests': 0,
    'used_requests': 0,
}


def now_text():
    return time.strftime(TIME_FMT)


def _collection():
    return conn_db('authorization_record')


def _settings():
    return conn_db('agent_setting')


def mode():
    """当前授权模式，缺省为按范围。"""
    document = _settings().find_one({'_id': 'authorization'}) or {}
    value = str(document.get('mode') or MODE_MANUAL)
    return value if value in MODES else MODE_MANUAL


def is_full_mode():
    return mode() == MODE_FULL


def set_mode(value, acting=''):
    """切换授权模式；全授权模式下所有目标不再校验范围。"""
    text = str(value or '').strip()
    if text not in MODES:
        raise ValueError('授权模式只能是 manual 或 full')
    _settings().update_one({'_id': 'authorization'}, {'$set': {
        'mode': text,
        'updated_by': acting,
        'updated_at': now_text(),
    }}, upsert=True)
    return {'mode': text, 'label': MODE_LABELS[text]}


def _parse_time(value, label, required=False):
    text = str(value or '').strip()
    if not text:
        if required:
            raise ValueError('{}不能为空'.format(label))
        return ''
    try:
        time.strptime(text, TIME_FMT)
    except ValueError:
        raise ValueError('{}格式必须是 YYYY-MM-DD HH:MM:SS'.format(label))
    return text


def normalize(value, current=None):
    """校验授权内容；目标统一走范围策略引擎规范化。"""
    if not isinstance(value, dict):
        raise ValueError('授权内容必须是对象')
    merged = {}
    if isinstance(current, dict):
        merged.update(current)
    merged.update(value)

    name = str(merged.get('name') or '').strip()
    if not name or len(name) > MAX_NAME:
        raise ValueError('授权名称必填且不超过 {} 字'.format(MAX_NAME))

    targets = scope.normalize_targets(merged.get('targets') or {})

    window_start = _parse_time(merged.get('window_start'), '生效时间')
    window_end = _parse_time(merged.get('window_end'), '失效时间', required=True)
    if window_start and window_start >= window_end:
        raise ValueError('失效时间必须晚于生效时间')

    capabilities = merged.get('capabilities') or []
    if not isinstance(capabilities, list):
        raise ValueError('可用能力必须是数组')
    capabilities = [str(item).strip() for item in capabilities if str(item).strip()]

    max_requests = merged.get('max_requests', 0)
    if type(max_requests) is not int or not 0 <= max_requests <= MAX_REQUESTS_LIMIT:
        raise ValueError('请求上限必须是 0 到 {} 之间的整数，0 表示不限'.format(MAX_REQUESTS_LIMIT))

    note = str(merged.get('note') or '').strip()
    if len(note) > MAX_NOTE:
        raise ValueError('备注不能超过 {} 字'.format(MAX_NOTE))

    return {
        'name': name,
        'requester': str(merged.get('requester') or '').strip(),
        'targets': targets,
        'window_start': window_start,
        'window_end': window_end,
        'capabilities': capabilities,
        'max_requests': max_requests,
        'note': note,
        'updated_at': now_text(),
    }


def serialize(item):
    return {
        'id': str(item['_id']),
        'name': item.get('name', ''),
        'requester': item.get('requester', ''),
        'approved_by': item.get('approved_by', ''),
        'status': item.get('status', STATUS_PENDING),
        'status_label': STATUS_LABELS.get(item.get('status'), item.get('status', '')),
        'targets': item.get('targets') or {},
        'window_start': item.get('window_start', ''),
        'window_end': item.get('window_end', ''),
        'capabilities': item.get('capabilities') or [],
        'max_requests': int(item.get('max_requests', 0)),
        'used_requests': int(item.get('used_requests', 0)),
        'note': item.get('note', ''),
        'created_at': item.get('created_at', ''),
        'updated_at': item.get('updated_at', ''),
        'approved_at': item.get('approved_at', ''),
        'revoked_at': item.get('revoked_at', ''),
        'revoked_reason': item.get('revoked_reason', ''),
        'snapshot': item.get('snapshot') or {},
    }


def list_records():
    cursor = _collection().find({}).sort('created_at', -1)
    return [serialize(item) for item in cursor]


def get_record(record_id):
    document = _collection().find_one({'_id': store.to_object_id(record_id, '授权ID')})
    if not document:
        raise ValueError('授权记录不存在')
    return document


def create(value, acting=''):
    document = normalize(value)
    document.update({
        'status': STATUS_PENDING,
        'approved_by': '',
        'approved_at': '',
        'revoked_at': '',
        'revoked_reason': '',
        'used_requests': 0,
        'created_at': now_text(),
        'created_by': acting,
        'snapshot': {},
    })
    if not document['requester']:
        document['requester'] = acting
    inserted = _collection().insert_one(document).inserted_id
    return str(inserted)


def approve(record_id, acting=''):
    """审批通过并固化范围快照；已撤销的记录不能再次生效。"""
    document = get_record(record_id)
    if document.get('status') == STATUS_REVOKED:
        raise ValueError('已撤销的授权不能再审批，请新建记录')
    if document.get('status') == STATUS_ACTIVE:
        return serialize(document)
    _collection().update_one({'_id': document['_id']}, {'$set': {
        'status': STATUS_ACTIVE,
        'approved_by': acting,
        'approved_at': now_text(),
        'updated_at': now_text(),
        'snapshot': {
            'targets': document.get('targets') or {},
            'window_start': document.get('window_start', ''),
            'window_end': document.get('window_end', ''),
            'capabilities': document.get('capabilities') or [],
            'max_requests': int(document.get('max_requests', 0)),
        },
    }})
    document.update({'status': STATUS_ACTIVE, 'approved_by': acting})
    return serialize(document)


def revoke(record_id, reason='', acting=''):
    document = get_record(record_id)
    if document.get('status') == STATUS_REVOKED:
        return serialize(document)
    text = str(reason or '').strip()
    if len(text) > MAX_NOTE:
        raise ValueError('撤销原因不能超过 {} 字'.format(MAX_NOTE))
    _collection().update_one({'_id': document['_id']}, {'$set': {
        'status': STATUS_REVOKED,
        'revoked_at': now_text(),
        'revoked_reason': text,
        'revoked_by': acting,
        'updated_at': now_text(),
    }})
    document.update({'status': STATUS_REVOKED, 'revoked_at': now_text(), 'revoked_reason': text})
    return serialize(document)


def delete_record(record_id):
    document = get_record(record_id)
    if document.get('status') == STATUS_ACTIVE:
        raise ValueError('生效中的授权不能删除，请先撤销')
    _collection().delete_one({'_id': document['_id']})
    return True


def _in_window(document, moment=None):
    moment = moment or now_text()
    start = document.get('window_start') or ''
    end = document.get('window_end') or ''
    if start and moment < start:
        return False
    if end and moment > end:
        return False
    return True


def active_records(moment=None):
    """当前生效且仍在时间窗内的授权。"""
    moment = moment or now_text()
    return [item for item in _collection().find({'status': STATUS_ACTIVE})
            if _in_window(item, moment)]


def has_active_scope():
    return bool(active_records())


def check_target(target, capability=''):
    """校验目标是否被授权覆盖；全授权模式下直接放行。"""
    host = scope.host_of(target)
    if not host:
        raise ValueError('目标为空，无法校验授权范围')
    # 01：全授权模式下不再匹配具体记录，只要求目标可解析。
    if is_full_mode():
        return dict(FULL_SCOPE)
    for document in active_records():
        allowed = document.get('capabilities') or []
        if allowed and capability and capability not in allowed:
            continue
        if scope.match(host, document.get('targets') or {}):
            return document
    raise ValueError('目标 {} 没有生效中的授权范围，请先在授权管理中登记并审批，或开启全授权模式'.format(host))


def assert_target(target, capability=''):
    """按平台策略校验目标。

    全授权模式直接放行；开启了「要求授权」时目标必须命中生效范围；
    未开启时不校验，保持开箱即用的扫描能力。
    """
    if is_full_mode():
        return dict(FULL_SCOPE)
    from app.agent import config as agent_config
    if not agent_config.load().get('require_authorization'):
        return None
    return check_target(target, capability)


def consume(document):
    """占用一次请求额度；全授权模式与不限次数的记录不计额度。"""
    if not document or document.get('full'):
        return
    max_requests = int(document.get('max_requests') or 0)
    used = int(document.get('used_requests') or 0)
    if max_requests and used >= max_requests:
        raise ValueError('授权「{}」的请求次数已达上限 {}'.format(
            document.get('name', ''), max_requests))
    _collection().update_one({'_id': document['_id']}, {
        '$inc': {'used_requests': 1},
        '$set': {'last_used_at': now_text()},
    })
