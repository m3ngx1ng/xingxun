"""智能体用量：按运行记录 token 与费用，并提供每日配额校验。

费用单价来自模型设置中的「输入/输出单价（元/千 token）」；
配额按自然日累计，超出后拒绝发起新的运行。
"""
import time

from app.agent import config as agent_config
from app.utils.conn import conn_db


def now_text():
    return time.strftime('%Y-%m-%d %H:%M:%S')


def today_text():
    return time.strftime('%Y-%m-%d')


def _collection():
    return conn_db('agent_usage')


def _tokens(usage, *keys):
    for key in keys:
        value = usage.get(key)
        if type(value) in (int, float) and value > 0:
            return int(value)
    return 0


def record(run_record, model=''):
    """一次运行结束后落库；无 token 数据时不写空记录。"""
    if not isinstance(run_record, dict):
        return None
    usage = run_record.get('usage') or {}
    prompt_tokens = _tokens(usage, 'prompt_tokens', 'input_tokens')
    completion_tokens = _tokens(usage, 'completion_tokens', 'output_tokens')
    total_tokens = _tokens(usage, 'total_tokens') or prompt_tokens + completion_tokens
    if not total_tokens:
        return None

    config = agent_config.load()
    cost = (prompt_tokens / 1000.0) * float(config.get('price_in') or 0)
    cost += (completion_tokens / 1000.0) * float(config.get('price_out') or 0)

    document = {
        'run_id': str(run_record.get('_id') or run_record.get('run_id') or ''),
        'conversation_id': run_record.get('conversation_id', ''),
        'definition_id': run_record.get('definition_id', ''),
        'version_id': run_record.get('version_id', ''),
        # 01：定义未指定模型时记录实际使用的全局模型，便于按模型核算成本。
        'model': (model or str((run_record.get('config_snapshot') or {}).get('model') or '')
                  or str(config.get('model') or '')),
        'prompt_tokens': prompt_tokens,
        'completion_tokens': completion_tokens,
        'total_tokens': total_tokens,
        'cost': round(cost, 6),
        'day': today_text(),
        'created_at': now_text(),
    }
    _collection().insert_one(document)
    return document


def quota():
    """当日配额使用情况；上限为 0 表示不限制。"""
    config = agent_config.load()
    limit = int(config.get('daily_token_limit') or 0)
    pipeline = [
        {'$match': {'day': today_text()}},
        {'$group': {'_id': None, 'tokens': {'$sum': '$total_tokens'}, 'cost': {'$sum': '$cost'}}},
    ]
    result = list(_collection().aggregate(pipeline))
    used = int(result[0]['tokens']) if result else 0
    cost = float(result[0]['cost']) if result else 0.0
    return {
        'limit': limit,
        'used': used,
        'remaining': max(limit - used, 0) if limit else None,
        'cost': round(cost, 4),
        'exceeded': bool(limit and used >= limit),
    }


def summary(days=7):
    """最近若干天的用量汇总，供运营页展示。"""
    try:
        days = min(max(int(days or 7), 1), 90)
    except (TypeError, ValueError):
        days = 7
    since = time.strftime('%Y-%m-%d', time.localtime(time.time() - (days - 1) * 86400))

    totals = list(_collection().aggregate([
        {'$match': {'day': {'$gte': since}}},
        {'$group': {
            '_id': None,
            'runs': {'$sum': 1},
            'prompt_tokens': {'$sum': '$prompt_tokens'},
            'completion_tokens': {'$sum': '$completion_tokens'},
            'total_tokens': {'$sum': '$total_tokens'},
            'cost': {'$sum': '$cost'},
        }},
    ]))
    daily = list(_collection().aggregate([
        {'$match': {'day': {'$gte': since}}},
        {'$sort': {'day': 1}},
        {'$group': {
            '_id': '$day',
            'runs': {'$sum': 1},
            'total_tokens': {'$sum': '$total_tokens'},
            'cost': {'$sum': '$cost'},
        }},
    ]))
    by_definition = list(_collection().aggregate([
        {'$match': {'day': {'$gte': since}}},
        {'$group': {
            '_id': '$definition_id',
            'runs': {'$sum': 1},
            'total_tokens': {'$sum': '$total_tokens'},
            'cost': {'$sum': '$cost'},
        }},
        {'$sort': {'total_tokens': -1}},
        {'$limit': 10},
    ]))

    total = totals[0] if totals else {}
    return {
        'days': days,
        'since': since,
        'totals': {
            'runs': int(total.get('runs', 0)),
            'prompt_tokens': int(total.get('prompt_tokens', 0)),
            'completion_tokens': int(total.get('completion_tokens', 0)),
            'total_tokens': int(total.get('total_tokens', 0)),
            'cost': round(float(total.get('cost', 0)), 4),
        },
        'daily': [{
            'day': item.get('_id', ''),
            'runs': int(item.get('runs', 0)),
            'total_tokens': int(item.get('total_tokens', 0)),
            'cost': round(float(item.get('cost', 0)), 4),
        } for item in daily],
        'by_definition': [{
            'definition_id': item.get('_id', ''),
            'runs': int(item.get('runs', 0)),
            'total_tokens': int(item.get('total_tokens', 0)),
            'cost': round(float(item.get('cost', 0)), 4),
        } for item in by_definition],
        'quota': quota(),
    }
