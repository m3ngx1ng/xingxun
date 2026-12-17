"""任务结果集合白名单及可恢复的预览、分段读取。"""
import base64
import json

RESULT_COLLECTIONS = ('site', 'domain', 'ip', 'url', 'vuln', 'cert', 'service',
                      'npoc_service', 'fileleak', 'nuclei_result', 'wih', 'cip',
                      'stat_finger', 'icp_asset')


def json_text(value):
    def encode(item):
        if isinstance(item, bytes):
            return {'encoding': 'base64', 'data': base64.b64encode(item).decode('ascii')}
        return str(item)
    return json.dumps(value, ensure_ascii=False, default=encode)


def preview(value, path='', truncated=None):
    # 01：所有省略均记录路径，调用read_result可读完整保存值。
    if truncated is None:
        truncated = []
    if isinstance(value, str) and len(value) > 4000:
        truncated.append(path)
        return value[:4000]
    if isinstance(value, bytes):
        truncated.append(path)
        return {'encoding': 'binary', 'bytes': len(value)}
    if isinstance(value, list):
        if len(value) > 100:
            truncated.append(path)
        return [preview(item, path + '/' + str(i), truncated) for i, item in enumerate(value[:100])]
    if isinstance(value, dict):
        return {key: preview(item, path + '/' + str(key).replace('~', '~0').replace('/', '~1'), truncated)
                for key, item in value.items()}
    return value


def select_field(document, pointer):
    # 02：JSON Pointer仅遍历已授权结果文档，不映射到文件系统或数据库查询。
    value = document
    if not pointer:
        return value
    if not pointer.startswith('/'):
        raise ValueError('字段路径必须为JSON Pointer，例如 /verify_obj 或 /response')
    try:
        for key in pointer[1:].split('/'):
            key = key.replace('~1', '/').replace('~0', '~')
            value = value[int(key)] if isinstance(value, list) and key.isdigit() else value[key]
    except (KeyError, IndexError, TypeError, ValueError):
        raise ValueError('该记录未保存指定字段')
    return value


def read_chunk(document, arguments):
    value = select_field(document, arguments.get('field', ''))
    text = value if isinstance(value, str) else json_text(value)
    offset, length = arguments.get('offset', 0), arguments.get('length', 16000)
    chunk = text[offset:offset + length]
    end = offset + len(chunk)
    return {'data': chunk, 'format': 'text' if isinstance(value, str) else 'json',
            'offset': offset, 'total_chars': len(text), 'has_more': end < len(text),
            'next_offset': end if end < len(text) else None}
