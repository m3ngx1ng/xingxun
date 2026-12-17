"""用内存数据库验证XINGXUN数据隔离；只替换连接，不访问真实数据库。"""
import ast
import base64
import json
import tempfile
import importlib.util
from pathlib import Path
import sys
import types
import unittest
from unittest.mock import patch
import mongomock
from bson import ObjectId

ROOT = Path(__file__).resolve().parents[1]
TASK = '123456789012345678901234'
SCOPE = '123456789012345678901235'


class AdapterTest(unittest.TestCase):
    def setUp(self):
        self.db = mongomock.MongoClient().test
        path = ROOT / 'backend/app/utils/task_query.py'
        spec = importlib.util.spec_from_file_location('app.utils.task_query', path)
        query_module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(query_module)
        utils = types.ModuleType('app.utils')
        utils._sanitize_log_message = lambda value: (value, False)
        conn = types.ModuleType('app.utils.conn')
        conn.conn_db = lambda collection: self.db[collection]
        spec = importlib.util.spec_from_file_location('test_xingxun_adapter', ROOT / 'mcp_plugin/xingxun_adapter.py')
        self.adapter = importlib.util.module_from_spec(spec)
        with patch.dict(sys.modules, {'app': types.ModuleType('app'), 'app.utils': utils,
                                      'app.utils.conn': conn, 'app.utils.task_query': query_module}):
            spec.loader.exec_module(self.adapter)

    def test_task_assets_exclude_scope_copies(self):
        self.db.site.insert_many([
            {'site': 'https://test.example', 'task_id': TASK},
            {'site': 'https://test.example', 'task_id': TASK, 'scope_id': SCOPE},
            {'site': 'https://other.example', 'task_id': SCOPE},
        ])
        result = self.adapter.execute('list_assets', {'collection': 'site', 'task_id': TASK})
        self.assertEqual(len(result['items']), 1)
        self.assertNotIn('scope_id', result['items'][0])
        result = self.adapter.execute('list_assets', {'collection': 'site', 'scope_id': SCOPE})
        self.assertEqual(len(result['items']), 1)
        self.assertEqual(result['items'][0]['scope_id'], SCOPE)

    def test_projection_and_no_writes(self):
        self.db.task.insert_one({'_id': ObjectId(TASK), 'name': 'test', 'options': {'api_token': 'test'}, 'status': 'done'})
        before = list(self.db.task.find())
        item = self.adapter.execute('get_task', {'task_id': TASK})['items'][0]
        self.assertEqual(item['_id'], TASK)
        self.assertNotIn('options', item)
        self.assertEqual(before, list(self.db.task.find()))
        self.db.site.insert_one({'task_id': TASK, 'site': 'test', 'headers': {'Cookie': 'test'}, 'body': 'test'})
        item = self.adapter.execute('list_assets', {'collection': 'site', 'task_id': TASK})['items'][0]
        self.assertEqual(item['headers'], {'Cookie': 'test'})
        self.assertEqual(item['body'], 'test')

    def test_pagination_and_literal_search(self):
        self.db.task.insert_many([{'name': 'test.*'}, {'name': 'test123'}, {'name': 'test456'}])
        first = self.adapter.execute('list_tasks', {'size': 2})
        second = self.adapter.execute('list_tasks', {'size': 2, 'page': 2})
        self.assertTrue(first['has_more'])
        self.assertFalse(second['has_more'])
        self.assertEqual(len(second['items']), 1)
        self.assertEqual(len(self.adapter.execute('list_tasks', {'name': '.*'})['items']), 1)

    def test_logs_and_scope_fields(self):
        self.db.syslog.insert_many([{'task_id': TASK, 'message': 'test'}, {'task_id': SCOPE, 'message': 'other'}])
        result = self.adapter.execute('list_logs', {'task_id': TASK})
        self.assertEqual([item['message'] for item in result['items']], ['test'])
        self.db.asset_scope.insert_one({'name': 'test', 'scope': 'test.example', 'scope_type': 'domain'})
        self.assertEqual(self.adapter.execute('list_scopes', {})['items'][0]['scope'], 'test.example')

    def test_config_fresh_read(self):
        self.assertEqual(self.adapter.get_config(), {})
        self.db.system_config.insert_one({'_id': 'general_config', 'mcp_config': {'enable': True}})
        self.assertTrue(self.adapter.get_config()['enable'])
        self.db.system_config.update_one({'_id': 'general_config'}, {'$set': {'mcp_config.enable': False}})
        self.assertFalse(self.adapter.get_config()['enable'])

    def test_general_config_save_and_masked_token(self):
        # 执行原配置保存方法；隔离其他业务依赖，不复制保存实现。
        from flask import Flask
        from mcp_plugin.settings import normalize_settings
        from unittest.mock import Mock
        source = ast.parse((ROOT / 'backend/app/routes/system_config.py').read_text())
        cls = next(node for node in source.body if isinstance(node, ast.ClassDef) and node.name == 'GeneralConfig')
        method = next(node for node in cls.body if isinstance(node, ast.FunctionDef) and node.name == 'post')
        method.decorator_list = []
        namespace = {'logger': Mock()}
        exec(compile(ast.fix_missing_locations(ast.Module(body=[method], type_ignores=[])), 'general_config', 'exec'), namespace)
        conn = types.ModuleType('app.utils.conn')
        conn.conn_db = lambda name: self.db[name]
        config = types.ModuleType('app.config')
        config.Config = type('Config', (), {})
        config.clear_system_config_cache = Mock()
        mcp = types.ModuleType('app.mcp')
        mcp.normalize_settings = normalize_settings
        modules = {'app': types.ModuleType('app'), 'app.utils': types.ModuleType('app.utils'),
                   'app.utils.conn': conn, 'app.config': config, 'app.mcp': mcp}
        app = Flask(__name__)
        token = 'test' * 16
        with patch.dict(sys.modules, modules):
            for payload in ({'enable': True, 'api_token': token}, {'enable': False, 'api_token': '********'}):
                with app.test_request_context(json={'mcp_config': payload}):
                    result = namespace['post'](None)
                self.assertEqual(result['code'], 200)
                saved = self.db.system_config.find_one({'_id': 'general_config'})['mcp_config']
                self.assertEqual(saved['enable'], payload['enable'])
                self.assertEqual(saved['api_token'], token)
            before = self.db.system_config.find_one()
            with app.test_request_context(json={'mcp_config': {'enable': 'false'}}):
                self.assertEqual(namespace['post'](None)['code'], 400)
            self.assertEqual(before, self.db.system_config.find_one())

    def test_all_result_collections_and_complete_nested_evidence(self):
        from mcp_plugin.results import RESULT_COLLECTIONS
        for collection in RESULT_COLLECTIONS:
            record = {'task_id': TASK, 'evidence': {'text': '测试' * 9000, 'items': list(range(210))}}
            rid = str(self.db[collection].insert_one(record).inserted_id)
            listed = self.adapter.execute('list_assets', {'collection': collection, 'task_id': TASK})
            self.assertIn(rid, listed['truncated_fields'])
            args = {'collection': collection, 'task_id': TASK, 'record_id': rid, 'length': 3000}
            text, offset = '', 0
            while True:
                chunk = self.adapter.execute('read_result', dict(args, offset=offset))
                text += chunk['data']
                if not chunk['has_more']:
                    break
                offset = chunk['next_offset']
            restored = json.loads(text)
            self.assertEqual(restored['evidence'], record['evidence'])
            with self.assertRaises(ValueError):
                self.adapter.execute('read_result', dict(args, task_id=SCOPE))

    def test_download_saved_body_and_missing_evidence(self):
        data = bytes(range(256)) * 300
        rid = str(self.db.fileleak.insert_one({'task_id': TASK, 'http_evidence': {
            'response_body_base64': base64.b64encode(data).decode(), 'truncated': True}}).inserted_id)
        args = {'collection': 'fileleak', 'task_id': TASK, 'record_id': rid, 'kind': 'response_body', 'length': 20000}
        output, offset = b'', 0
        while True:
            result = self.adapter.execute('download_result', dict(args, offset=offset))
            output += base64.b64decode(result['data'])
            if not result['has_more']:
                break
            offset = result['next_offset']
        self.assertEqual(output, data)
        self.assertTrue(result['capture_truncated'])
        with self.assertRaisesRegex(ValueError, '未保存指定字段'):
            self.adapter.execute('read_result', dict(args, field='/not_saved'))
        self.db.fileleak.update_one({'_id': ObjectId(rid)}, {'$unset': {'http_evidence': ''}})
        with self.assertRaisesRegex(ValueError, '未保存'):
            self.adapter.execute('download_result', args)

    def test_screenshot_binding_and_path_rejection(self):
        with tempfile.TemporaryDirectory(dir=ROOT) as folder:
            root = Path(folder)
            (root / TASK).mkdir()
            payload = b'test123'
            (root / TASK / 'test.jpg').write_bytes(payload)
            config = types.ModuleType('app.config')
            config.Config = type('Config', (), {'SCREENSHOT_DIR': folder})
            rid = str(self.db.site.insert_one({'task_id': TASK, 'screenshot': '/image/' + TASK + '/test.jpg'}).inserted_id)
            args = {'collection': 'site', 'task_id': TASK, 'record_id': rid, 'kind': 'screenshot'}
            with patch.dict(sys.modules, {'app.config': config}):
                result = self.adapter.execute('download_result', args)
                self.assertEqual(base64.b64decode(result['data']), payload)
                for value in ('/image/' + SCOPE + '/test.jpg', '/image/' + TASK + '/../test.jpg', '/image/' + TASK + '/missing.jpg'):
                    self.db.site.update_one({'_id': ObjectId(rid)}, {'$set': {'screenshot': value}})
                    with self.assertRaises(ValueError):
                        self.adapter.execute('download_result', args)
                (root / TASK / 'link.jpg').symlink_to(root / TASK / 'test.jpg')
                self.db.site.update_one({'_id': ObjectId(rid)}, {'$set': {'screenshot': '/image/' + TASK + '/link.jpg'}})
                with self.assertRaises(ValueError):
                    self.adapter.execute('download_result', args)

    def test_company_tasks_and_restricted_collections(self):
        from mcp_plugin.protocol import validate_arguments
        self.db.icp_task.insert_one({'_id': ObjectId(TASK), 'name': 'test', 'providers': ['riskbird'], 'api_token': 'test'})
        item = self.adapter.execute('get_query_task', {'task_id': TASK})['items'][0]
        self.assertEqual(item['providers'], ['riskbird'])
        self.assertNotIn('api_token', item)
        for collection in ('system_config', 'policy', 'github_monitor_result', 'scheduler', 'poc', 'fingerprint'):
            with self.assertRaises(ValueError):
                validate_arguments('read_result', {'collection': collection, 'task_id': TASK, 'record_id': TASK})
        with self.assertRaises(ValueError):
            validate_arguments('list_assets', {'collection': 'icp_asset', 'scope_id': SCOPE})

    def test_download_helper_reassembles_and_refuses_overwrite(self):
        from mcp_plugin.download import download
        from mcp_plugin.protocol import handle
        adapter = self.adapter
        class Bridge:
            def send(self, message):
                return handle(message, adapter.execute)
        payload = bytes(range(256)) * 1000
        rid = str(self.db.url.insert_one({'task_id': TASK, 'http_evidence': {
            'response_body_base64': base64.b64encode(payload).decode(), 'truncated': False}}).inserted_id)
        args = {'collection': 'url', 'task_id': TASK, 'record_id': rid, 'kind': 'response_body'}
        with tempfile.TemporaryDirectory(dir=ROOT) as folder:
            target = Path(folder) / 'test.body'
            download(Bridge(), args, target)
            self.assertEqual(target.read_bytes(), payload)
            with self.assertRaises(FileExistsError):
                download(Bridge(), args, target)
            self.assertEqual(target.read_bytes(), payload)
            with self.assertRaises(ValueError):
                download(Bridge(), dict(args, record_id=SCOPE), Path(folder) / 'missing.body')
            self.assertFalse((Path(folder) / 'missing.body').exists())


if __name__ == '__main__':
    unittest.main()
