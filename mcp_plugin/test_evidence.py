"""验证采集阶段证据保存，不对外发起HTTP请求。"""
import ast
import base64
import importlib.util
import json
from pathlib import Path
import tempfile
import types
import unittest
import requests

ROOT = Path(__file__).resolve().parents[1]


def capture_module():
    spec = importlib.util.spec_from_file_location('http_evidence', ROOT / 'backend/app/utils/http_evidence.py')
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class EvidenceTest(unittest.TestCase):
    def test_body_bytes_and_truncation(self):
        response = requests.Response()
        response.status_code, response.reason = 200, 'OK'
        response.url = 'https://test.example/file'
        response.request = requests.Request('GET', response.url).prepare()
        response._content = bytes(range(256))
        response.headers = requests.structures.CaseInsensitiveDict({'Content-Length': '256'})
        result = capture_module().capture_http(response, 100)
        self.assertEqual(base64.b64decode(result['response_body_base64']), response.content[:100])
        self.assertTrue(result['truncated'])
        self.assertIn('GET /file HTTP/1.1', result['request'])
        self.assertIn('200 OK', result['response'])
        result = capture_module().capture_http(response, 1000)
        self.assertFalse(result['truncated'])

    def test_nuclei_keeps_full_engine_output(self):
        tree = ast.parse((ROOT / 'backend/app/services/nuclei_scan.py').read_text())
        cls = next(n for n in tree.body if isinstance(n, ast.ClassDef))
        method = next(n for n in cls.body if isinstance(n, ast.FunctionDef) and n.name == 'dump_result')
        namespace = {'json': json}
        exec(compile(ast.fix_missing_locations(ast.Module(body=[method], type_ignores=[])), 'nuclei', 'exec'), namespace)
        raw = {'template-id': 'test', 'request': 'GET / HTTP/1.1', 'response': 'test' * 5000,
               'extracted-results': ['test'], 'info': {'name': 'test'}}
        with tempfile.TemporaryDirectory(dir=ROOT) as folder:
            path = Path(folder) / 'test.jsonl'
            path.write_text(json.dumps(raw) + '\n')
            result = namespace['dump_result'](types.SimpleNamespace(nuclei_result_path=str(path)))
        self.assertEqual(result[0]['raw_result'], raw)


if __name__ == '__main__':
    unittest.main()
