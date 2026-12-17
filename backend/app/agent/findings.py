"""智能体发现：去重入库与人工复核状态机。

智能体在分析过程中通过 record_finding 工具写入发现，平台按
「目标 + 类别 + 标题」生成去重键，同一问题重复出现只累加次数，
人工复核后状态才推进，避免把模型结论直接当成定论。
"""
import hashlib
import re
import time

from app.agent import store
from app.utils.conn import conn_db

STATUS_NEW = 'new'
STATUS_PENDING = 'pending_review'
STATUS_CONFIRMED = 'confirmed'
STATUS_REJECTED = 'rejected'
STATUS_DUPLICATE = 'duplicate'
STATUS_UNVERIFIABLE = 'unverifiable'

STATUSES = (
    STATUS_NEW, STATUS_PENDING, STATUS_CONFIRMED,
    STATUS_REJECTED, STATUS_DUPLICATE, STATUS_UNVERIFIABLE,
)
STATUS_LABELS = {
    STATUS_NEW: '新发现',
    STATUS_PENDING: '待复核',
    STATUS_CONFIRMED: '已确认',
    STATUS_REJECTED: '误报',
    STATUS_DUPLICATE: '重复',
    STATUS_UNVERIFIABLE: '无法确认',
}
# 人工复核只能落在这些状态上，新发现状态由系统维护。
REVIEW_STATUSES = (STATUS_CONFIRMED, STATUS_REJECTED, STATUS_DUPLICATE, STATUS_UNVERIFIABLE)
# 判定为否定的状态必须写明原因。
REASON_REQUIRED = (STATUS_REJECTED, STATUS_DUPLICATE, STATUS_UNVERIFIABLE)

SEVERITIES = ('critical', 'high', 'medium', 'low', 'info')
SEVERITY_LABELS = {
    'critical': '严重', 'high': '高危', 'medium': '中危', 'low': '低危', 'info': '提示',
}
MAX_TITLE = 200
MAX_SUMMARY = 4000
MAX_TARGET = 500

OPEN_STATUSES = (STATUS_NEW, STATUS_PENDING)


def now_text():
    return time.strftime('%Y-%m-%d %H:%M:%S')


def _collection():
    return conn_db('agent_finding')


def dedupe_key(target, category, title):
    """同一目标同一类别同一标题视为同一条发现。"""
    raw = '{}|{}|{}'.format(
        str(target or '').strip().lower(),
        str(category or '').strip().lower(),
        str(title or '').strip().lower(),
    )
    return hashlib.sha256(raw.encode('utf-8')).hexdigest()


def _clean_text(value, label, limit, required=False):
    text = str(value or '').strip()
    if required and not text:
        raise ValueError('{}不能为空'.format(label))
    if len(text) > limit:
        raise ValueError('{}不能超过 {} 字'.format(label, limit))
    return text


def record(value, run=None):
    """写入一条发现；重复出现时累加次数并返回已有记录。"""
    if not isinstance(value, dict):
        raise ValueError('发现内容必须是对象')

    title = _clean_text(value.get('title'), '标题', MAX_TITLE, required=True)
    target = _clean_text(value.get('target'), '目标', MAX_TARGET)
    category = _clean_text(value.get('category'), '类别', 60) or 'other'
    severity = str(value.get('severity') or '').strip().lower()
    if severity not in SEVERITIES:
        raise ValueError('严重级别只能是 {}'.format('、'.join(SEVERITIES)))
    summary = _clean_text(value.get('summary'), '结论', MAX_SUMMARY)
    evidence = value.get('evidence')
    if evidence is None:
        evidence = {}
    if not isinstance(evidence, dict):
        raise ValueError('证据必须是对象')

    run = run or {}
    key = dedupe_key(target, category, title)
    current = _collection().find_one({'dedupe_key': key})
    if current:
        # 01：重复发现只追加出现记录，不覆盖人工复核结论。
        _collection().update_one({'_id': current['_id']}, {
            '$inc': {'repeat_count': 1},
            '$set': {'last_seen_at': now_text()},
            '$push': {'occurrences': {
                'run_id': run.get('run_id', ''),
                'definition_id': run.get('definition_id', ''),
                'severity': severity,
                'summary': summary[:1000],
                'at': now_text(),
            }},
        })
        return {'id': str(current['_id']), 'duplicate': True, 'status': current.get('status', STATUS_NEW)}

    document = {
        'dedupe_key': key,
        'title': title,
        'target': target,
        'category': category,
        'severity': severity,
        'summary': summary,
        'evidence': evidence,
        'status': STATUS_NEW,
        'status_history': [{
            'status': STATUS_NEW,
            'by': '智能体',
            'at': now_text(),
            'reason': '运行 {} 写入'.format(run.get('run_id', '') or '-'),
        }],
        'repeat_count': 1,
        'occurrences': [{
            'run_id': run.get('run_id', ''),
            'definition_id': run.get('definition_id', ''),
            'severity': severity,
            'summary': summary[:1000],
            'at': now_text(),
        }],
        'definition_id': run.get('definition_id', ''),
        'version_id': run.get('version_id', ''),
        'conversation_id': run.get('conversation_id', ''),
        'run_id': run.get('run_id', ''),
        'created_at': now_text(),
        'last_seen_at': now_text(),
        'updated_at': now_text(),
    }
    inserted = _collection().insert_one(document).inserted_id
    return {'id': str(inserted), 'duplicate': False, 'status': STATUS_NEW}


