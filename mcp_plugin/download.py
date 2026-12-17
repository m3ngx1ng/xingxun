"""在AI客户端电脑下载已保存结果；标准库实现，输出文件不会覆盖已有文件。"""
import argparse
import base64
import hashlib
import json
import os
from pathlib import Path
import sys
if __package__:
    from .server import Bridge
else:
    from server import Bridge


def download(bridge, arguments, output):
    initialized = bridge.send({'jsonrpc': '2.0', 'id': 1, 'method': 'initialize',
                              'params': {'protocolVersion': '2025-06-18', 'capabilities': {},
                                         'clientInfo': {'name': 'xingxun-download', 'version': '1'}}})
    if not initialized or 'error' in initialized:
        raise ValueError('MCP初始化失败')
    bridge.send({'jsonrpc': '2.0', 'method': 'notifications/initialized'})
    offset, index, total, digest = 0, 2, None, hashlib.sha256()
    target = Path(output)
    # 01：只有用户指定的新文件可以写入；失败时清理本次创建的不完整文件。
    created = False
    try:
        with target.open('xb') as stream:
            created = True
            while True:
                response = bridge.send({'jsonrpc': '2.0', 'id': index, 'method': 'tools/call',
                                        'params': {'name': 'download_result', 'arguments': dict(arguments, offset=offset, length=65536)}})
                if not response or 'error' in response:
                    raise ValueError('下载请求失败')
                result = response['result']
                if result.get('isError'):
                    raise ValueError(result['content'][0]['text'])
                part = json.loads(result['content'][0]['text'])
                if part['offset'] != offset or (total is not None and part['total_bytes'] != total):
                    raise ValueError('下载期间结果发生变化，请重试')
                total = part['total_bytes']
                data = base64.b64decode(part['data'], validate=True)
                stream.write(data)
                digest.update(data)
                offset += len(data)
                if not part['has_more']:
                    if offset != total or (part.get('sha256') and digest.hexdigest() != part['sha256']):
                        raise ValueError('文件完整性校验失败')
                    break
                if not data or part['next_offset'] != offset:
                    raise ValueError('文件分段偏移异常')
                index += 1
        return part
    except Exception:
        if created:
            target.unlink()
        raise


def main():
    parser = argparse.ArgumentParser(description='下载XINGXUN已保存的任务结果、截图或响应体')
    parser.add_argument('--collection', required=True)
    parser.add_argument('--record-id', required=True)
    scope = parser.add_mutually_exclusive_group(required=True)
    scope.add_argument('--task-id')
    scope.add_argument('--scope-id')
    parser.add_argument('--kind', choices=['json', 'screenshot', 'response_body'], default='json')
    parser.add_argument('--output', required=True)
    args = parser.parse_args()
    arguments = {'collection': args.collection, 'record_id': args.record_id, 'kind': args.kind}
    arguments['task_id' if args.task_id else 'scope_id'] = args.task_id or args.scope_id
    try:
        bridge = Bridge(os.environ.get('XINGXUN_MCP_URL', ''), os.environ.get('XINGXUN_MCP_TOKEN', ''),
                        int(os.environ.get('XINGXUN_MCP_TIMEOUT', '30')))
        part = download(bridge, arguments, args.output)
        print('下载完成：{}，{}字节'.format(args.output, part['total_bytes']))
        if part.get('capture_truncated'):
            print('此文件为采集时保存的部分响应体，未达到原目标文件完整大小。')
        return 0
    except (OSError, ValueError, RuntimeError) as exc:
        print(str(exc), file=sys.stderr)
        return 1


if __name__ == '__main__':
    sys.exit(main())
