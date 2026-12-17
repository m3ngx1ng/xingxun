"""XINGXUN数据库只读适配；不调用可能更新统计的普通任务接口。"""
import re
import base64
import hashlib
from pathlib import Path
from mcp_plugin.results import RESULT_COLLECTIONS, json_text, preview, read_chunk

from bson import ObjectId
from app.utils.conn import conn_db
from app.utils.task_query import build_task_data_query
from app.utils import _sanitize_log_message

# 01：管理类数据维持字段白名单；结果集合开放已保存明细。
FIELDS = {
    'task': '_id name target status type task_tag start_time end_time create_time statistic',
    'icp_task': '_id name target company_name task_type status start_time end_time statistic error_msg providers query_type depth',
    'asset_scope': '_id name scope_type scope scope_array',
    'syslog': '_id task_id level title raw_title message create_time',
}


def get_config():
    document = conn_db('system_config').find_one({'_id': 'general_config'}, {'mcp_config': 1}) or {}
    config = document.get('mcp_config')
    return config if isinstance(config, dict) else {}


def result_query(arguments):
    collection = arguments['collection']
    if collection not in RESULT_COLLECTIONS:
        raise ValueError('结果集合不允许访问')
    if ('task_id' in arguments) == ('scope_id' in arguments):
        raise ValueError('必须且只能指定一个任务或资产组')
    if collection == 'icp_asset':
        if 'scope_id' in arguments:
            raise ValueError('企业资产结果必须指定任务')
        query = {'task_id': arguments['task_id']}
    elif 'task_id' in arguments:
        query = build_task_data_query(arguments['task_id'])
    else:
        query = {'scope_id': arguments['scope_id']}
    if 'record_id' in arguments:
        query['_id'] = ObjectId(arguments['record_id'])
    return query


def download(document, arguments):
    kind = arguments['kind']
    offset, length = arguments.get('offset', 0), arguments.get('length', 65536)
    name = arguments['record_id']
    if kind == 'json':
        data = json_text(document).encode('utf-8')
        mime, filename = 'application/json', name + '.json'
    elif kind == 'response_body':
        evidence = document.get('http_evidence') or {}
        encoded = evidence.get('response_body_base64')
        if encoded is None:
            raise ValueError('该记录未保存可下载的HTTP响应体；历史结果无法补回')
        data = base64.b64decode(encoded, validate=True)
        mime, filename = 'application/octet-stream', name + '.body'
    elif kind == 'screenshot':
        # 02：路径必须来自授权站点记录，绑定该记录任务；拒绝穿越和符号链接。
        if arguments['collection'] != 'site':
            raise ValueError('仅站点结果支持截图下载')
        screenshot = document.get('screenshot', '')
        match = re.fullmatch(r'/image/([0-9a-fA-F]{24})/([A-Za-z0-9_.-]+\.(?:jpg|png))', screenshot)
        if not match or match.group(1) != document.get('task_id'):
            raise ValueError('该记录未保存有效截图引用')
        from app.config import Config
        root = Path(Config.SCREENSHOT_DIR).resolve()
        task_dir = root / match.group(1)
        path = task_dir / match.group(2)
        if task_dir.is_symlink() or path.is_symlink() or root not in path.resolve().parents:
            raise ValueError('截图路径不允许访问')
        if not path.is_file():
            raise ValueError('截图文件不存在或已清理')
        # 大截图也按块读取，避免一次把整个文件放入内存。
        with path.open('rb') as stream:
            stream.seek(0, 2)
            total = stream.tell()
            stream.seek(offset)
            block = stream.read(length)
        mime = 'image/png' if path.suffix == '.png' else 'image/jpeg'
        return _file_chunk(block, offset, total, path.name, mime)
    else:
        raise ValueError('不支持的文件类型')
    result = _file_chunk(data[offset:offset + length], offset, len(data), filename, mime)
    result['sha256'] = hashlib.sha256(data).hexdigest()
    if kind == 'response_body':
        result['capture_truncated'] = evidence.get('truncated', False)
    return result


def _file_chunk(block, offset, total, filename, mime):
    end = offset + len(block)
    return {'filename': filename, 'mime_type': mime, 'encoding': 'base64',
            'data': base64.b64encode(block).decode('ascii'), 'offset': offset,
            'total_bytes': total, 'next_offset': end if end < total else None,
            'has_more': end < total}


def execute(name, arguments):
    if name in ('read_result', 'download_result'):
        document = conn_db(arguments['collection']).find_one(result_query(arguments))
        if document is None:
            raise ValueError('指定任务或资产组中不存在该结果')
        return read_chunk(document, arguments) if name == 'read_result' else download(document, arguments)
    page, size = arguments.get('page', 1), arguments.get('size', 20)
    query = {}
    if name in ('list_tasks', 'get_task'):
        collection = 'task'
        if name == 'get_task':
            query['_id'] = ObjectId(arguments['task_id'])
            size = 1
        if arguments.get('status'):
            query['status'] = arguments['status']
    elif name in ('list_query_tasks', 'get_query_task'):
        collection = 'icp_task'
        if name == 'get_query_task':
            query['_id'] = ObjectId(arguments['task_id'])
            size = 1
        if arguments.get('status'):
            query['status'] = arguments['status']
    elif name == 'list_scopes':
        collection = 'asset_scope'
    elif name == 'list_assets':
        collection = arguments['collection']
        query = result_query(arguments)
    elif name == 'list_logs':
        collection = 'syslog'
        query = {'task_id': arguments['task_id']}
        if arguments.get('title'):
            query['title'] = {'$regex': re.escape(arguments['title']), '$options': 'i'}
    else:
        raise ValueError('未知只读工具')
    if arguments.get('name'):
        query['name'] = {'$regex': re.escape(arguments['name']), '$options': 'i'}
    projection = None if collection in RESULT_COLLECTIONS else {field: 1 for field in FIELDS[collection].split()}
    db = conn_db(collection)
    cursor = db.find(query, projection).sort('_id', -1).skip((page - 1) * size).limit(size + 1).max_time_ms(5000)
    has_more = False
    truncated = {}
    output = []
    # 03：逐条处理大正文，避免同时加载一整页证据。
    for index, item in enumerate(cursor):
        if index == size:
            has_more = True
            break
        item['_id'] = str(item['_id'])
        if collection == 'syslog':
            item['message'] = _sanitize_log_message(item.get('message', ''))[0]
        paths = []
        summary = preview(item, truncated=paths)
        # 单条预览有大小上限，完整JSON始终能通过read_result分段读取。
        if len(json_text(summary).encode('utf-8')) > 50000:
            summary = {key: item[key] for key in ('_id', 'task_id', 'scope_id') if key in item}
            paths = ['']
        output.append(summary)
        if paths:
            truncated[item['_id']] = paths
    return {'page': page, 'size': size, 'has_more': has_more, 'items': output,
            'truncated_fields': truncated,
            'detail_hint': '结果预览省略字段可使用read_result按record_id分段读取'}
