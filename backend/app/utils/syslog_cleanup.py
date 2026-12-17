from datetime import datetime


TIME_FORMAT = '%Y-%m-%d %H:%M:%S'


def build_syslog_cleanup_query(scope, start_time, end_time):
    """构建手动日志清理查询，同时兼容新旧日志时间字段。"""
    scope = str(scope or '').strip().lower()
    if scope not in {'all', 'global', 'task'}:
        raise ValueError('日志范围必须是all、global或task')
    try:
        start_dt = datetime.strptime(start_time, TIME_FORMAT)
        end_dt = datetime.strptime(end_time, TIME_FORMAT)
    except (TypeError, ValueError):
        raise ValueError('时间格式必须是YYYY-MM-DD HH:mm:ss')
    if start_dt > end_dt:
        raise ValueError('开始时间不能晚于结束时间')

    time_query = {
        '$or': [
            {'created_at': {'$gte': start_dt, '$lte': end_dt}},
            {'create_time': {'$gte': start_time, '$lte': end_time}},
        ]
    }
    if scope == 'global':
        return {'$and': [time_query, {'task_id': 'global'}]}
    if scope == 'task':
        return {'$and': [
            time_query,
            {'task_id': {'$exists': True, '$nin': [None, '', 'global']}},
        ]}
    return time_query
