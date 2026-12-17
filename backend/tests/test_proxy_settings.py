import ast
import os
import re
import shlex
import time
import sys
import types
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch
from urllib.parse import urlparse

import requests


ROOT = Path(__file__).resolve().parents[2]


def load_functions(path, names, namespace):
    # 01：只加载被测函数，测试不依赖数据库、任务队列或正在运行的容器。
    tree = ast.parse((ROOT / path).read_text(encoding="utf-8"))
    nodes = [node for node in tree.body if isinstance(node, ast.FunctionDef) and node.name in names]
    exec(compile(ast.Module(body=nodes, type_ignores=[]), path, "exec"), namespace)
    return namespace


class ProxySettingsTest(unittest.TestCase):
    def setUp(self):
        self.config = SimpleNamespace(
            PROXY_URL="http://general.test:8080",
            GITHUB_PROXY_URL="http://github.test:8081",
            EXTERNAL_COMMAND_PROXY_URL="http://user:pa'ss@command.test:8082",
            NMAP_PROXY_URL="http://nmap.test:8083",
        )
        self.conn = load_functions(
            "backend/app/utils/conn.py",
            {"http_req", "github_http_req", "patch_content"},
            {
                "Config": self.config, "requests": requests, "time": time,
                "UA": "test", "proxies": {}, "CONTENT_CHUNK_SIZE": 1024,
                "ReadTimeout": requests.exceptions.ReadTimeout,
            },
        )

    def capture_proxy(self, callback):
        response = requests.Response()
        response.status_code = 200
        response._content = b"test"
        response._content_consumed = True
        # 02：在发送前捕获 Requests 最终代理，覆盖环境变量合并后的实际行为。
        env = {"HTTP_PROXY": "http://env.test:8000", "HTTPS_PROXY": "http://env.test:8000",
               "ALL_PROXY": "http://all.test:8000", "NO_PROXY": ""}
        with patch.dict(os.environ, env, clear=True), patch.object(
            requests.Session, "send", return_value=response
        ) as send:
            callback()
        return send.call_args.kwargs["proxies"]

    def test_github_proxy_is_independent_of_general_proxy(self):
        proxies = self.capture_proxy(lambda: self.conn["github_http_req"]("https://api.github.com/test"))
        self.assertEqual(self.config.GITHUB_PROXY_URL, proxies["https"])
        self.assertNotIn(self.config.PROXY_URL, proxies.values())

    def test_empty_github_proxy_ignores_general_and_environment_proxies(self):
        self.config.GITHUB_PROXY_URL = ""
        proxies = self.capture_proxy(lambda: self.conn["github_http_req"]("https://api.github.com/test"))
        self.assertFalse(requests.utils.select_proxy("https://api.github.com/test", proxies))

    def test_general_http_requests_keep_general_proxy(self):
        proxies = self.capture_proxy(lambda: self.conn["http_req"]("https://test.invalid/"))
        self.assertEqual(self.config.PROXY_URL, proxies["https"])

    def test_explicit_proxy_is_not_overwritten_by_general_proxy(self):
        proxies = self.capture_proxy(lambda: self.conn["http_req"](
            "https://test.invalid/", proxies={"http": "", "https": "", "all": ""}
        ))
        self.assertFalse(requests.utils.select_proxy("https://test.invalid/", proxies))

    def test_proxy_password_round_trip_and_invalid_addresses(self):
        namespace = load_functions(
            "backend/app/routes/system_config.py",
            {"_mask_connection_url", "_normalize_proxy_url"},
            {"re": re, "urlparse": urlparse, "SECRET_MASK": "********"},
        )
        normalize = namespace["_normalize_proxy_url"]
        current = "http://user:password@test.invalid:8080"
        self.assertEqual(current, normalize(namespace["_mask_connection_url"](current), current))
        self.assertEqual("", normalize("", current))
        for value in ("test.invalid:8080", "http://test.invalid:70000",
                      "http://test.invalid/path", "http://test.invalid/?q=1",
                      "http://user:********@other.invalid:8080"):
            with self.subTest(value=value), self.assertRaises(ValueError):
                normalize(value, current)

    def test_external_tools_receive_only_command_proxy_without_logging_password(self):
        for path, method_name, flag in (
            ("backend/app/services/infoHunter.py", "exec_wih", "--proxy"),
            ("backend/app/services/nuclei_scan.py", "exec_nuclei", "-proxy"),
        ):
            tree = ast.parse((ROOT / path).read_text(encoding="utf-8"))
            method = next(node for cls in tree.body if isinstance(cls, ast.ClassDef)
                          for node in cls.body if isinstance(node, ast.FunctionDef) and node.name == method_name)
            utils, logger = Mock(), Mock()
            namespace = {"Config": self.config, "utils": utils, "logger": logger,
                         "shlex": shlex, "get_env_int": lambda name, default, *args: default}
            exec(compile(ast.Module(body=[method], type_ignores=[]), path, "exec"), namespace)
            instance = SimpleNamespace(
                wih_bin_path="wih", wih_rule_path="rules.yml", wih_result_path="wih.json",
                wih_target_path="targets.txt", nuclei_bin_path="nuclei", nuclei_target_path="targets.txt",
                nuclei_result_path="nuclei.json", nuclei_json_flag="-jsonl",
                nuclei_templates_dir="templates",
                concurrency=1, bulk_size=1, rate_limit=1, _gen_target_file=Mock(),
            )
            for proxy_url in ("http://user:pa'ss@command.test:8082", ""):
                with self.subTest(tool=method_name, configured=bool(proxy_url)):
                    self.config.EXTERNAL_COMMAND_PROXY_URL = proxy_url
                    namespace[method_name](instance)
                    argv = shlex.split(" ".join(utils.exec_system.call_args.args[0]))
                    if proxy_url:
                        self.assertEqual(proxy_url, argv[argv.index(flag) + 1])
                        self.assertNotIn(proxy_url, str(logger.info.call_args))
                    else:
                        self.assertNotIn(flag, argv)
                    self.assertNotIn(self.config.PROXY_URL, argv)

    def test_nmap_proxy_accepts_only_supported_native_addresses(self):
        namespace = load_functions(
            "backend/app/routes/system_config.py", {"_normalize_nmap_proxy_url"},
            {"urlparse": urlparse},
        )
        normalize = namespace["_normalize_nmap_proxy_url"]
        for value in ("http://test.invalid:8080", "socks4://test.invalid:1080", ""):
            self.assertEqual(value, normalize(value))
        for value in ("https://test.invalid:8080", "socks5://test.invalid:1080",
                      "http://user:password@test.invalid:8080", "http://test.invalid",
                      "http://test.invalid:0", "http://test.invalid:70000",
                      "http://test.invalid:8080/path", "http://test.invalid:8080?q=1",
                      "http://test.invalid:8080,http://other.invalid:8080",
                      "http://test.invalid:8080 --test"):
            with self.subTest(value=value), self.assertRaises(ValueError):
                normalize(value)

    def test_nmap_receives_only_its_native_proxy_and_empty_configuration_clears_it(self):
        path = "backend/app/services/portScan.py"
        tree = ast.parse((ROOT / path).read_text(encoding="utf-8"))
        method = next(node for cls in tree.body if isinstance(cls, ast.ClassDef)
                      for node in cls.body if isinstance(node, ast.FunctionDef) and node.name == "run")
        scanner = Mock()
        scanner.all_hosts.return_value = []
        namespace = {"Config": self.config, "nmap": SimpleNamespace(PortScanner=lambda **kwargs: scanner),
                     "logger": Mock(), "shlex": shlex,
                     "resolver": SimpleNamespace(binary=lambda name: "nmap", datadir=lambda name: None)}
        exec(compile(ast.Module(body=[method], type_ignores=[]), path, "exec"), namespace)
        instance = SimpleNamespace(targets="127.0.0.1", ports="12345", nmap_arguments="-sT -n --open -sV -Pn")
        for proxy_url in ("http://nmap.test:8083", "socks4://nmap.test:1080", ""):
            self.config.NMAP_PROXY_URL = proxy_url
            self.assertEqual([], namespace["run"](instance))
            argv = shlex.split(scanner.scan.call_args.kwargs["arguments"])
            if proxy_url:
                self.assertEqual(proxy_url, argv[argv.index("--proxies") + 1])
            else:
                self.assertNotIn("--proxies", argv)
            self.assertNotIn(self.config.EXTERNAL_COMMAND_PROXY_URL, argv)
            self.assertNotIn(self.config.PROXY_URL, argv)
            self.assertIn("-sT", argv)
            self.assertIn("-sV", argv)

    def test_api_saves_reads_and_clears_independent_proxy_fields(self):
        source = ROOT / "backend/app/routes/system_config.py"
        tree = ast.parse(source.read_text(encoding="utf-8"))
        config_class = next(node for node in tree.body if isinstance(node, ast.ClassDef) and node.name == "GeneralConfig")
        config_class.decorator_list = []
        config_class.bases = []
        for method in config_class.body:
            if isinstance(method, ast.FunctionDef):
                method.decorator_list = []
        namespace = load_functions(
            "backend/app/routes/system_config.py",
            {"_mask_connection_url", "_normalize_proxy_url", "_normalize_nmap_proxy_url", "_mask_secret", "_mask_nested"},
            {"re": re, "urlparse": urlparse, "os": os, "SECRET_MASK": "********",
             "SENSITIVE_KEYS": ("key", "token", "password", "secret", "cookie", "webhook"),
             "get_wih_rule_settings": lambda path: ({}, []), "logger": Mock()},
        )
        exec(compile(ast.Module(body=[config_class], type_ignores=[]), str(source), "exec"), namespace)

        class ConfigValues(SimpleNamespace):
            def __getattr__(self, name):
                return ""

        config = ConfigValues(PROXY_URL="", COMPANY_QUERY_PROXY_URL="",
                              EXTERNAL_COMMAND_PROXY_URL="", GITHUB_PROXY_URL="", NMAP_PROXY_URL="")
        collection = Mock()
        config_module = types.ModuleType("app.config")
        config_module.Config = config
        config_module.clear_system_config_cache = Mock()
        conn_module = types.ModuleType("app.utils.conn")
        conn_module.conn_db = Mock(return_value=collection)
        flask_module = types.ModuleType("flask")
        flask_module.request = SimpleNamespace(json={})
        fields = ("proxy_url", "company_query_proxy_url", "external_command_proxy_url", "github_proxy_url", "nmap_proxy_url")
        values = {key: f"http://user:password{index}@test.invalid:{8080 + index}"
                  for index, key in enumerate(fields)}
        values["nmap_proxy_url"] = "socks4://test.invalid:1080"
        with patch.dict(sys.modules, {"app.config": config_module, "app.utils.conn": conn_module, "flask": flask_module}):
            api = namespace["GeneralConfig"]()
            flask_module.request.json = values
            self.assertEqual(200, api.post()["code"])
            self.assertEqual(values, collection.update_one.call_args.args[1]["$set"])
            config_module.clear_system_config_cache.assert_called_once()
            for key, value in values.items():
                setattr(config, key.upper(), value)
            masked = api.get()["data"]
            for key in fields:
                self.assertNotIn("password", masked[key])
            flask_module.request.json = {key: masked[key] for key in fields}
            self.assertEqual(200, api.post()["code"])
            self.assertEqual(values, collection.update_one.call_args.args[1]["$set"])
            flask_module.request.json = {key: "" for key in fields}
            self.assertEqual(200, api.post()["code"])
            self.assertEqual(dict.fromkeys(fields, ""), collection.update_one.call_args.args[1]["$set"])
            collection.reset_mock()
            flask_module.request.json = {"github_proxy_url": "http://test.invalid/path"}
            self.assertEqual(400, api.post()["code"])
            collection.update_one.assert_not_called()
            flask_module.request.json = {"nmap_proxy_url": "http://user:password@test.invalid:8080"}
            self.assertEqual(400, api.post()["code"])
            collection.update_one.assert_not_called()


if __name__ == "__main__":
    unittest.main()
