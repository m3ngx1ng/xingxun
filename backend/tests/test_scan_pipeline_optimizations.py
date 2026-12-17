import importlib.util
import io
import requests
import sys
import types
import unittest
from pathlib import Path
from unittest.mock import patch


ROOT = Path(__file__).resolve().parents[2]


def load_module(name, relative_path, modules=None):
    path = ROOT / relative_path
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    with patch.dict(sys.modules, modules or {}):
        spec.loader.exec_module(module)
    return module


class FakeDomainCollection:
    def __init__(self):
        self.updates = []
        self.existing = None

    def find_one(self, query, projection=None):
        return self.existing

    def update_one(self, query, update, upsert=False):
        self.updates.append((query, update, upsert))

    def update_many(self, query, update):
        self.updates.append((query, update, False))


class ScanPipelineOptimizationTest(unittest.TestCase):
    @staticmethod
    def load_shodan_plugin(api_status=200, api_key="", geonet_answers=None):
        calls = []

        class Logger:
            def __init__(self):
                self.messages = []

            def _record(self, message, *args):
                if args:
                    message = message % args
                self.messages.append(message)

            debug = _record
            info = _record
            warning = _record
            error = _record

        logger = Logger()

        class Response:
            def __init__(self, status_code, data):
                self.status_code = status_code
                self.data = data

            def json(self):
                return self.data

        def http_req(url, **kwargs):
            calls.append((url, kwargs))
            if "geonet.shodan.io" in url:
                return Response(200, {
                    "answers": (
                        [{"type": "A", "value": "8.8.8.8"}]
                        if geonet_answers is None else geonet_answers
                    ),
                })
            if "internetdb.shodan.io" in url:
                return Response(200, {
                    "ip": "8.8.8.8",
                    "hostnames": ["free.example.com", "other.test"],
                    "ports": [53, 443],
                    "vulns": [],
                })
            if "api.shodan.io" in url:
                return Response(api_status, {
                    "matches": [{
                        "hostnames": ["api.example.com"],
                        "domains": ["deep.example.com", "unrelated.test"],
                    }],
                })
            raise AssertionError("未预期的URL: {}".format(url))

        class DNSQueryBase:
            def __init__(self):
                self.source_name = None
                self.enabled_by_default = True
                self.allow_partial_config = False
                self.logger = logger

            def query(self, target):
                return sorted({
                    domain.lower() for domain in self.sub_domains(target)
                    if domain.lower().endswith("." + target)
                })

        utils_module = types.SimpleNamespace(
            get_logger=lambda: logger,
            get_ip=lambda target, attempts=2: [],
            http_req=http_req,
        )
        app_module = types.ModuleType("app")
        app_module.utils = utils_module
        app_module.__path__ = []
        services_module = types.ModuleType("app.services")
        services_module.__path__ = []
        dns_module = types.ModuleType("app.services.dns_query")
        http_response = load_module(
            "shodan_http_response_test_{}_{}".format(
                api_status, bool(api_key)
            ),
            "backend/app/utils/http_response.py",
        )
        dns_module.DNSQueryBase = DNSQueryBase

        module = load_module(
            "shodan_plugin_test_{}_{}".format(api_status, bool(api_key)),
            "backend/app/services/dns_query_plugin/shodan.py",
            {
                "app": app_module,
                "app.services": services_module,
                "app.services.dns_query": dns_module,
                "app.utils.http_response": http_response,
            },
        )
        plugin = module.Query()
        plugin.init_key(api_key=api_key, max_ips=3, max_page=1)
        return plugin, logger, calls

    def test_shodan_free_step_runs_without_api_key(self):
        plugin, logger, calls = self.load_shodan_plugin(api_key="")

        self.assertEqual(["free.example.com"], plugin.query("example.com"))
        self.assertFalse(any("api.shodan.io" in url for url, _ in calls))
        self.assertTrue(any("API Key未配置" in item for item in logger.messages))

    def test_shodan_free_step_reuses_previously_resolved_public_ips(self):
        plugin, logger, calls = self.load_shodan_plugin(
            api_key="",
            geonet_answers=[],
        )
        plugin.set_known_ips(["1.1.1.1", "127.0.0.1", "1.1.1.1"])

        self.assertEqual(["free.example.com"], plugin.query("example.com"))
        self.assertTrue(any(
            url.endswith("/1.1.1.1")
            for url, _ in calls
            if "internetdb.shodan.io" in url
        ))
        self.assertTrue(any("复用前序DNS结果" in item for item in logger.messages))

    def test_shodan_api_results_merge_after_free_step(self):
        plugin, _logger, calls = self.load_shodan_plugin(api_key="test-key")

        self.assertEqual(
            ["api.example.com", "deep.example.com", "free.example.com"],
            plugin.query("example.com"),
        )
        api_calls = [kwargs for url, kwargs in calls if "api.shodan.io" in url]
        self.assertEqual(1, len(api_calls))
        self.assertEqual("test-key", api_calls[0]["params"]["key"])

    def test_shodan_api_failure_keeps_free_results(self):
        plugin, logger, _calls = self.load_shodan_plugin(
            api_status=401,
            api_key="invalid-key",
        )

        self.assertEqual(["free.example.com"], plugin.query("example.com"))
        self.assertTrue(any("HTTP 401" in item for item in logger.messages))

    def test_dns_plugin_enable_config_is_not_mutated(self):
        config = {"disabled": {"enable": False}}
        logger = types.SimpleNamespace(
            debug=lambda *args, **kwargs: None,
            info=lambda *args, **kwargs: None,
            warning=lambda *args, **kwargs: None,
            error=lambda *args, **kwargs: None,
        )
        utils_module = types.SimpleNamespace(get_logger=lambda: logger)
        app_module = types.ModuleType("app")
        app_module.utils = utils_module
        app_module.__path__ = []
        config_module = types.ModuleType("app.config")
        config_module.Config = type(
            "Config",
            (),
            {"QUERY_PLUGIN_CONFIG": config, "DOMAIN_MAX_LEN": 253},
        )
        resource_module = types.ModuleType("app.utils.resource_control")
        resource_module.clamp_concurrency = lambda value, **kwargs: value
        http_response = load_module(
            "dns_query_config_http_response_test",
            "backend/app/utils/http_response.py",
        )
        module = load_module(
            "dns_query_config_test",
            "backend/app/services/dns_query.py",
            {
                "app": app_module,
                "app.config": config_module,
                "app.utils.http_response": http_response,
                "app.utils.resource_control": resource_module,
            },
        )

        plugin = types.SimpleNamespace(
            source_name="disabled",
            enabled_by_default=True,
            allow_partial_config=False,
            query=lambda target: (_ for _ in ()).throw(
                AssertionError("禁用插件不应执行")
            ),
        )
        self.assertEqual(("disabled", []), module.run_plugin(plugin, "example.com"))
        self.assertEqual(("disabled", []), module.run_plugin(plugin, "example.com"))
        self.assertEqual({"disabled": {"enable": False}}, config)

        config["shodan"] = {}
        shodan_plugin = types.SimpleNamespace(
            source_name="shodan",
            enabled_by_default=False,
            allow_partial_config=True,
            query=lambda target: (_ for _ in ()).throw(
                AssertionError("空配置不应隐式启用Shodan")
            ),
        )
        self.assertEqual(
            ("shodan", []),
            module.run_plugin(shodan_plugin, "example.com"),
        )

    def test_npoc_plugin_filter_generates_valid_regex(self):
        module = load_module(
            "npoc_filter_test",
            "backend/xingxun-npoc/xing/utils/filter.py",
        )

        self.assertTrue(module.pattern_match("tomcat", "Apache_Tomcat_Poc"))
        self.assertFalse(module.pattern_match("weblogic", "Apache_Tomcat_Poc"))
        self.assertNotIn(r"\Z(?", module.translate("tomcat"))

    def test_url_result_retains_failed_candidate_without_mongo_field_conflict(self):
        collection = FakeDomainCollection()
        utils_module = types.SimpleNamespace(
            domain_parsed=lambda url: {"fld": "example.com"},
            conn_db=lambda name: collection,
        )
        app_module = types.ModuleType("app")
        app_module.utils = utils_module
        module = load_module(
            "url_result_test",
            "backend/app/services/urlResult.py",
            {"app": app_module},
        )

        module.save_url_result(
            "task-1",
            "https://www.example.com/admin",
            "search_engine",
            page_data=None,
            fetch_message="GET抓取失败",
        )

        _, update, upsert = collection.updates[0]
        self.assertTrue(upsert)
        self.assertNotIn("source", update["$set"])
        self.assertEqual("search_engine", update["$setOnInsert"]["source"])
        self.assertEqual("search_engine", update["$addToSet"]["sources"])
        self.assertTrue(update["$set"]["fetch_failed"])

    def test_url_result_does_not_downgrade_successful_record(self):
        collection = FakeDomainCollection()
        collection.existing = {
            "fetch_failed": False,
            "status_code": 200,
            "sources": ["site_spider"],
        }
        utils_module = types.SimpleNamespace(
            domain_parsed=lambda url: {"fld": "example.com"},
            conn_db=lambda name: collection,
        )
        app_module = types.ModuleType("app")
        app_module.utils = utils_module
        module = load_module(
            "url_result_no_downgrade_test",
            "backend/app/services/urlResult.py",
            {"app": app_module},
        )

        module.save_url_result(
            "task-1",
            "https://www.example.com/admin",
            "search_engine",
        )

        _, update, upsert = collection.updates[0]
        self.assertFalse(upsert)
        self.assertEqual(
            {"$addToSet": {"sources": "search_engine"}},
            update,
        )

    def test_search_engine_keeps_distinct_urls_and_scopes_exactly(self):
        logger = types.SimpleNamespace(
            debug=lambda *args, **kwargs: None,
            info=lambda *args, **kwargs: None,
            warning=lambda *args, **kwargs: None,
            exception=lambda *args, **kwargs: None,
        )
        utils_module = types.SimpleNamespace(
            get_logger=lambda: logger,
            normal_url=lambda url: url,
        )
        app_module = types.ModuleType("app")
        app_module.utils = utils_module
        pyquery_module = types.ModuleType("pyquery")
        pyquery_module.PyQuery = lambda html: None
        module = load_module(
            "search_engine_unique_test",
            "backend/app/services/searchEngines.py",
            {"app": app_module, "pyquery": pyquery_module},
        )

        urls = module._unique_urls([
            "https://example.com/user/1",
            "https://example.com/user/2",
            "https://example.com/user/1",
        ])

        self.assertEqual(2, len(urls))
        self.assertTrue(module._url_in_domain("https://api.example.com/a", "example.com"))
        self.assertFalse(module._url_in_domain("https://evil-example.com/a", "example.com"))

    def test_360_cookie_is_not_sent_to_direct_target_url(self):
        class Link:
            def attr(self, name):
                if name == "data-url":
                    return "https://www.example.com/admin"
                return None

        class Selection:
            def items(self):
                return [Link()]

        class Dom:
            def __call__(self, selector):
                return Selection()

        logger = types.SimpleNamespace(
            debug=lambda *args, **kwargs: None,
            info=lambda *args, **kwargs: None,
            warning=lambda *args, **kwargs: None,
            exception=lambda *args, **kwargs: None,
        )

        def unexpected_request(*args, **kwargs):
            raise AssertionError("不应在范围校验前请求目标URL")

        utils_module = types.SimpleNamespace(
            get_logger=lambda: logger,
            normal_url=lambda url: url,
            http_req=unexpected_request,
        )
        app_module = types.ModuleType("app")
        app_module.utils = utils_module
        config_module = types.ModuleType("app.config")
        config_module.Config = type(
            "Config",
            (),
            {"SO_SEARCH_COOKIE": "secret", "BING_SEARCH_COOKIE": ""},
        )
        pyquery_module = types.ModuleType("pyquery")
        pyquery_module.PyQuery = lambda html: Dom()
        module = load_module(
            "search_engine_cookie_test",
            "backend/app/services/searchEngines.py",
            {
                "app": app_module,
                "app.config": config_module,
                "pyquery": pyquery_module,
            },
        )

        with patch.dict(sys.modules, {
            "app": app_module,
            "app.config": config_module,
        }):
            search = module.SoSearch("site:example.com", page_num=1)
            self.assertEqual(
                ["https://www.example.com/admin"],
                search.match_urls("<html></html>"),
            )

    def test_360_prefers_browser_data_mdurl_target(self):
        class Link:
            def attr(self, name):
                return {
                    "data-mdurl": "https://blog.example.com/posts/3/",
                    "href": "https://www.so.com/link?m=wrapped",
                }.get(name)

        class Selection:
            def items(self):
                return [Link()]

        class Dom:
            def __call__(self, selector):
                return Selection()

        logger = types.SimpleNamespace(
            debug=lambda *args, **kwargs: None,
            info=lambda *args, **kwargs: None,
            warning=lambda *args, **kwargs: None,
            exception=lambda *args, **kwargs: None,
        )
        app_module = types.ModuleType("app")
        app_module.utils = types.SimpleNamespace(
            get_logger=lambda: logger,
            normal_url=lambda url: url,
        )
        config_module = types.ModuleType("app.config")
        config_module.Config = type(
            "Config",
            (),
            {
                "SO_SEARCH_COOKIE": "",
                "BING_SEARCH_COOKIE": "",
                "SEARCH_ENGINE_USER_AGENT": "",
            },
        )
        pyquery_module = types.ModuleType("pyquery")
        pyquery_module.PyQuery = lambda html: Dom()
        module = load_module(
            "search_engine_mdurl_test",
            "backend/app/services/searchEngines.py",
            {
                "app": app_module,
                "app.config": config_module,
                "pyquery": pyquery_module,
            },
        )
        with patch.dict(sys.modules, {"app": app_module, "app.config": config_module}):
            search = module.SoSearch("site:example.com", page_num=1)
            self.assertEqual(
                ["https://blog.example.com/posts/3/"],
                search.match_urls("<html></html>"),
            )

    def test_360_follows_real_next_page_links_with_session_context(self):
        source = (
            ROOT / "backend" / "app" / "services" / "searchEngines.py"
        ).read_text(encoding="utf-8")
        so_start = source.index("class SoSearch")
        bing_start = source.index("class BingSearch")
        so_source = source[so_start:bing_start]
        self.assertIn('dom("#snext").attr("href")', so_source)
        self.assertIn("self.next_page_url", so_source)
        self.assertIn("session=self.session", so_source)
        self.assertIn('headers["Referer"] = self.current_page_url', so_source)
        self.assertIn("连续2页无新增域内URL", so_source)
        self.assertNotIn("page=page", so_source)

    def test_bing_follows_real_next_page_links_with_session_context(self):
        source = (
            ROOT / "backend" / "app" / "services" / "searchEngines.py"
        ).read_text(encoding="utf-8")
        self.assertIn('dom("a.sb_pagN").attr("href")', source)
        self.assertIn("self.next_page_url", source)
        self.assertIn("session=self.session", source)
        self.assertIn('headers["Referer"] = self.current_page_url', source)
        self.assertNotIn("page=(page - 1) * 10 + 1", source)

    def test_web_analyze_timeout_exceeds_browser_timeout_and_reaps_process_group(self):
        service_source = (
            ROOT / "backend" / "app" / "services" / "webAnalyze.py"
        ).read_text(encoding="utf-8")
        driver_source = (
            ROOT / "backend" / "app" / "tools" / "driver_pptr.js"
        ).read_text(encoding="utf-8")

        self.assertIn("WEB_ANALYZE_TIMEOUT = 45", service_source)
        self.assertIn("start_new_session=True", service_source)
        self.assertIn("os.killpg(process.pid, signal.SIGTERM)", service_source)
        self.assertNotIn("get_cpu_capacity", service_source)
        self.assertIn("timeout: 30000", driver_source)
        self.assertIn("await browser.close()", driver_source)
        self.assertNotIn("process.exit(0)", driver_source)

    def test_massdns_checks_exit_status_and_uses_configured_concurrency(self):
        source = (
            ROOT / "backend" / "app" / "services" / "massdns.py"
        ).read_text(encoding="utf-8")
        self.assertIn("completed.returncode != 0", source)
        self.assertIn("MassDNS执行成功但没有生成结果文件", source)
        self.assertIn("MassDNS返回空结果", source)
        self.assertIn("self.concurrent = clamp_int(concurrent, 100, 1, 5000)", source)
        self.assertNotIn("get_cpu_capacity", source)
        self.assertNotIn("MassDNS并发已按容器CPU", source)
        self.assertIn("self.domain_count = cnt", source)
        self.assertIn("self.domain_count,", source)
        self.assertNotIn("len(self.domains),", source)
        self.assertIn("finally:\n            self._delete_file()", source)

    def test_massdns_empty_result_accepts_generator_input(self):
        logger = types.SimpleNamespace(
            info=lambda *args, **kwargs: None,
            warning=lambda *args, **kwargs: None,
        )
        app_module = types.ModuleType("app")
        utils_module = types.SimpleNamespace(
            get_logger=lambda: logger,
            random_choices=lambda: "fixed",
        )
        app_module.utils = utils_module
        config_module = types.ModuleType("app.config")
        config_module.Config = type("Config", (), {})
        resource_module = types.ModuleType("app.utils.resource_control")
        resource_module.clamp_int = (
            lambda value, default, minimum, maximum: max(
                minimum, min(int(value), maximum)
            )
        )
        module = load_module(
            "massdns_generator_test",
            "backend/app/services/massdns.py",
            {
                "app": app_module,
                "app.config": config_module,
                "app.utils": utils_module,
                "app.utils.resource_control": resource_module,
            },
        )

        domains = (name for name in ["a.example.com", "b.example.com"])
        scanner = module.MassDNS(
            domains=domains,
            mass_dns_bin="massdns",
            dns_server="resolvers.txt",
            tmp_dir="/tmp",
            concurrent=300,
        )
        with patch(
            "builtins.open",
            side_effect=[io.StringIO(), io.StringIO("")],
        ), patch.object(module.os.path, "exists", return_value=True):
            scanner.domain_write()
            self.assertEqual(2, scanner.domain_count)
            self.assertEqual([], scanner.parse_mass_dns_output())

    def test_all_builtin_fingerprint_rules_parse(self):
        import json

        expression_module = load_module(
            "fingerprint_expression_validation_test",
            "backend/app/services/expr.py",
            {
                "app.utils": types.SimpleNamespace(
                    get_logger=lambda: types.SimpleNamespace(
                        error=lambda *args, **kwargs: None
                    )
                )
            },
        )
        rules = json.loads((
            ROOT / "backend" / "app" / "dicts" / "webapp.json"
        ).read_text(encoding="utf-8"))
        errors = []
        for name, detail in rules.items():
            expression = detail.get("fofa_rule", "")
            if not expression:
                continue
            try:
                expression_module.parse_expression(expression)
            except Exception as exc:
                errors.append((name, str(exc)))
        self.assertEqual([], errors)

        phpmyadmin_rule = rules["phpMyAdmin"]["fofa_rule"]
        self.assertTrue(expression_module.evaluate(phpmyadmin_rule, {
            "body": "window.PMA_VERSION='5.2'",
            "header": "",
            "title": "",
            "icon_hash": "",
        }))
        self.assertFalse(expression_module.evaluate(phpmyadmin_rule, {
            "body": "", "header": "", "title": "",
            "icon_hash": "",
        }))

    def test_file_leak_uses_bounded_site_scheduler_and_time_budget(self):
        source = (
            ROOT / "backend" / "app" / "services" / "fileLeak.py"
        ).read_text(encoding="utf-8")
        common_task_source = (
            ROOT / "backend" / "app" / "services" / "commonTask.py"
        ).read_text(encoding="utf-8")
        self.assertIn("ThreadPoolExecutor(max_workers=site_concurrency)", source)
        self.assertIn("XINGXUN_FILE_LEAK_SITE_CONCURRENCY", source)
        self.assertIn("XINGXUN_FILE_LEAK_SITE_TIMEOUT", source)
        self.assertIn("map_url.setdefault(site, set()).update", source)
        self.assertIn("page.scan_site = target", source)
        self.assertIn("sites = sorted(self.poc_sites)", common_task_source)
        self.assertIn("services.file_leak(\n            sites,", common_task_source)
        self.assertNotIn("for site in self.poc_sites:", common_task_source)
        self.assertIn("if self.max_seconds > 0 else None", source)
        self.assertIn("默认0表示不限制并完整扫描", (
            ROOT / "backend" / "app" / "utils" / "performance_config.py"
        ).read_text(encoding="utf-8"))
        self.assertIn("if self.budget_exhausted():", source)

    def test_search_query_templates_keep_defaults_and_support_custom_lines(self):
        logger = types.SimpleNamespace(
            debug=lambda *args, **kwargs: None,
            info=lambda *args, **kwargs: None,
            warning=lambda *args, **kwargs: None,
            exception=lambda *args, **kwargs: None,
        )
        app_module = types.ModuleType("app")
        app_module.utils = types.SimpleNamespace(
            get_logger=lambda: logger,
            normal_url=lambda url: url,
        )
        pyquery_module = types.ModuleType("pyquery")
        pyquery_module.PyQuery = lambda html: None
        module = load_module(
            "search_engine_template_test",
            "backend/app/services/searchEngines.py",
            {"app": app_module, "pyquery": pyquery_module},
        )

        defaults = module._query_templates("", module.DEFAULT_SO_QUERY_TEMPLATES)
        self.assertEqual('site:"{domain}"', defaults[0])
        templates = module._query_templates(
            "site:{domain}\nsite:{domain} admin\ninvalid",
            module.DEFAULT_BING_QUERY_TEMPLATES,
        )
        self.assertEqual(["site:{domain}", "site:{domain} admin"], templates)
        self.assertEqual("site:example.com admin", (
            module._build_query(templates[1], "example.com")
        ))

    def test_search_engine_executes_every_template_after_failure_or_empty_result(self):
        logger = types.SimpleNamespace(
            debug=lambda *args, **kwargs: None,
            info=lambda *args, **kwargs: None,
            warning=lambda *args, **kwargs: None,
            exception=lambda *args, **kwargs: None,
        )
        app_module = types.ModuleType("app")
        app_module.utils = types.SimpleNamespace(
            get_logger=lambda: logger,
            normal_url=lambda url: url,
        )
        config_module = types.ModuleType("app.config")
        config_module.Config = type(
            "Config",
            (),
            {
                "SO_SEARCH_QUERY_TEMPLATES": (
                    "site:{domain} first\n"
                    "site:{domain} second\n"
                    "site:{domain} third"
                ),
            },
        )
        pyquery_module = types.ModuleType("pyquery")
        pyquery_module.PyQuery = lambda html: None
        module = load_module(
            "search_engine_all_templates_test",
            "backend/app/services/searchEngines.py",
            {
                "app": app_module,
                "app.config": config_module,
                "pyquery": pyquery_module,
            },
        )
        calls = []

        class FakeSoSearch:
            def __init__(self, keyword, page_num, target_domain):
                calls.append((keyword, page_num, target_domain))
                self.keyword = keyword

            def run(self):
                if self.keyword.endswith("first"):
                    raise RuntimeError("temporary failure")
                if self.keyword.endswith("second"):
                    return []
                return ["https://www.example.com/third"]

        module.SoSearch = FakeSoSearch
        with patch.dict(sys.modules, {
            "app": app_module,
            "app.config": config_module,
        }), patch.object(module.time, "sleep", return_value=None):
            urls = module.so_search("example.com", page_num=4)

        self.assertEqual(3, len(calls))
        self.assertEqual([4, 4, 4], [call[1] for call in calls])
        self.assertEqual(["https://www.example.com/third"], urls)

    def test_fingerprint_sanitizer_removes_only_proven_generic_or_clauses(self):
        module = load_module(
            "app.services.fingerprint",
            "backend/app/services/fingerprint.py",
            {
                "app": types.ModuleType("app"),
                "app.services": types.ModuleType("app.services"),
                "app.services.expr": types.SimpleNamespace(
                    parse_expression=lambda value: value,
                    evaluate_expression=lambda parsed, variables: False,
                )
            },
        )
        cleaned, removed = module.sanitize_fingerprint_rule(
            'body="generator" || body="wp-content/"'
        )
        self.assertEqual('body="wp-content/"', cleaned)
        self.assertEqual(['body="generator"'], removed)

        combined = 'body="generator" && body="Typecho"'
        self.assertEqual(
            (combined, []),
            module.sanitize_fingerprint_rule(combined),
        )
        self.assertEqual(
            ('', ['header="Content-Type: application/json"']),
            module.sanitize_fingerprint_rule(
                'header="Content-Type: application/json"'
            ),
        )
        cache_source = (
            ROOT / "backend" / "app" / "services" / "fingerprint_cache.py"
        ).read_text(encoding="utf-8")
        self.assertIn(
            "conn_db('fingerprint').delete_one({'_id': rule.get('_id')})",
            cache_source,
        )

    def test_new_scan_defaults_skip_cdn_and_warn_for_single_cpu_heavy_policy(self):
        domain_source = (
            ROOT / "backend" / "app" / "tasks" / "domain.py"
        ).read_text(encoding="utf-8")
        policy_source = (
            ROOT / "frontend" / "src" / "views" / "PolicyDetail.vue"
        ).read_text(encoding="utf-8")
        self.assertIn('self.skip_scan_cdn_ip = True', domain_source)
        self.assertIn(
            'self.options.get("skip_scan_cdn_ip", True)',
            domain_source,
        )
        self.assertIn('get_cpu_capacity() <= 1', domain_source)
        self.assertIn('端口阶段可能耗时很长', domain_source)
        self.assertIn('skip_scan_cdn_ip: true', policy_source)

    def test_domain_stage_failures_are_not_hidden(self):
        domain_source = (
            ROOT / "backend" / "app" / "tasks" / "domain.py"
        ).read_text(encoding="utf-8")
        self.assertNotIn(
            "域名爆破阶段失败，已跳过并继续其他情报源",
            domain_source,
        )
        self.assertNotIn(
            "DNS智能生成阶段失败，已跳过并继续后续扫描",
            domain_source,
        )
        scheduler_source = (
            ROOT / "backend" / "app" / "tasks" / "scheduler.py"
        ).read_text(encoding="utf-8")
        self.assertIn("failed_stage", scheduler_source)
        self.assertIn("error_msg", scheduler_source)
        self.assertIn("update_stage_error(failed_stage, e)", scheduler_source)

    def test_init_data_migrates_only_known_broken_fingerprint(self):
        source = (ROOT / "backend" / "init_data.sh").read_text(
            encoding="utf-8"
        )
        self.assertIn('data.get("phpMyAdmin")', source)
        self.assertIn('os.replace(temp_path, path)', source)
        self.assertNotIn('cp -f /code/backend/app/dicts/webapp.json', source)

    def test_crtsh_empty_response_retries_without_json_error(self):
        class Logger:
            def __init__(self):
                self.messages = []

            def info(self, message, *args):
                self.messages.append(message % args if args else message)

            def warning(self, message, *args):
                self.messages.append(message % args if args else message)

        class Response:
            status_code = 200
            text = ""
            headers = {}

        logger = Logger()
        utils_module = types.SimpleNamespace(
            http_req=lambda *args, **kwargs: Response(),
        )
        app_module = types.ModuleType("app")
        app_module.utils = utils_module
        services_module = types.ModuleType("app.services")
        services_module.__path__ = []
        dns_module = types.ModuleType("app.services.dns_query")

        class DNSQueryBase:
            def __init__(self):
                self.logger = logger

        dns_module.DNSQueryBase = DNSQueryBase
        module = load_module(
            "crtsh_empty_response_test",
            "backend/app/services/dns_query_plugin/crtsh.py",
            {
                "app": app_module,
                "app.services": services_module,
                "app.services.dns_query": dns_module,
            },
        )
        with patch.object(module.time, "sleep", return_value=None):
            self.assertEqual([], module.Query().sub_domains("example.com"))
        self.assertTrue(any("连续3次查询失败" in item for item in logger.messages))

    def test_hunter_empty_or_html_response_is_warning_not_json_decode_error(self):
        class Logger:
            def __init__(self):
                self.messages = []

            def _record(self, message, *args):
                self.messages.append(message % args if args else message)

            debug = _record
            info = _record
            warning = _record
            error = _record

        class Response:
            status_code = 200
            text = "<html>gateway error</html>"
            headers = {"Content-Type": "text/html"}

            def json(self):
                raise ValueError("Expecting value: line 1 column 1")

        logger = Logger()
        utils_module = types.SimpleNamespace(
            get_logger=lambda: logger,
            http_req=lambda *args, **kwargs: Response(),
            is_valid_domain=lambda value: True,
            check_domain_black=lambda value: False,
            domain_parsed=lambda value: True,
        )
        app_module = types.ModuleType("app")
        app_module.utils = utils_module
        app_module.__path__ = []
        config_module = types.ModuleType("app.config")
        config_module.Config = type("Config", (), {"DOMAIN_MAX_LEN": 253})
        services_module = types.ModuleType("app.services")
        services_module.__path__ = []
        http_response = load_module(
            "hunter_http_response_test",
            "backend/app/utils/http_response.py",
        )
        dns_module = load_module(
            "hunter_dns_query_test",
            "backend/app/services/dns_query.py",
            {
                "app": app_module,
                "app.config": config_module,
                "app.utils.http_response": http_response,
                "app.utils.resource_control": types.SimpleNamespace(
                    clamp_concurrency=lambda *args, **kwargs: 1
                ),
            },
        )
        hunter = load_module(
            "hunter_invalid_json_test",
            "backend/app/services/dns_query_plugin/hunter_qax.py",
            {
                "app": app_module,
                "app.services": services_module,
                "app.services.dns_query": dns_module,
                "app.utils.http_response": http_response,
            },
        )
        plugin = hunter.Query()
        plugin.init_key(api_key="test-key", page_size=10, max_page=1)

        self.assertEqual([], plugin.query("example.com"))
        self.assertTrue(any(
            "返回内容不是JSON" in item and "Content-Type: text/html" in item
            for item in logger.messages
        ))
        self.assertFalse(any("Expecting value" in item for item in logger.messages))

    def test_hunter_keeps_valid_results_when_later_page_fails(self):
        class Logger:
            def __init__(self):
                self.messages = []

            def _record(self, message, *args):
                self.messages.append(message % args if args else message)

            debug = _record
            info = _record
            warning = _record
            error = _record

        class Response:
            status_code = 200
            headers = {"Content-Type": "application/json"}

            def __init__(self, data=None, html=""):
                self.data = data
                self.text = html or "{}"

            def json(self):
                if self.data is None:
                    raise ValueError("invalid json")
                return self.data

        logger = Logger()
        calls = []

        def http_req(*args, **kwargs):
            calls.append(kwargs["params"]["page"])
            if len(calls) == 1:
                return Response({
                    "code": 200,
                    "data": {
                        "arr": [
                            {"domain": "www.example.com"},
                            {"domain": "api.example.com"},
                        ],
                        "total": 4,
                    },
                })
            response = Response(html="<html>temporary error</html>")
            response.headers = {"Content-Type": "text/html"}
            return response

        class DNSQueryBase:
            def __init__(self):
                self.logger = logger

        utils_module = types.SimpleNamespace(http_req=http_req)
        app_module = types.ModuleType("app")
        app_module.utils = utils_module
        app_module.__path__ = []
        services_module = types.ModuleType("app.services")
        services_module.__path__ = []
        dns_module = types.ModuleType("app.services.dns_query")
        dns_module.DNSQueryBase = DNSQueryBase
        http_response = load_module(
            "hunter_partial_http_response_test",
            "backend/app/utils/http_response.py",
        )
        hunter = load_module(
            "hunter_partial_result_test",
            "backend/app/services/dns_query_plugin/hunter_qax.py",
            {
                "app": app_module,
                "app.services": services_module,
                "app.services.dns_query": dns_module,
                "app.utils.http_response": http_response,
            },
        )
        plugin = hunter.Query()
        plugin.init_key(api_key="test-key", page_size=2, max_page=3)

        with patch.object(hunter.time, "sleep", return_value=None):
            results = plugin.sub_domains("example.com")

        self.assertEqual(
            {"www.example.com", "api.example.com"}, set(results)
        )
        self.assertEqual([1, 2], calls)
        self.assertTrue(any(
            "第2页失败" in item and "保留前1页结果" in item
            for item in logger.messages
        ))

    def test_dns_json_plugins_use_guarded_response_parser(self):
        guarded_plugins = (
            "alienvault.py", "certspotter.py", "chaos.py",
            "hunter_qax.py", "quake_360.py", "securitytrails.py",
            "shodan.py", "virustotal.py", "zoomeye.py",
        )
        for filename in guarded_plugins:
            source = (
                ROOT / "backend" / "app" / "services" /
                "dns_query_plugin" / filename
            ).read_text(encoding="utf-8")
            self.assertIn("response_json", source, filename)
            if filename != "shodan.py":
                self.assertNotIn(".json()", source, filename)

    def test_search_engine_headers_accept_cookie_prefix_and_user_agent(self):
        logger = types.SimpleNamespace(warning=lambda *args, **kwargs: None)
        app_module = types.ModuleType("app")
        app_module.utils = types.SimpleNamespace(get_logger=lambda: logger)
        config_module = types.ModuleType("app.config")
        config_module.Config = type(
            "Config",
            (),
            {"SEARCH_ENGINE_USER_AGENT": "Browser/1.0"},
        )
        pyquery_module = types.ModuleType("pyquery")
        pyquery_module.PyQuery = lambda html: None
        module = load_module(
            "search_engine_headers_test",
            "backend/app/services/searchEngines.py",
            {"app": app_module, "app.config": config_module, "pyquery": pyquery_module},
        )
        with patch.dict(sys.modules, {"app": app_module, "app.config": config_module}):
            headers = module._search_headers("Cookie: sid=abc")
            self.assertEqual("Browser/1.0", headers["User-Agent"])
            self.assertEqual("sid=abc", headers["Cookie"])

    def test_search_engine_only_follows_trusted_https_redirects(self):
        logger = types.SimpleNamespace(
            info=lambda *args, **kwargs: None,
            warning=lambda *args, **kwargs: None,
            debug=lambda *args, **kwargs: None,
            exception=lambda *args, **kwargs: None,
        )
        responses = [
            types.SimpleNamespace(
                status_code=301,
                headers={"Location": "https://www.bing.com/search?q=test"},
            ),
            types.SimpleNamespace(status_code=200, headers={}),
        ]
        requested = []

        def http_req(url, **kwargs):
            requested.append((url, kwargs["headers"].get("Cookie")))
            return responses.pop(0)

        app_module = types.ModuleType("app")
        app_module.utils = types.SimpleNamespace(
            get_logger=lambda: logger,
            normal_url=lambda url: url,
            http_req=http_req,
        )
        pyquery_module = types.ModuleType("pyquery")
        pyquery_module.PyQuery = lambda html: None
        module = load_module(
            "search_engine_redirect_test",
            "backend/app/services/searchEngines.py",
            {"app": app_module, "pyquery": pyquery_module},
        )

        response, final_url = module._request_search_page(
            "https://cn.bing.com/search?q=test",
            {"Cookie": "sid=abc"},
            object(),
            {"bing.com"},
            "必应",
        )
        self.assertEqual(200, response.status_code)
        self.assertEqual("https://www.bing.com/search?q=test", final_url)
        self.assertEqual(2, len(requested))

        responses[:] = [types.SimpleNamespace(
            status_code=302,
            headers={"Location": "https://evil.example/steal"},
        )]
        requested.clear()
        response, final_url = module._request_search_page(
            "https://cn.bing.com/search?q=test",
            {"Cookie": "sid=abc"},
            object(),
            {"bing.com"},
            "必应",
        )
        self.assertEqual(302, response.status_code)
        self.assertEqual("https://cn.bing.com/search?q=test", final_url)
        self.assertEqual(1, len(requested))

    def test_search_engine_stops_same_url_redirect_loop(self):
        logger = types.SimpleNamespace(
            info=lambda *args, **kwargs: None,
            warning=lambda *args, **kwargs: None,
            debug=lambda *args, **kwargs: None,
            exception=lambda *args, **kwargs: None,
        )
        response = types.SimpleNamespace(
            status_code=302,
            headers={"Location": "/s?q=site%3Aexample.com&pn=1"},
        )
        requested = []

        def http_req(url, **kwargs):
            requested.append(url)
            return response

        app_module = types.ModuleType("app")
        app_module.utils = types.SimpleNamespace(
            get_logger=lambda: logger,
            http_req=http_req,
        )
        pyquery_module = types.ModuleType("pyquery")
        pyquery_module.PyQuery = lambda html: None
        module = load_module(
            "search_engine_same_redirect_test",
            "backend/app/services/searchEngines.py",
            {"app": app_module, "pyquery": pyquery_module},
        )

        response_out, final_url = module._request_search_page(
            "https://www.so.com/s?q=site%3Aexample.com&pn=1",
            {},
            object(),
            {"so.com"},
            "360",
        )
        self.assertIs(response, response_out)
        self.assertEqual(
            "https://www.so.com/s?q=site%3Aexample.com&pn=1",
            final_url,
        )
        self.assertEqual(1, len(requested))

    def test_360_config_cookie_is_loaded_into_session(self):
        logger = types.SimpleNamespace(
            warning=lambda *args, **kwargs: None,
            info=lambda *args, **kwargs: None,
            debug=lambda *args, **kwargs: None,
            exception=lambda *args, **kwargs: None,
        )
        app_module = types.ModuleType("app")
        app_module.utils = types.SimpleNamespace(get_logger=lambda: logger)
        config_module = types.ModuleType("app.config")
        config_module.Config = type(
            "Config",
            (),
            {
                "SO_SEARCH_COOKIE": "sid=abc; value=a=b",
                "SEARCH_ENGINE_USER_AGENT": "Browser/1.0",
            },
        )
        pyquery_module = types.ModuleType("pyquery")
        pyquery_module.PyQuery = lambda html: None
        module = load_module(
            "search_engine_session_cookie_test",
            "backend/app/services/searchEngines.py",
            {
                "app": app_module,
                "app.config": config_module,
                "pyquery": pyquery_module,
            },
        )

        with patch.dict(sys.modules, {"app": app_module, "app.config": config_module}):
            search = module.SoSearch("site:example.com", page_num=1)
            self.assertNotIn("Cookie", search.headers)
            prepared = search.session.prepare_request(
                requests.Request(
                    "GET", "https://www.so.com/s?q=test", headers=search.headers
                )
            )
            self.assertEqual("sid=abc; value=a=b", prepared.headers.get("Cookie"))
            search.session.close()

    def test_search_engine_retries_same_url_after_challenge_cookie(self):
        logger = types.SimpleNamespace(
            info=lambda *args, **kwargs: None,
            warning=lambda *args, **kwargs: None,
            debug=lambda *args, **kwargs: None,
            exception=lambda *args, **kwargs: None,
        )
        responses = [
            types.SimpleNamespace(
                status_code=302,
                headers={
                    "Location": "/s?q=site%3Aexample.com&pn=1",
                    "Set-Cookie": "challenge=ok; Path=/",
                },
            ),
            types.SimpleNamespace(status_code=200, headers={}),
        ]
        requested = []

        def http_req(url, **kwargs):
            session = kwargs["session"]
            prepared = session.prepare_request(
                requests.Request("GET", url, headers=kwargs["headers"])
            )
            requested.append(prepared.headers.get("Cookie", ""))
            if len(requested) == 1:
                session.cookies.set(
                    "WZWS4", "ok", domain="www.so.com", path="/", secure=True
                )
            return responses.pop(0)

        app_module = types.ModuleType("app")
        app_module.utils = types.SimpleNamespace(
            get_logger=lambda: logger,
            http_req=http_req,
        )
        pyquery_module = types.ModuleType("pyquery")
        pyquery_module.PyQuery = lambda html: None
        module = load_module(
            "search_engine_challenge_cookie_test",
            "backend/app/services/searchEngines.py",
            {"app": app_module, "pyquery": pyquery_module},
        )

        session = requests.Session()
        session.cookies.set(
            "sid", "abc", domain="www.so.com", path="/", secure=True
        )
        with patch.object(module.time, "sleep", return_value=None):
            response_out, final_url = module._request_search_page(
                "https://www.so.com/s?q=site%3Aexample.com&pn=1",
                {},
                session,
                {"so.com"},
                "360",
            )
        self.assertEqual(200, response_out.status_code)
        self.assertEqual(
            "https://www.so.com/s?q=site%3Aexample.com&pn=1",
            final_url,
        )
        self.assertEqual(2, len(requested))
        self.assertIn("sid=abc", requested[1])
        self.assertIn("WZWS4=ok", requested[1])
        session.close()

    def test_build_domain_info_preserves_unresolved_and_sorts_last(self):
        class FakeDomainInfo:
            def __init__(self, domain, record, type, ips,
                         resolve_failed=False, resolve_message=""):
                self.domain = domain
                self.record_list = record
                self.type = type
                self.ip_list = ips
                self.resolve_failed = resolve_failed
                self.resolve_message = resolve_message

        class FakeBaseThread:
            def __init__(self, targets, concurrency=6):
                self.targets = targets

            def _run(self):
                for target in self.targets:
                    self.work(target)

        logger = types.SimpleNamespace(info=lambda *args, **kwargs: None)
        utils_module = types.SimpleNamespace(
            get_logger=lambda: logger,
            get_ip=lambda domain, **kwargs: (
                ["1.1.1.1"] if domain == "ok.example.com" else []
            ),
            get_cname=lambda domain, *args, **kwargs: [],
        )
        app_module = types.ModuleType("app")
        app_module.modules = types.SimpleNamespace(DomainInfo=FakeDomainInfo)
        app_module.utils = utils_module
        services_module = types.ModuleType("app.services")
        services_module.__path__ = []
        base_thread_module = types.ModuleType("app.services.baseThread")
        base_thread_module.BaseThread = FakeBaseThread
        resource_module = types.ModuleType("app.utils.resource_control")
        resource_module.component_concurrency = (
            lambda value, env, default, maximum: default
        )

        module = load_module(
            "app.services.buildDomainInfo",
            "backend/app/services/buildDomainInfo.py",
            {
                "app": app_module,
                "app.services": services_module,
                "app.services.baseThread": base_thread_module,
                "app.utils.resource_control": resource_module,
            },
        )

        results = module.build_domain_info(
            ["fail.example.com", "ok.example.com"],
            preserve_unresolved=True,
        )

        self.assertEqual(
            ["ok.example.com", "fail.example.com"],
            [item.domain for item in results],
        )
        self.assertFalse(results[0].resolve_failed)
        self.assertTrue(results[1].resolve_failed)
        self.assertEqual([], results[1].ip_list)

    def test_domain_result_keeps_multiple_sources(self):
        collection = FakeDomainCollection()
        utils_module = types.SimpleNamespace(
            domain_parsed=lambda domain: {"fld": "example.com"},
            conn_db=lambda name: collection,
        )
        app_module = types.ModuleType("app")
        app_module.utils = utils_module

        module = load_module(
            "domain_result_test",
            "backend/app/services/domainResult.py",
            {"app": app_module},
        )

        class DomainInfo:
            def dump_json(self, flag=False):
                return {
                    "domain": "api.example.com",
                    "type": "A",
                    "record": ["1.1.1.1"],
                    "ips": ["1.1.1.1"],
                }

        module.save_domain_results("task-1", [DomainInfo()], "crtsh")

        _, update, upsert = collection.updates[0]
        self.assertTrue(upsert)
        self.assertEqual("crtsh", update["$setOnInsert"]["source"])
        self.assertEqual("crtsh", update["$addToSet"]["sources"])

    def test_domain_result_does_not_downgrade_resolved_record(self):
        collection = FakeDomainCollection()
        collection.existing = {
            "resolve_failed": False,
            "ips": ["1.1.1.1"],
        }
        utils_module = types.SimpleNamespace(
            domain_parsed=lambda domain: {"fld": "example.com"},
            conn_db=lambda name: collection,
        )
        app_module = types.ModuleType("app")
        app_module.utils = utils_module
        module = load_module(
            "domain_result_no_downgrade_test",
            "backend/app/services/domainResult.py",
            {"app": app_module},
        )

        class FailedDomainInfo:
            def dump_json(self, flag=False):
                return {
                    "domain": "api.example.com",
                    "type": "",
                    "record": [],
                    "ips": [],
                    "resolve_failed": True,
                    "resolve_message": "二次DNS解析未获得A记录",
                }

        module.save_domain_results("task-1", [FailedDomainInfo()], "crtsh")

        _, update, upsert = collection.updates[0]
        self.assertFalse(upsert)
        self.assertEqual({"$addToSet": {"sources": "crtsh"}}, update)

    def test_http_response_limit_stops_download(self):
        config_module = types.ModuleType("app.config")
        config_module.Config = type("Config", (), {"PROXY_URL": "", "MONGO_URL": ""})
        app_module = types.ModuleType("app")

        pymongo_module = types.ModuleType("pymongo")
        pymongo_module.MongoClient = object

        module = load_module(
            "conn_limit_test",
            "backend/app/utils/conn.py",
            {
                "app": app_module,
                "app.config": config_module,
                "pymongo": pymongo_module,
            },
        )

        class Response:
            _content = False
            _content_consumed = False
            status_code = 200
            raw = object()

            def __init__(self):
                self.closed = False

            def iter_content(self, size):
                yield b"1234"
                yield b"5678"

            def close(self):
                self.closed = True

        response = Response()
        content = module.patch_content(response, max_bytes=5)

        self.assertEqual(b"12345", content)
        self.assertTrue(response.closed)

    def test_nmap_uses_real_upper_limits(self):
        source = (
            ROOT / "backend" / "app" / "services" / "portScan.py"
        ).read_text(encoding="utf-8")

        self.assertIn('" --max-rate {}"', source)
        self.assertIn('" --max-parallelism {}"', source)
        self.assertNotIn('" --min-parallelism {}"', source)
        self.assertIn("self.max_parallelism = min(self.max_parallelism, 4)", source)
        self.assertIn("self.max_rate = min(self.max_rate, 100)", source)

    def test_nmap_service_detection_uses_network_safe_arguments(self):
        logger = types.SimpleNamespace(info=lambda *args, **kwargs: None)
        utils_module = types.ModuleType("app.utils")
        utils_module.nmap = types.SimpleNamespace(PortScanner=lambda: None)
        utils_module.is_valid_exclude_ports = lambda value: True
        utils_module.get_logger = lambda: logger
        utils_module.not_in_black_ips = lambda value: True
        app_module = types.ModuleType("app")
        app_module.utils = utils_module
        config_module = types.ModuleType("app.config")
        config_module.Config = type("Config", (), {"TOP_10": "80,443"})
        resource_module = types.ModuleType("app.utils.resource_control")
        resource_module.clamp_int = lambda value, default, minimum, maximum: max(
            minimum, min(int(default if value is None else value), maximum)
        )
        resource_module.get_env_int = lambda name, default, minimum, maximum: {
            "XINGXUN_NMAP_MAX_HOSTGROUP": 8,
            "XINGXUN_NMAP_MAX_PARALLELISM": 8,
            "XINGXUN_NMAP_MAX_RATE": 150,
        }.get(name, default)
        toolbox_module = types.ModuleType("app.toolbox")
        toolbox_module.resolver = types.SimpleNamespace(
            binary=lambda name: "nmap", datadir=lambda name: None
        )
        module = load_module(
            "nmap_network_safe_test",
            "backend/app/services/portScan.py",
            {
                "app": app_module,
                "app.utils": utils_module,
                "app.config": config_module,
                "app.toolbox": toolbox_module,
                "app.utils.resource_control": resource_module,
            },
        )
        scanner = module.PortScan(
            ["1.1.1.1"],
            ports="1-1000",
            service_detect=True,
            os_detect=True,
            port_parallelism=32,
            port_min_rate=60,
        )
        self.assertIn("--max-hostgroup 4", scanner.nmap_arguments)
        self.assertIn("--max-parallelism 4", scanner.nmap_arguments)
        self.assertIn("--max-rate 100", scanner.nmap_arguments)
        self.assertIn("--min-rate 20", scanner.nmap_arguments)
        self.assertNotIn("--min-parallelism", scanner.nmap_arguments)

    def test_wildcard_and_wih_flow_are_bounded(self):
        domain_source = (
            ROOT / "backend" / "app" / "tasks" / "domain.py"
        ).read_text(encoding="utf-8")
        wih_source = (
            ROOT / "backend" / "app" / "services" / "domainSiteUpdate.py"
        ).read_text(encoding="utf-8")

        self.assertIn("for _ in range(3)", domain_source)
        self.assertIn("max_wih_domains", domain_source)
        self.assertIn('web_options["web_info_hunter"] = False', wih_source)
        self.assertNotIn("self.site_screenshot()", wih_source)

    def test_unresolved_domain_candidates_are_retained(self):
        domain_source = (
            ROOT / "backend" / "app" / "tasks" / "domain.py"
        ).read_text(encoding="utf-8")
        build_source = (
            ROOT / "backend" / "app" / "services" / "buildDomainInfo.py"
        ).read_text(encoding="utf-8")
        update_source = (
            ROOT / "backend" / "app" / "services" / "domainSiteUpdate.py"
        ).read_text(encoding="utf-8")
        route_source = (
            ROOT / "backend" / "app" / "routes" / "domain.py"
        ).read_text(encoding="utf-8")

        self.assertIn("resolve_failed=True", domain_source)
        self.assertIn("if info.resolve_failed:", domain_source)
        self.assertIn("if not item.resolve_failed and item.ip_list", domain_source)
        self.assertIn("if self.preserve_unresolved:", build_source)
        self.assertIn("候选 {}，成功 {}，失败 {}", build_source)
        self.assertIn("preserve_unresolved=True", update_source)
        self.assertIn('args["order"] = "resolve_failed,+domain"', route_source)

    def test_search_engine_candidates_flow_to_monitor_and_url_views(self):
        scheduler_source = (
            ROOT / "backend" / "app" / "tasks" / "scheduler.py"
        ).read_text(encoding="utf-8")
        common_task_source = (
            ROOT / "backend" / "app" / "services" / "commonTask.py"
        ).read_text(encoding="utf-8")
        helper_source = (
            ROOT / "backend" / "app" / "helpers" / "url.py"
        ).read_text(encoding="utf-8")
        route_source = (
            ROOT / "backend" / "app" / "routes" / "url.py"
        ).read_text(encoding="utf-8")

        self.assertIn("self.search_engines()", scheduler_source)
        self.assertIn('category=["url"]', scheduler_source)
        self.assertIn("for url in sorted(set(spider_urls)):", common_task_source)
        self.assertIn(
            "站点爬虫已发现，但页面GET抓取失败",
            common_task_source,
        )
        self.assertIn('query["fetch_failed"] = {"$ne": True}', helper_source)
        self.assertIn("class DeleteXingxunUrl", route_source)

        for relative_path in [
            "frontend/src/views/TaskDetail.vue",
            "frontend/src/views/AssetSearch.vue",
            "frontend/src/views/GroupAssetsDetail.vue",
        ]:
            source = (ROOT / relative_path).read_text(encoding="utf-8")
            fileleak_start = source.index("  fileleak: {")
            url_start = source.index("  url: {", fileleak_start)
            vuln_start = source.index("  vuln: {", url_start)
            fileleak_block = source[fileleak_start:url_start]
            url_block = source[url_start:vuln_start]
            self.assertNotIn("key: 'fetch_failed'", fileleak_block)
            self.assertIn("key: 'fetch_failed'", url_block)
            if relative_path.endswith("TaskDetail.vue"):
                self.assertIn("deleteUrl: '/url/delete/'", url_block)

    def test_asset_scope_range_delete_is_connected_to_backend(self):
        source = (
            ROOT / "frontend" / "src" / "views" / "AssetScope.vue"
        ).read_text(encoding="utf-8")
        route_source = (
            ROOT / "backend" / "app" / "routes" / "assetScope.py"
        ).read_text(encoding="utf-8")

        self.assertIn("event?.preventDefault?.()", source)
        self.assertIn("request.get('/asset_scope/delete/'", source)
        self.assertIn("scope_id: record._id", source)
        self.assertIn("scope: item", source)
        self.assertNotIn("准备从 ${record.name} 中移除范围", source)
        self.assertIn('str(value).lower() != scope', route_source)
        self.assertIn('for field in ("domain_array", "ip_array")', route_source)
        self.assertIn('app_scheduler.remove_scope_target_jobs(scope_id, scope)', route_source)

    def test_task_logs_keep_latest_entries_and_poll_incrementally(self):
        for relative_path in [
            "frontend/src/views/TaskDetail.vue",
            "frontend/src/views/GitHubTasksInfo.vue",
            "frontend/src/views/ICPAssetDetail.vue",
        ]:
            source = (ROOT / relative_path).read_text(encoding="utf-8")
            self.assertIn("after_id", source)
            self.assertIn("'-_id'", source)
            self.assertIn(".reverse()", source)
            self.assertIn("slice(-1000)", source)
            self.assertNotIn("order: 'create_time'", source)

    def test_page_fetch_logs_identify_calling_stage(self):
        page_fetch_source = (
            ROOT / "backend" / "app" / "services" / "pageFetch.py"
        ).read_text(encoding="utf-8")
        domain_source = (
            ROOT / "backend" / "app" / "tasks" / "domain.py"
        ).read_text(encoding="utf-8")
        common_source = (
            ROOT / "backend" / "app" / "services" / "commonTask.py"
        ).read_text(encoding="utf-8")
        self.assertIn('source_name="URL页面抓取"', page_fetch_source)
        self.assertIn('source_name="搜索引擎URL抓取"', domain_source)
        self.assertIn('source_name="站点爬虫URL抓取"', common_source)
        self.assertIn("候选URL {}，并发 {}", page_fetch_source)

    def test_threaded_components_propagate_log_task_context(self):
        base_thread_source = (
            ROOT / "backend" / "app" / "services" / "baseThread.py"
        ).read_text(encoding="utf-8")
        dns_source = (
            ROOT / "backend" / "app" / "services" / "dns_query.py"
        ).read_text(encoding="utf-8")
        celery_source = (
            ROOT / "backend" / "app" / "celerytask.py"
        ).read_text(encoding="utf-8")
        self.assertIn("self.log_task_id = utils.get_log_task_id()", base_thread_source)
        self.assertIn("utils.set_log_task_id(self.log_task_id)", base_thread_source)
        self.assertIn("_run_plugin_with_context", dns_source)
        self.assertIn("utils.set_log_task_id(data.get", celery_source)
        self.assertNotIn('logger.info(f"{current_task.request}")', celery_source)


if __name__ == "__main__":
    unittest.main()
