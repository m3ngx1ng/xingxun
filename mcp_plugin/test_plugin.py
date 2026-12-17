"""独立验证协议、鉴权、配置和真实 stdio 桥接；不访问部署数据库。"""
import ast
import json
import os
from pathlib import Path
import subprocess
import sys
import threading
import unittest
from unittest.mock import Mock

from flask import Flask
from werkzeug.serving import make_server
from mcp_plugin.settings import normalize_settings
from mcp_plugin.transport import create_blueprint
from mcp_plugin.server import Bridge

ROOT = Path(__file__).resolve().parents[1]
TOKEN = 'test' * 16
TASK = '123456789012345678901234'


class TransportTest(unittest.TestCase):
    def setUp(self):
        self.config = {'enable': True, 'api_token': TOKEN, 'api_url': 'http://localhost/api'}
        self.execute = Mock(return_value={'items': [], 'has_more': False})
        app = Flask(__name__)
        app.register_blueprint(create_blueprint(lambda: self.config, self.execute))
        self.app = app
        self.client = app.test_client()
        self.headers = {'Authorization': 'Bearer ' + TOKEN,
                        'Accept': 'application/json, text/event-stream'}

    def rpc(self, method, params=None, **kwargs):
        return self.client.post('/api/mcp', json={'jsonrpc': '2.0', 'id': 1, 'method': method,
                                                'params': params or {}}, headers=kwargs.pop('headers', self.headers), **kwargs)

    def test_disabled_and_rotation_immediate(self):
        self.assertEqual(self.rpc('ping').status_code, 200)
        self.config['enable'] = False
        self.assertEqual(self.rpc('ping').status_code, 403)
        self.config['enable'] = True
        self.config['api_token'] = '1234' * 16
        self.assertEqual(self.rpc('ping').status_code, 401)
        self.headers['Authorization'] = 'Bearer ' + self.config['api_token']
        self.assertEqual(self.rpc('ping').status_code, 200)
        self.execute.assert_not_called()

    def test_no_cookie_or_api_key_fallback(self):
        self.assertEqual(self.rpc('ping', headers={'Token': TOKEN}).status_code, 401)
        self.config['api_token'] = ''
        self.assertEqual(self.rpc('ping').status_code, 401)

    def test_origin_validation(self):
        for origin in ('https://test.example', 'null', 'http://localhost:81', 'http://localhost@other.example'):
            self.assertEqual(self.rpc('ping', headers=dict(self.headers, Origin=origin)).status_code, 403)
        self.assertEqual(self.rpc('ping', headers=dict(self.headers, Origin='http://localhost')).status_code, 200)

    def test_initialize_and_negotiation(self):
        for version, expected in [('2025-06-18', '2025-06-18'), ('2025-03-26', '2025-03-26'), ('2026-test', '2025-06-18')]:
            response = self.rpc('initialize', {'protocolVersion': version, 'capabilities': {},
                                               'clientInfo': {'name': 'test', 'version': '1'}})
            self.assertEqual(response.json['result']['protocolVersion'], expected)
        self.assertEqual(self.rpc('initialize').json['error']['code'], -32602)

    def test_notifications_and_tool_call(self):
        response = self.client.post('/api/mcp', headers=self.headers,
                                    json={'jsonrpc': '2.0', 'method': 'notifications/initialized'})
        self.assertEqual(response.status_code, 202)
        self.assertEqual(response.data, b'')
        self.assertEqual(len(self.rpc('tools/list').json['result']['tools']), 9)
        response = self.rpc('tools/call', {'name': 'list_assets', 'arguments': {'collection': 'site', 'task_id': TASK}})
        self.assertFalse(response.json['result']['isError'])
        self.execute.assert_called_once_with('list_assets', {'collection': 'site', 'task_id': TASK})

    def test_invalid_arguments_do_not_execute(self):
        invalid = [
            {'name': 'delete_task'}, {'name': []},
            {'name': 'list_tasks', 'arguments': {'page': True}},
            {'name': 'list_tasks', 'arguments': {'size': 101}},
            {'name': 'list_tasks', 'arguments': {'name': {'$ne': ''}}},
            {'name': 'list_assets', 'arguments': {'collection': 'system_config', 'task_id': TASK}},
            {'name': 'list_assets', 'arguments': {'collection': 'site'}},
            {'name': 'list_assets', 'arguments': {'collection': 'site', 'task_id': TASK, 'scope_id': TASK}},
            {'name': 'get_task', 'arguments': {'task_id': 'test'}},
            {'name': 'list_logs', 'arguments': {}},
        ]
        for params in invalid:
            with self.subTest(params=params):
                self.assertEqual(self.rpc('tools/call', params).json['error']['code'], -32602)
        self.execute.assert_not_called()

    def test_errors_and_methods(self):
        response = self.client.post('/api/mcp', data='{', content_type='application/json', headers=self.headers)
        self.assertEqual(response.json['error']['code'], -32700)
        for value in ([], None, {'jsonrpc': '1.0'}, {'jsonrpc': '2.0', 'method': 'ping', 'id': []}):
            response = self.client.post('/api/mcp', data=json.dumps(value), content_type='application/json', headers=self.headers)
            self.assertEqual(response.json['error']['code'], -32600)
        self.assertEqual(self.rpc('test').json['error']['code'], -32601)
        self.assertEqual(self.client.get('/api/mcp', headers=self.headers).status_code, 405)
        self.assertEqual(self.rpc('ping', headers=dict(self.headers, **{'MCP-Protocol-Version': 'test'})).status_code, 400)
        self.assertEqual(self.rpc('ping', headers=dict(self.headers, Accept='text/html')).status_code, 406)
        self.assertEqual(self.client.post('/api/mcp', data='1' * 65537, content_type='application/json', headers=self.headers).status_code, 413)

    def test_tool_failure_is_not_protocol_failure(self):
        self.execute.side_effect = RuntimeError('test-password')
        response = self.rpc('tools/call', {'name': 'list_tasks'})
        self.assertTrue(response.json['result']['isError'])
        self.assertNotIn('test-password', response.get_data(as_text=True))

    def test_stdio_subprocess_and_check(self):
        server = make_server('127.0.0.1', 0, self.app)
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        env = dict(os.environ, XINGXUN_MCP_URL='http://127.0.0.1:{}/api/mcp'.format(server.server_port),
                   XINGXUN_MCP_TOKEN=TOKEN, PYTHONDONTWRITEBYTECODE='1')
        messages = [
            {'jsonrpc': '2.0', 'id': 1, 'method': 'initialize', 'params': {'protocolVersion': '2025-06-18', 'capabilities': {}, 'clientInfo': {'name': 'test', 'version': '1'}}},
            {'jsonrpc': '2.0', 'method': 'notifications/initialized'},
            {'jsonrpc': '2.0', 'id': 2, 'method': 'tools/list'},
            {'jsonrpc': '2.0', 'id': 3, 'method': 'tools/call', 'params': {'name': 'list_tasks', 'arguments': {'size': 1}}},
        ]
        try:
            proc = subprocess.run([sys.executable, str(ROOT / 'mcp_plugin/server.py')],
                                  input='\n'.join(json.dumps(item) for item in messages) + '\n',
                                  env=env, text=True, capture_output=True, timeout=10)
            self.assertEqual(proc.returncode, 0, proc.stderr)
            results = [json.loads(line) for line in proc.stdout.splitlines()]
            self.assertEqual([result['id'] for result in results], [1, 2, 3])
            self.assertFalse(results[-1]['result']['isError'])
            check = subprocess.run([sys.executable, str(ROOT / 'mcp_plugin/server.py'), '--check'], env=env, text=True, capture_output=True, timeout=10)
            self.assertEqual(check.returncode, 0, check.stderr)
            self.assertIn('连接成功', check.stdout)
            self.config['enable'] = False
            with self.assertRaisesRegex(RuntimeError, '403'):
                Bridge(env['XINGXUN_MCP_URL'], TOKEN).send(messages[0])
        finally:
            server.shutdown()
            thread.join(timeout=5)
            server.server_close()


class SettingsTest(unittest.TestCase):
    def test_defaults_mask_and_strict_types(self):
        self.assertFalse(normalize_settings({})['enable'])
        self.assertEqual(normalize_settings({'api_token': '********'}, {'api_token': TOKEN})['api_token'], TOKEN)
        for value in (None, [], {'enable': 'false'}, {'enable': True}, {'transport': 'sse'},
                      {'request_timeout': True}, {'request_timeout': 301}, {'api_url': 'https://test.example/'},
                      {'api_url': 'https://user:test@test.example/api'}, {'api_token': 'short'}):
            with self.subTest(value=value), self.assertRaises(ValueError):
                normalize_settings(value)
        value = normalize_settings({'enable': True, 'api_token': TOKEN, 'api_url': 'https://test.example/api/'})
        self.assertEqual(value['api_url'], 'https://test.example/api')

    def test_python38_syntax(self):
        for path in (ROOT / 'mcp_plugin').glob('*.py'):
            ast.parse(path.read_text(), filename=str(path), feature_version=(3, 8))


if __name__ == '__main__':
    unittest.main()