def _serialize(item, with_summary=True):
    result = {
        'id': str(item['_id']),
        'title': item.get('title', ''),
        'target': item.get('target', ''),
        'category': item.get('category', ''),
        'severity': item.get('severity', ''),
        'status': item.get('status', STATUS_NEW),
        'status_label': STATUS_LABELS.get(item.get('status'), item.get('status', '')),
        'repeat_count': int(item.get('repeat_count', 1)),
        'definition_id': item.get('definition_id', ''),
        'run_id': item.get('run_id', ''),
        'created_at': item.get('created_at', ''),
        'last_seen_at': item.get('last_seen_at', ''),
        'status_history': item.get('status_history') or [],
    }
    if with_summary:
        result['summary'] = item.get('summary', '')
        result['evidence'] = item.get('evidence') or {}
    return result


def get_finding(finding_id):
    document = _collection().find_one({'_id': store.to_object_id(finding_id, '发现ID')})
    if not document:
        raise ValueError('发现不存在')
    return document


def list_findings(status='', severity='', keyword='', page=1, size=20):
    query = {}
    if status:
        if status == 'open':
            query['status'] = {'$in': list(OPEN_STATUSES)}
        elif status in STATUSES:
            query['status'] = status
        else:
            raise ValueError('未支持的发现状态')
    if severity:
        if severity not in SEVERITIES:
            raise ValueError('未支持的严重级别')
        query['severity'] = severity
    text = str(keyword or '').strip()
    if text:
        pattern = re.escape(text)
        query['$or'] = [
            {'title': {'$regex': pattern, '$options': 'i'}},
            {'target': {'$regex': pattern, '$options': 'i'}},
            {'category': {'$regex': pattern, '$options': 'i'}},
        ]

    page = max(1, int(page or 1))
    size = min(max(1, int(size or 20)), 100)
    total = _collection().count_documents(query)
    cursor = _collection().find(query).sort('last_seen_at', -1).skip(size * (page - 1)).limit(size)
    return {
        'total': total,
        'page': page,
        'size': size,
        'items': [_serialize(item) for item in cursor],
    }


def review(finding_id, value, acting=''):
    """人工复核：推进状态并记录操作人与原因。"""
    if not isinstance(value, dict):
        raise ValueError('复核内容必须是对象')
    status = str(value.get('status') or '').strip()
    if status not in REVIEW_STATUSES:
        raise ValueError('复核状态只能是已确认、误报、重复或无法确认')
    reason = str(value.get('reason') or '').strip()
    if status in REASON_REQUIRED and not reason:
        raise ValueError('判定为{}时必须填写原因'.format(STATUS_LABELS[status]))
    if len(reason) > 1000:
        raise ValueError('原因不能超过 1000 字')

    document = get_finding(finding_id)
    entry = {'status': status, 'by': acting or '未知成员', 'at': now_text(), 'reason': reason}
    _collection().update_one({'_id': document['_id']}, {
        '$set': {'status': status, 'updated_at': now_text()},
        '$push': {'status_history': entry},
    })
    return _serialize({**document, 'status': status}, with_summary=False)


def summary():
    """按状态与严重级别统计，供运营页与仪表卡片使用。"""
    counts = {status: 0 for status in STATUSES}
    for item in _collection().aggregate([{'$group': {'_id': '$status', 'count': {'$sum': 1}}}]):
        key = item.get('_id')
        if key in counts:
            counts[key] = int(item.get('count', 0))
    severities = {severity: 0 for severity in SEVERITIES}
    for item in _collection().aggregate([{'$group': {'_id': '$severity', 'count': {'$sum': 1}}}]):
        key = item.get('_id')
        if key in severities:
            severities[key] = int(item.get('count', 0))
    return {
        'by_status': counts,
        'by_severity': severities,
        'labels': STATUS_LABELS,
        'open': counts[STATUS_NEW] + counts[STATUS_PENDING],
    }
