import ast
import importlib.util
import io
import os
import sys
import types
import unittest
from pathlib import Path
from unittest.mock import patch


ROOT = Path(__file__).resolve().parents[2]
ROUTES_DIR = ROOT / "backend" / "app" / "routes"


def load_auth_security():
    path = ROOT / "backend" / "app" / "utils" / "auth_security.py"
    spec = importlib.util.spec_from_file_location("auth_security", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def load_resource_control():
    path = ROOT / "backend" / "app" / "utils" / "resource_control.py"
    spec = importlib.util.spec_from_file_location("resource_control", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def load_config_with_credentials():
    path = ROOT / "backend" / "app" / "config.py"
    source_config = ROOT / "backend" / "config.yaml"
    spec = importlib.util.spec_from_file_location("config_credentials_test", path)
    module = importlib.util.module_from_spec(spec)
    real_open = open

    def open_config(filename, *args, **kwargs):
        if Path(filename) == path.parent / "config.yaml":
            filename = source_config
        return real_open(filename, *args, **kwargs)

    env = {
        "XINGXUN_MONGO_USERNAME": "mongo@user",
        "XINGXUN_MONGO_PASSWORD": "mongo:p/a ss%",
        "XINGXUN_MONGO_HOST": "mongodb",
        "XINGXUN_RABBITMQ_USERNAME": "rabbit@user",
        "XINGXUN_RABBITMQ_PASSWORD": "rabbit:p/a ss%",
        "XINGXUN_RABBITMQ_HOST": "rabbitmq",
    }
    with patch.dict(os.environ, env, clear=True), patch(
        "builtins.open", side_effect=open_config
    ):
        spec.loader.exec_module(module)
    return module


def load_performance_config(collection, cpu_capacity=8):
    path = ROOT / "backend" / "app" / "utils" / "performance_config.py"
    spec = importlib.util.spec_from_file_location("performance_config", path)
    module = importlib.util.module_from_spec(spec)

    app_module = types.ModuleType("app")
    utils_module = types.ModuleType("app.utils")
    conn_module = types.ModuleType("app.utils.conn")
    resource_module = types.ModuleType("app.utils.resource_control")
    conn_module.conn_db = lambda name: collection
    resource_module.clamp_int = lambda value, default, minimum, maximum: max(
        minimum,
        min(int(default if value is None else value), maximum),
    )
    resource_module.get_cpu_capacity = lambda: cpu_capacity

    with patch.dict(sys.modules, {
        "app": app_module,
        "app.utils": utils_module,
        "app.utils.conn": conn_module,
        "app.utils.resource_control": resource_module,
    }):
        spec.loader.exec_module(module)
    return module


def decorator_name(decorator):
    target = decorator.func if isinstance(decorator, ast.Call) else decorator
    if isinstance(target, ast.Name):
        return target.id
    return getattr(target, "attr", "")


class SecurityBaselineTest(unittest.TestCase):
    def test_performance_settings_use_code_defaults_and_mongodb_overrides(self):
        class FakeCollection:
            def __init__(self):
                self.document = {}

            def find_one(self, query):
                if query == {"_id": "performance"} and self.document:
                    return dict(self.document)
                return None

            def update_one(self, query, update, upsert=False):
                self.assert_query = query
                self.assert_upsert = upsert
                self.document.update(update["$set"])

        collection = FakeCollection()
        performance = load_performance_config(collection)

        values, options = performance.get_performance_settings()
        self.assertEqual(2, values["celery_concurrency"])
        self.assertEqual(6, values["file_leak_concurrency"])
        self.assertEqual(2, values["file_leak_site_concurrency"])
        self.assertEqual(0, values["file_leak_site_timeout"])
        self.assertEqual({}, collection.document)
        self.assertEqual(len(performance.PERFORMANCE_SETTINGS), len(options))
        self.assertEqual(
            len(performance.PERFORMANCE_SETTINGS),
            len(set(performance.ENV_TO_KEY.values())),
        )

        normalized = performance.update_performance_settings({
            "file_leak_concurrency": 999,
            "nmap_max_rate": "250",
            "unknown_key": 10,
        })
        self.assertEqual(32, normalized["file_leak_concurrency"])
        self.assertEqual(250, normalized["nmap_max_rate"])
        self.assertNotIn("unknown_key", normalized)
        self.assertEqual({"_id": "performance"}, collection.assert_query)
        self.assertTrue(collection.assert_upsert)
        self.assertEqual(32, performance.get_performance_value("file_leak_concurrency"))

    def test_resource_limits_follow_database_defaults_and_cgroup_quota(self):
        resource = load_resource_control()

        def fake_cgroup(path):
            if path == "/sys/fs/cgroup/cpu.max":
                return "150000 100000"
            return ""

        with patch.object(resource.os, "cpu_count", return_value=8), \
                patch.object(resource.os, "sched_getaffinity", return_value=set(range(8))), \
                patch.object(resource, "_read_text", side_effect=fake_cgroup):
            self.assertEqual(2, resource.get_cpu_capacity())
            self.assertEqual(2, resource.get_celery_max_concurrency())
            self.assertEqual(2, resource.normalize_celery_concurrency(128))
            self.assertEqual(8, resource.clamp_concurrency(20))

            app_module = types.ModuleType("app")
            utils_module = types.ModuleType("app.utils")
            performance_module = types.ModuleType("app.utils.performance_config")
            performance_module.get_performance_value_by_env = (
                lambda name, fallback, minimum, maximum: 6
            )
            with patch.dict(sys.modules, {
                "app": app_module,
                "app.utils": utils_module,
                "app.utils.performance_config": performance_module,
            }):
                self.assertEqual(6, resource.clamp_concurrency(20))

    def test_password_hash_is_salted_and_verifiable(self):
        security = load_auth_security()
        first = security.hash_password("测试密码")
        second = security.hash_password("测试密码")

        self.assertNotEqual(first, second)
        self.assertTrue(security.verify_password("测试密码", first))
        self.assertFalse(security.verify_password("错误密码", first))

    def test_business_routes_require_auth(self):
        missing = []
        for path in sorted(ROUTES_DIR.glob("*.py")):
            tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))

            for node in tree.body:
                if isinstance(node, ast.ClassDef):
                    is_route = any(
                        decorator_name(item) == "route"
                        for item in node.decorator_list
                    )
                    if not is_route:
                        continue
                    for method in node.body:
                        if not isinstance(method, ast.FunctionDef):
                            continue
                        if method.name not in {"get", "post", "put", "delete", "patch"}:
                            continue
                        if path.name == "user.py" and node.name == "LoginXingxun":
                            continue
                        decorators = {
                            decorator_name(item)
                            for item in method.decorator_list
                        }
                        if "auth" not in decorators:
                            missing.append(
                                "{}:{} {}.{}".format(
                                    path.name,
                                    method.lineno,
                                    node.name,
                                    method.name,
                                )
                            )

                if isinstance(node, ast.FunctionDef):
                    decorators = {
                        decorator_name(item)
                        for item in node.decorator_list
                    }
                    if "route" in decorators and "auth" not in decorators:
                        missing.append(
                            "{}:{} {}".format(path.name, node.lineno, node.name)
                        )

        self.assertEqual([], missing, "发现未鉴权接口：" + ", ".join(missing))

    def test_browser_does_not_store_session_token(self):
        frontend = ROOT / "frontend" / "src"
        source = "\n".join(
            path.read_text(encoding="utf-8")
            for path in frontend.rglob("*")
            if path.suffix in {".js", ".vue"}
        )
        self.assertNotIn("localStorage.setItem('token'", source)
        self.assertNotIn('localStorage.setItem("token"', source)
        self.assertNotIn("localStorage.getItem('token'", source)
        self.assertNotIn('localStorage.getItem("token"', source)

    def test_tokens_are_not_accepted_from_query_string(self):
        source = (ROOT / "backend" / "app" / "utils" / "user.py").read_text(
            encoding="utf-8"
        )
        self.assertNotIn('request.args.get("token")', source)

        updater = (ROOT / "updater" / "updater.py").read_text(encoding="utf-8")
        self.assertIn('self.headers.get("X-Update-Token"', updater)
        self.assertNotIn("parse_qs", updater)

    def test_production_credentials_are_not_fixed_defaults(self):
        compose = (ROOT / "docker-compose.yml").read_text(encoding="utf-8")
        config = (ROOT / "backend" / "app" / "config.py").read_text(
            encoding="utf-8"
        )
        self.assertNotIn("MONGO_INITDB_ROOT_PASSWORD=admin", compose)
        self.assertNotIn("RABBITMQ_DEFAULT_PASS=admin", compose)
        self.assertIn("XINGXUN_MONGO_PASSWORD", compose)
        self.assertIn("XINGXUN_RABBITMQ_PASSWORD", compose)
        self.assertIn("XINGXUN_ADMIN_PASSWORD", compose)
        self.assertIn("XINGXUN_MONGO_PASSWORD:?请在.env中设置", compose)
        self.assertIn("XINGXUN_RABBITMQ_PASSWORD:?请在.env中设置", compose)
        self.assertIn("XINGXUN_ADMIN_PASSWORD:?请在.env中设置", compose)
        self.assertNotIn("XINGXUN_MONGO_URL: mongodb://", compose)
        self.assertNotIn("XINGXUN_CELERY_BROKER_URL: amqp://", compose)
        self.assertIn('quote(mongo_password, safe="")', config)
        self.assertIn('quote(rabbitmq_password, safe="")', config)

        loaded = load_config_with_credentials()
        self.assertEqual(
            "mongodb://mongo%40user:mongo%3Ap%2Fa%20ss%25@mongodb:27017/?authSource=admin",
            loaded.Config.MONGO_URL,
        )
        self.assertEqual(
            "amqp://rabbit%40user:rabbit%3Ap%2Fa%20ss%25@rabbitmq:5672/%2F",
            loaded.Config.CELERY_BROKER_URL,
        )

    def test_single_compose_http_deployment_has_no_certificate_mounts(self):
        self.assertTrue((ROOT / "docker-compose.yml").is_file())
        self.assertFalse((ROOT / "docker-compose.dev.yml").exists())
        self.assertFalse((ROOT / "docker-compose.prod.yml").exists())
        self.assertFalse((ROOT / "start-dev.sh").exists())
        self.assertFalse((ROOT / "start-prod.sh").exists())
        self.assertFalse((ROOT / "backend" / "start_web_dev.sh").exists())
        self.assertFalse((ROOT / "backend" / "start_worker_dev.sh").exists())
        self.assertTrue((ROOT / "Dockerfile").is_file())
        self.assertFalse((ROOT / "backend" / "Dockerfile").exists())

        sources = "\n".join(
            path.read_text(encoding="utf-8")
            for path in (
                ROOT / "docker-compose.yml",
                ROOT / "frontend" / "vite.config.js",
            )
        )
        for marker in (
            "ssl-certs",
            "/certs",
            "xingxun.crt",
            "xingxun.key",
            "VITE_HTTPS",
        ):
            self.assertNotIn(marker, sources)

    def test_runtime_data_uses_project_data_directory(self):
        compose = (ROOT / "docker-compose.yml").read_text(encoding="utf-8")
        for mount in (
            "${XINGXUN_MONGODB_DATA_DIR:-./data/mongodb-xingxun}:/data/db",
            "${XINGXUN_RABBITMQ_DATA_DIR:-./data/rabbitmq-xingxun}:/var/lib/rabbitmq",
            "${XINGXUN_APP_DATA_DIR:-./data/xingxun}:${XINGXUN_DATA_ROOT:-/data/xingxun}",
            "./data/icp:/data/icp",
        ):
            self.assertIn(mount, compose)
        self.assertNotIn("mongo_data:/data/db", compose)
        self.assertNotIn("rabbitmq_data:/var/lib/rabbitmq", compose)

    def test_application_images_are_built_from_local_source(self):
        compose = (ROOT / "docker-compose.yml").read_text(encoding="utf-8")
        self.assertNotIn("crpi-laul1izptqrf0tkf", compose)
        self.assertNotIn("XINGXUN_REGISTRY", compose)
        self.assertNotIn("XINGXUN_NAMESPACE", compose)
        self.assertNotIn("XINGXUN_IMAGE_TAG", compose)
        self.assertIn("image: mongo:4.0.27", compose)
        self.assertIn("image: rabbitmq:3-management", compose)
        self.assertIn("hostname: ${XINGXUN_RABBITMQ_HOSTNAME:-xingxun-rabbitmq}", compose)
        self.assertEqual(2, compose.count("image: xingxun-app:local"))
        web_block = compose[compose.index("  xingxun-web:"):compose.index("  xingxun-worker:")]
        worker_block = compose[compose.index("  xingxun-worker:"):compose.index("  xingxun-frontend:")]
        self.assertIn("build:", web_block)
        self.assertIn("build:", worker_block)
        self.assertIn("dockerfile: Dockerfile", worker_block)

        updater = (ROOT / "updater" / "updater.py").read_text(encoding="utf-8")
        self.assertNotIn("crpi-laul1izptqrf0tkf", updater)
        self.assertIn('["docker-compose", "build", "--pull"]', updater)
        self.assertIn('["docker-compose", "up", "-d"]', updater)
        self.assertNotIn('["docker", "compose"', updater)

    def test_urllib3_version_remains_compatible_with_scanner_imports(self):
        requirements = (ROOT / "backend" / "requirements.txt").read_text(
            encoding="utf-8"
        )
        fetch_site = (ROOT / "backend" / "app" / "services" / "fetchSite.py").read_text(
            encoding="utf-8"
        )

        self.assertIn("urllib3>=1.26.19,<2", requirements)
        self.assertIn("from urllib3.util.url import parse_url, get_host", fetch_site)

    def test_excel_export_uses_supported_openpyxl_api(self):
        export_route = (ROOT / "backend" / "app" / "routes" / "export.py").read_text(
            encoding="utf-8"
        )
        self.assertNotIn("save_virtual_workbook", export_route)
        self.assertIn("self.wb.save(output)", export_route)

    def test_runtime_data_initialization_is_serialized(self):
        init_script = (ROOT / "backend" / "init_data.sh").read_text(encoding="utf-8")
        self.assertIn('exec 9>"$LOCK_FILE"', init_script)
        self.assertIn("flock 9", init_script)

    def test_site_screenshot_is_optional_and_disabled_by_default(self):
        common_task = (ROOT / "backend" / "app" / "services" / "commonTask.py").read_text(
            encoding="utf-8"
        )
        policy_detail = (ROOT / "frontend" / "src" / "views" / "PolicyDetail.vue").read_text(
            encoding="utf-8"
        )
        task_list = (ROOT / "frontend" / "src" / "views" / "TaskList.vue").read_text(
            encoding="utf-8"
        )

        condition = "if self.options.get(WebSiteFetchOption.SITE_CAPTURE):"
        self.assertGreaterEqual(common_task.count(condition), 2)
        self.assertIn("site_capture: false", policy_detail)
        self.assertIn("site_capture: false", task_list)
        self.assertIn("站点截图", policy_detail)
        self.assertIn("站点截图", task_list)

    def test_system_settings_has_no_version_update_panel(self):
        settings = (ROOT / "frontend" / "src" / "views" / "SystemSettings.vue").read_text(
            encoding="utf-8"
        )
        for marker in (
            "系统版本与更新",
            "system_update",
            "checkVersion",
            "startUpdate",
            "request_update_token",
            "/update_stream/",
            "updateModalVisible",
        ):
            self.assertNotIn(marker, settings)

    def test_icp_query_service_is_local_unbranded_and_extensible(self):
        icp_root = ROOT / "backend" / "icp_query"
        entry = (icp_root / "icpApi.py").read_text(encoding="utf-8")
        query_routes = (icp_root / "routes" / "query_routes.py").read_text(
            encoding="utf-8"
        )
        engine = (icp_root / "ymicp.py").read_text(encoding="utf-8")
        config = (icp_root / "config.yml").read_text(encoding="utf-8")
        readme = (icp_root / "README.md").read_text(encoding="utf-8")

        for marker in ("赞助商", "林枫云", "ANT PING", "print_banner"):
            self.assertNotIn(marker, entry)
        for marker in ('"web": myicp.ymWeb', '"app": myicp.ymApp',
                       '"mapp": myicp.ymMiniApp', '"kapp": myicp.ymKuaiApp'):
            self.assertIn(marker, entry)

        self.assertFalse((icp_root / "task_manager.py").exists())
        self.assertFalse((icp_root / ".github" / "workflows" / "docker-publish.yml").exists())
        self.assertNotIn("jsondump", query_routes)
        self.assertNotIn("bappth", query_routes)
        self.assertNotIn("web_ui", config)
        self.assertNotIn("save_query_history", config)
        self.assertIn("def getblackbeian", engine)
        self.assertIn("local_ipv6_pool", entry)
        self.assertIn("extra_api", entry)
        self.assertIn("docker-compose build icp_query", readme)

        dockerfile = (icp_root / "Dockerfile").read_text(encoding="utf-8")
        self.assertIn("PIP_INDEX_URL=https://pypi.tuna.tsinghua.edu.cn/simple", dockerfile)
        self.assertIn('--index-url "${PIP_INDEX_URL}"', dockerfile)
        self.assertIn("--retries 10", dockerfile)

    def test_company_query_proxy_only_covers_company_sources_and_icp(self):
        config = (ROOT / "backend" / "app" / "config.py").read_text(encoding="utf-8")
        system_config = (ROOT / "backend" / "app" / "routes" / "system_config.py").read_text(
            encoding="utf-8"
        )
        riskbird = (ROOT / "backend" / "app" / "services" / "riskbirdClient.py").read_text(
            encoding="utf-8"
        )
        icp_task = (ROOT / "backend" / "app" / "tasks" / "icp.py").read_text(
            encoding="utf-8"
        )
        icp_route = (ROOT / "backend" / "icp_query" / "routes" / "query_routes.py").read_text(
            encoding="utf-8"
        )
        settings = (ROOT / "frontend" / "src" / "views" / "SystemSettings.vue").read_text(
            encoding="utf-8"
        )

        self.assertIn('"COMPANY_QUERY_PROXY_URL"', config)
        self.assertIn('"company_query_proxy_url"', system_config)
        self.assertIn("Config.COMPANY_QUERY_PROXY_URL", riskbird)
        self.assertIn("proxies=self.proxies", riskbird)
        self.assertIn("Config.COMPANY_QUERY_PROXY_URL", icp_task)
        self.assertIn("requests.post(", icp_task)
        self.assertIn('payload["proxy"] = proxy_url', icp_task)
        self.assertIn("使用企业资产查询专用代理", icp_route)
        self.assertNotIn('logger.info(f"使用指定代理：{proxy}")', icp_route)
        self.assertIn("企业资产查询专用代理（风鸟与 ICP）", settings)
        self.assertIn("generalForm.company_query_proxy_url", settings)

    def test_shodan_domain_plugin_has_free_and_api_stages(self):
        def source(relative_path):
            return (ROOT / relative_path).read_text(encoding="utf-8")

        plugin = source("backend/app/services/dns_query_plugin/shodan.py")
        dns_query = source("backend/app/services/dns_query.py")
        config = source("backend/app/config.py")
        settings = source("frontend/src/views/SystemSettings.vue")
        config_yaml = source("backend/config.yaml")

        self.assertIn("geonet.shodan.io/api/dns", plugin)
        self.assertIn("internetdb.shodan.io", plugin)
        self.assertIn("api.shodan.io/shodan/host/search", plugin)
        self.assertLess(
            plugin.index("self._query_internetdb(target)"),
            plugin.index("self._query_official_api(target)"),
        )
        self.assertIn("Shodan API Key未配置", plugin)
        self.assertIn("def set_known_ips", plugin)
        self.assertIn("known_ips=known_ips", source("backend/app/tasks/domain.py"))
        self.assertIn("source_kwargs = dict(source_config or {})", dns_query)
        self.assertIn("SHODAN_QUERY_PLUGIN_DEFAULT", config)
        self.assertIn("pluginName === 'shodan'", settings)
        self.assertIn("<a-input-password", settings)
        self.assertIn('v-model:value="conf.quake_token"', settings)
        self.assertIn("shodan:", config_yaml)

        loaded = load_config_with_credentials()
        loaded.get_system_config_value = lambda key, default: {
            "crtsh": {"enable": True},
        }
        merged = loaded.Config.QUERY_PLUGIN_CONFIG
        self.assertTrue(merged["crtsh"]["enable"])
        self.assertFalse(merged["shodan"]["enable"])
        self.assertEqual(3, merged["shodan"]["max_ips"])

    def test_third_party_api_credentials_can_be_revealed_by_password_inputs(self):
        route = (ROOT / "backend" / "app" / "routes" / "system_config.py").read_text(
            encoding="utf-8"
        )
        settings = (ROOT / "frontend" / "src" / "views" / "SystemSettings.vue").read_text(
            encoding="utf-8"
        )

        for marker in (
            '"fofa_key": Config.FOFA_KEY',
            '"so_search_cookie": Config.SO_SEARCH_COOKIE',
            '"bing_search_cookie": Config.BING_SEARCH_COOKIE',
            '"github_token": Config.GITHUB_TOKEN',
            '"riskbird_token": Config.RISKBIRD_TOKEN',
            '"query_plugin_config": Config.QUERY_PLUGIN_CONFIG',
        ):
            self.assertIn(marker, route)

        for model in (
            "generalForm.fofa_key",
            "generalForm.riskbird_token",
            "generalForm.github_token",
            "generalForm.so_search_cookie",
            "generalForm.bing_search_cookie",
            "conf.api_key",
            "conf.quake_token",
            "conf.auth_key",
        ):
            self.assertRegex(
                settings,
                r"<a-input-password[\s\S]{{0,180}}v-model:value=\"{}\"".format(
                    model.replace(".", r"\.")
                ),
            )

    def test_wih_rule_switches_use_defaults_and_generate_runtime_yaml(self):
        class FakeCollection:
            def __init__(self):
                self.document = {}

            def find_one(self, query):
                self.assert_query = query
                return dict(self.document)

        collection = FakeCollection()
        app_module = types.ModuleType("app")
        utils_module = types.ModuleType("app.utils")
        conn_module = types.ModuleType("app.utils.conn")
        conn_module.conn_db = lambda name: collection
        path = ROOT / "backend" / "app" / "utils" / "wih_config.py"
        spec = importlib.util.spec_from_file_location("wih_config_test", path)
        module = importlib.util.module_from_spec(spec)
        with patch.dict(sys.modules, {
            "app": app_module,
            "app.utils": utils_module,
            "app.utils.conn": conn_module,
        }):
            spec.loader.exec_module(module)

        rule_path = ROOT / "backend" / "app" / "dicts" / "wih_rules.yml"
        values, options = module.get_wih_rule_settings(rule_path)
        self.assertTrue(values["domain"])
        self.assertFalse(values["path"])
        self.assertEqual(len(values), len(options))

        collection.document = {
            "wih_rule_config": {"path": True, "domain": False}
        }
        class RuntimeOutput(io.StringIO):
            def close(self):
                pass

        runtime_output = RuntimeOutput()
        real_open = open

        def open_runtime(path, mode="r", *args, **kwargs):
            if str(path) == "runtime-wih-rules.yml" and "w" in mode:
                return runtime_output
            return real_open(path, mode, *args, **kwargs)

        with patch("builtins.open", side_effect=open_runtime):
            module.write_runtime_wih_rules(
                rule_path, "runtime-wih-rules.yml"
            )
        document = __import__("yaml").safe_load(runtime_output.getvalue())

        rules = {item["id"]: item for item in document["rules"]}
        self.assertTrue(rules["path"]["enabled"])
        self.assertFalse(rules["domain"]["enabled"])
        self.assertTrue(rules["jwt_token"]["enabled"])
        self.assertTrue(document["exclude_rules"])

        with self.assertRaises(ValueError):
            module.validate_wih_rule_config({"unknown": True}, rule_path)
        with self.assertRaises(ValueError):
            module.validate_wih_rule_config({"path": "true"}, rule_path)

        custom_yaml = """
rules:
  - id: domain
    enabled: true
  - id: custom_api_path
    enabled: true
    pattern: /custom-api/[a-z]+
exclude_rules: []
"""
        custom_document = module.parse_wih_rule_yaml(custom_yaml)
        custom_values = module.get_wih_rule_defaults(custom_document)
        collection.document = {
            "wih_rule_yaml": module.dump_wih_rule_document(custom_document),
            "wih_rule_config": custom_values,
        }
        values, options = module.get_wih_rule_settings(rule_path)
        self.assertEqual({"domain": True, "custom_api_path": True}, values)
        self.assertEqual("自定义规则", options[1]["group"])

        runtime_output = RuntimeOutput()
        with patch("builtins.open", side_effect=open_runtime):
            module.write_runtime_wih_rules(
                rule_path, "runtime-wih-rules.yml"
            )
        runtime_document = __import__("yaml").safe_load(
            runtime_output.getvalue()
        )
        runtime_rules = {item["id"]: item for item in runtime_document["rules"]}
        self.assertEqual(
            "/custom-api/[a-z]+", runtime_rules["custom_api_path"]["pattern"]
        )
        self.assertNotIn("jwt_token", runtime_rules)

        invalid_yaml_list = (
            "rules:\n  - id: duplicate\n    enabled: true\n    pattern: x\n  - id: duplicate\n    enabled: false\n    pattern: y\n",
            "rules:\n  - id: custom_without_pattern\n    enabled: true\n",
            "rules:\n  - id: invalid_enabled\n    enabled: 'yes'\n    pattern: x\n",
        )
        for invalid_yaml in invalid_yaml_list:
            with self.assertRaises(ValueError):
                module.parse_wih_rule_yaml(invalid_yaml)

    def test_wih_rule_switches_are_exposed_and_used_by_worker(self):
        route = (ROOT / "backend/app/routes/system_config.py").read_text(
            encoding="utf-8"
        )
        info_hunter = (ROOT / "backend/app/services/infoHunter.py").read_text(
            encoding="utf-8"
        )
        settings = (ROOT / "frontend/src/views/SystemSettings.vue").read_text(
            encoding="utf-8"
        )

        self.assertIn('"wih_rule_config": wih_rule_config', route)
        self.assertIn('"wih_rule_options": wih_rule_options', route)
        self.assertIn("parse_wih_rule_yaml", route)
        self.assertIn("@ns.route('/wih_rules')", route)
        self.assertIn("@ns.route('/wih_rules/reset')", route)
        self.assertIn("write_runtime_wih_rules", info_hunter)
        self.assertIn("self.wih_rule_path", info_hunter)
        self.assertIn("WIH 信息提取规则", settings)
        self.assertIn("generalForm.wih_rule_config[option.key]", settings)
        self.assertIn("wihRuleGroups", settings)
        self.assertIn("编辑 WIH 完整规则 YAML", settings)
        self.assertIn("saveWihRules", settings)
        self.assertIn("resetWihRules", settings)

    def test_riskbird_company_query_uses_cookie_token_and_known_dimensions(self):
        client = (ROOT / "backend" / "app" / "services" / "riskbirdClient.py").read_text(
            encoding="utf-8"
        )
        task = (ROOT / "backend" / "app" / "tasks" / "company_query.py").read_text(
            encoding="utf-8"
        )
        route = (ROOT / "backend" / "app" / "routes" / "icp.py").read_text(
            encoding="utf-8"
        )

        self.assertIn('self.cookies = {"token": self.token}', client)
        self.assertIn("/riskbird-api/api/v1/companies/fast-search", client)
        self.assertIn("/api/ent/query", client)
        self.assertIn("/riskbird-api/api/v1/companies/dimension/list/", client)
        for dimension in (
            "companyInvest", "propertyTm", "propertyIcp", "propertyApp",
            "propertyIcpApp", "propertyMiniprogram", "propertyIcpLittle",
            "propertyIcpQuick",
        ):
            self.assertIn(dimension, task)
        self.assertIn('"phone"', route)
        self.assertIn('"email"', route)
        self.assertIn('"servicename"', task)
        self.assertIn('"icpnumS"', task)
        self.assertIn("_normalize_company_asset", route)

    def test_task_excel_export_includes_all_nonempty_result_types(self):
        source = (ROOT / "backend" / "app" / "routes" / "export.py").read_text(
            encoding="utf-8"
        )
        task_detail = (ROOT / "frontend" / "src" / "views" / "TaskDetail.vue").read_text(
            encoding="utf-8"
        )
        for collection in (
            "fileleak", "url", "vuln", "nuclei_result", "cert",
            "npoc_service", "cip", "wih", "stat_finger",
        ):
            self.assertIn('(\"{}\",'.format(collection), source)
        self.assertIn("CLEAN_EXPORT_SHEETS", source)
        self.assertIn("build_clean_collection_xl", source)
        self.assertIn('projection = {"body": 0}', source)
        self.assertIn('projection["favicon.data"] = 0', source)
        self.assertIn('value.startswith(("=", "+", "-", "@"))', source)
        self.assertIn("DETAIL_EXPORT_COLLECTIONS", source)
        self.assertIn("build_task_info_xl", source)
        self.assertIn("WIH信息收集", source)
        self.assertIn("format_fingers", source)
        self.assertIn("端口详情（端口/协议 | 服务 | 产品版本）", source)
        self.assertIn('("syslog", "任务日志")', source)
        self.assertIn("Favicon图标", source)
        self.assertIn("站点截图", source)
        self.assertIn("关联站点（URL | 标题 | 状态码）", source)
        self.assertNotIn('("site", "站点详情")', source)
        self.assertNotIn('("ip", "IP详情")', source)
        self.assertNotIn('("domain", "域名详情")', source)
        self.assertIn("/export/detail/${taskId}/${activeTab.value}", task_detail)
        self.assertIn("spreadsheetml.sheet", task_detail)
        self.assertIn(".xlsx`", task_detail)
        self.assertNotIn("type: 'text/plain;charset=utf-8'", task_detail)

        asset_search = (
            ROOT / "frontend" / "src" / "views" / "AssetSearch.vue"
        ).read_text(encoding="utf-8")
        self.assertIn("/export/global/${activeTab.value}", asset_search)
        self.assertIn("spreadsheetml.sheet", asset_search)
        self.assertIn(".xlsx`", asset_search)
        self.assertNotIn("XINGXUN_Global_${activeTab.value}_Export.txt", asset_search)
        self.assertIn("GLOBAL_EXPORT_COLLECTIONS", source)
        self.assertIn("class XingxunGlobalExport", source)
        finger_modal = (
            ROOT / "frontend" / "src" / "views" / "FingerprintSitesModal.vue"
        ).read_text(encoding="utf-8")
        task_detail = (
            ROOT / "frontend" / "src" / "views" / "TaskDetail.vue"
        ).read_text(encoding="utf-8")
        stat_route = (
            ROOT / "backend" / "app" / "routes" / "stat_finger.py"
        ).read_text(encoding="utf-8")
        self.assertIn("FingerprintSitesModal", asset_search)
        self.assertIn("FingerprintSitesModal", task_detail)
        self.assertIn("pagination.total", finger_modal)
        self.assertIn("if (props.taskId) params.task_id", finger_modal)
        routes_base = (
            ROOT / "backend" / "app" / "routes" / "__init__.py"
        ).read_text(encoding="utf-8")
        self.assertIn('if key == "finger"', routes_base)
        self.assertIn('"$regex": "^{}$".format(re.escape(args[key]))', routes_base)
        self.assertIn("build_global_finger_stats", stat_route)
        self.assertIn('"site": "$site"', stat_route)
        self.assertIn('"$type": "string"', stat_route)
        self.assertIn("include_sites=True", source)

    def test_task_excel_export_cleans_nested_values_without_duplicate_sheets(self):
        import json
        import re
        from openpyxl import Workbook
        from openpyxl.styles import Alignment, Font

        source = (ROOT / "backend" / "app" / "routes" / "export.py").read_text(
            encoding="utf-8"
        )
        tree = ast.parse(source)
        sheet_node = next(
            node for node in tree.body
            if isinstance(node, ast.Assign)
            and any(isinstance(target, ast.Name) and target.id == "CLEAN_EXPORT_SHEETS"
                    for target in node.targets)
        )
        sheets = ast.literal_eval(sheet_node.value)
        self.assertEqual(len({item[0] for item in sheets}), len(sheets))
        self.assertEqual(len({item[1] for item in sheets}), len(sheets))
        self.assertFalse(any(title.endswith("详情") for _, title in sheets))

        class_node = next(
            node for node in tree.body
            if isinstance(node, ast.ClassDef) and node.name == "SaveTask"
        )
        namespace = {
            "json": json,
            "re": re,
            "Workbook": Workbook,
            "Alignment": Alignment,
            "Font": Font,
            "MAX_EXCEL_CELL_LENGTH": 32767,
        }
        exec(compile(ast.Module(body=[class_node], type_ignores=[]), "export.py", "exec"), namespace)
        saver = namespace["SaveTask"]("task-1")

        site = saver.clean_document("site", {
            "site": "https://example.test",
            "finger": [
                {"name": "Nginx", "confidence": "80"},
                {"name": "ThinkPHP", "version": "6"},
                {"name": "Nginx"},
            ],
            "headers": "Server: nginx\r\nX-Test: 1",
            "tags": [{"name": "入口"}, "生产"],
        })
        self.assertEqual(site["指纹"], "Nginx\nThinkPHP")
        self.assertEqual(site["响应头"], "Server: nginx\nX-Test: 1")
        self.assertEqual(site["标签"], "入口\n生产")
        self.assertNotIn("confidence", site["指纹"])

        service = saver.clean_document("service", {
            "service_name": "http",
            "service_info": [
                {"ip": "192.0.2.1", "port_id": 80, "product": "nginx", "version": "1.24"},
                {"ip": "192.0.2.2", "port_id": 8080},
            ],
        })
        self.assertEqual(len(service), 2)
        self.assertEqual(service[0]["IP"], "192.0.2.1")
        self.assertEqual(service[0]["产品"], "nginx")
        self.assertEqual(service[1]["端口"], 8080)
        self.assertEqual(saver.serialize_cell("-"), "-")
        self.assertEqual(saver.serialize_cell("=1+1"), "'=1+1")

    def test_query_tasks_use_dedicated_queue_and_stale_tasks_are_skipped(self):
        modules = (ROOT / "backend" / "app" / "modules" / "__init__.py").read_text(
            encoding="utf-8"
        )
        celerytask = (ROOT / "backend" / "app" / "celerytask.py").read_text(
            encoding="utf-8"
        )
        worker = (ROOT / "backend" / "start_worker_prod.sh").read_text(
            encoding="utf-8"
        )

        self.assertIn('QUERY_TASK = "querytask"', modules)
        self.assertGreaterEqual(
            celerytask.count("@celery.task(queue=CeleryRoutingKey.QUERY_TASK)"),
            2,
        )
        self.assertIn("no longer exists, skip stale Celery message", celerytask)
        self.assertIn("worker -Q querytask", worker)
        self.assertIn("XINGXUN_QUERY_CONCURRENCY", worker)

    def test_docker_compose_layout(self):
        compose = (ROOT / "docker-compose.yml").read_text(encoding="utf-8")
        dockerfile = (ROOT / "Dockerfile").read_text(encoding="utf-8")
        data_readme = (ROOT / "data" / "README.md").read_text(encoding="utf-8")

        self.assertTrue(compose.startswith('version: "2.4"\n'))
        self.assertNotIn("\nname: xingxun\n", "\n" + compose)
        self.assertNotIn("RUN --mount=", dockerfile)
        self.assertIn(
            "chmod +x /usr/bin/wait-for-it.sh wait-for-it.sh",
            dockerfile,
        )
        self.assertIn("mongodb-xingxun", data_readme)
        self.assertIn("rabbitmq-xingxun", data_readme)

    def test_application_image_excludes_build_dependencies_and_caches(self):
        dockerfile = (ROOT / "Dockerfile").read_text(encoding="utf-8")
        icp_dockerfile = (ROOT / "backend" / "icp_query" / "Dockerfile").read_text(
            encoding="utf-8"
        )
        dockerignore = (ROOT / ".dockerignore").read_text(encoding="utf-8")
        runtime = dockerfile[dockerfile.rindex("FROM python:3.8-slim-bullseye"):]

        self.assertIn("AS app-builder", dockerfile)
        self.assertIn("AS node-deps", dockerfile)
        self.assertIn("pip wheel --wheel-dir /wheels", dockerfile)
        self.assertIn("PIP_FALLBACK_INDEX_URL", dockerfile)
        self.assertIn("PIP_FALLBACK_INDEX_URL", icp_dockerfile)
        self.assertIn("npm ci --omit=dev", dockerfile)
        self.assertIn("npm cache clean --force", dockerfile)
        self.assertIn("pip install --no-cache-dir --no-index", runtime)
        # 安全工具改由「工具库」按需安装，镜像内不再编译或预置 nmap、nuclei。
        self.assertNotIn("/opt/nmap", dockerfile)
        self.assertNotIn("/opt/security-tools", dockerfile)
        self.assertNotIn("/root/nuclei-templates", dockerfile)
        self.assertNotIn("nmap --version", runtime)
        self.assertNotIn("nuclei -version", runtime)
        self.assertNotIn("npm install -g", dockerfile)

        for package in (
            "gcc",
            "g++",
            "make",
            "automake",
            "autoconf",
            "libtool",
            "python3-dev",
            "libffi-dev",
            "libssl-dev",
            "libxml2-dev",
            "libxslt1-dev",
            "zlib1g-dev",
        ):
            self.assertNotIn(package, runtime)

        for path in (
            "backend/app/tools/node_modules",
            "backend/app/tmp",
            "backend/app/tmp_screenshot",
            "backend/xingxun-npoc/build",
            "backend/xingxun-npoc/*.egg-info",
        ):
            self.assertIn(path, dockerignore)

    def test_runtime_cpu_limits_are_configurable_and_conservative(self):
        compose = (ROOT / "docker-compose.yml").read_text(encoding="utf-8")
        env_example = (ROOT / ".env.example").read_text(encoding="utf-8")
        performance = (ROOT / "backend" / "app" / "utils" / "performance_config.py").read_text(
            encoding="utf-8"
        )
        worker = (ROOT / "backend" / "start_worker_prod.sh").read_text(encoding="utf-8")
        web = (ROOT / "backend" / "start_web_prod.sh").read_text(encoding="utf-8")

        for marker in (
            'cpus: "${XINGXUN_WEB_CPUS:-0.50}"',
            'cpus: "${XINGXUN_WORKER_CPUS:-0.60}"',
            'cpus: "${XINGXUN_RABBITMQ_CPUS:-0.30}"',
        ):
            self.assertIn(marker, compose)

        for marker in (
            "XINGXUN_WEB_CPUS",
            "XINGXUN_WORKER_CPUS",
        ):
            self.assertIn(marker, env_example)

        for marker in (
            "XINGXUN_CELERY_MAX_CONCURRENCY",
            "XINGXUN_MAX_IO_CONCURRENCY",
            "XINGXUN_NMAP_MAX_PARALLELISM",
            "XINGXUN_NUCLEI_RATE_LIMIT",
        ):
            self.assertNotIn(marker, compose)
            self.assertNotIn(marker, env_example)
            self.assertIn(marker, performance)

        self.assertIn('conn_db("system_config").find_one({"_id": "performance"})', performance)
        self.assertIn('"default": 2', performance)
        self.assertIn("nice -n 5 celery", worker)
        self.assertIn("--max-tasks-per-child", worker)
        self.assertIn("get_performance_config", worker)
        self.assertIn("get_web_process_config", web)
        self.assertIn("--max-requests 1000", web)

    def test_python_sources_parse(self):
        errors = []
        for root in (ROOT / "backend" / "app", ROOT / "updater"):
            for path in root.rglob("*.py"):
                if "node_modules" in path.parts:
                    continue
                try:
                    ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
                except (SyntaxError, UnicodeError) as exc:
                    errors.append("{}: {}".format(path, exc))
        self.assertEqual([], errors)


class FunctionalRegressionTest(unittest.TestCase):
    def source(self, relative_path):
        return (ROOT / relative_path).read_text(encoding="utf-8")

    def test_icp_and_company_tasks_are_generation_guarded(self):
        route_source = self.source("backend/app/routes/icp.py")
        control_source = self.source("backend/app/tasks/task_control.py")
        icp_source = self.source("backend/app/tasks/icp.py")
        company_source = self.source("backend/app/tasks/company_query.py")

        self.assertIn("def dispatch_query_task", route_source)
        self.assertGreaterEqual(route_source.count('"run_id":'), 4)
        self.assertIn("if not task_id or not run_id", control_source)
        self.assertIn('query = {"_id": ObjectId(task_id), "run_id": run_id}', control_source)
        self.assertIn("is_task_run_active", icp_source)
        self.assertIn("is_task_run_active", company_source)
        self.assertNotIn("所有查询均为空，自动删除任务", company_source)

    def test_monitor_task_is_stored_before_celery_dispatch(self):
        source = self.source("backend/app/scheduler.py")
        submit_job = source[source.index("def submit_job"):source.index("def update_job_run")]

        self.assertLess(
            submit_job.index('conn("task").insert_one(task_data_record)'),
            submit_job.index("celerytask.xingxun_task.delay"),
        )
        self.assertIn('"task_id": task_id', submit_job)
        self.assertIn('"status": TaskStatus.ERROR', submit_job)

    def test_monitor_worker_reuses_and_finishes_precreated_task(self):
        source = self.source("backend/app/tasks/scheduler.py")

        self.assertIn("task_id=task_id", source)
        self.assertGreaterEqual(
            source.count("_finish_precreated_task(task_id, TaskStatus.ERROR"),
            4,
        )
        self.assertIn(
            'executor.base_update_task.update_task_field("end_time", utils.curr_date())',
            source,
        )

    def test_task_dispatch_failure_remains_visible(self):
        source = self.source("backend/app/helpers/task.py")
        submit_task = source[source.index("def submit_task("):source.index("def submit_task_task(")]

        self.assertIn('"status": TaskStatus.ERROR', submit_task)
        self.assertIn('"error_msg": str(e)', submit_task)
        self.assertNotIn("delete_one", submit_task)

    def test_monitor_scheduler_branches_and_filters_match(self):
        scheduler_source = self.source("backend/app/scheduler.py")
        task_list_source = self.source("frontend/src/views/TaskList.vue")

        self.assertIn('elif scope_type == "wih_update_monitor"', scheduler_source)
        self.assertIn('value="asset_site_update"', task_list_source)
        self.assertIn('value="asset_wih_update"', task_list_source)

    def test_worker_processes_are_supervised(self):
        source = self.source("backend/start_worker_prod.sh")

        self.assertIn("wait -n", source)
        self.assertIn("trap 'shutdown; exit 0' TERM INT", source)
        self.assertIn("XINGXUNTASK_PID=$!", source)
        self.assertIn("GITHUB_PID=$!", source)
        self.assertIn("SCHEDULER_PID=$!", source)

    def test_scanning_engines_apply_cpu_safe_limits(self):
        base_thread = self.source("backend/app/services/baseThread.py")
        dns_query = self.source("backend/app/services/dns_query.py")
        screenshot = self.source("backend/app/services/siteScreenshot.py")
        npoc = self.source("backend/app/services/npoc.py")
        massdns = self.source("backend/app/services/massdns.py")
        nuclei = self.source("backend/app/services/nuclei_scan.py")
        nmap = self.source("backend/app/services/portScan.py")
        settings = self.source("frontend/src/views/SystemSettings.vue")

        self.assertIn("clamp_concurrency(concurrency)", base_thread)
        self.assertIn("ThreadPoolExecutor(max_workers=max_workers)", dns_query)
        self.assertIn("XINGXUN_SCREENSHOT_MAX_CONCURRENCY", screenshot)
        self.assertIn("XINGXUN_NPOC_MAX_CONCURRENCY", npoc)
        self.assertIn("clamp_int(concurrent, 100, 1, 5000)", massdns)
        self.assertNotIn("get_cpu_capacity", massdns)
        self.assertNotIn("MassDNS并发已按容器CPU", massdns)
        self.assertNotIn("XINGXUN_MASSDNS_MAX_CONCURRENCY", massdns)
        self.assertIn('"-c {}".format(self.concurrency)', nuclei)
        self.assertIn('"-rl {}".format(self.rate_limit)', nuclei)
        self.assertIn("XINGXUN_NMAP_MAX_PARALLELISM", nmap)
        self.assertIn("XINGXUN_NMAP_MAX_RATE", nmap)
        self.assertNotIn("max(self.min_rate, 800)", nmap)
        self.assertNotIn("max(self.parallelism, 128)", nmap)
        self.assertIn('v-for="group in performanceGroups"', settings)
        self.assertIn(':min="option.minimum"', settings)
        self.assertIn(':max="option.maximum"', settings)
        self.assertIn('option.restart_required', settings)
        self.assertIn('未手动修改时使用代码内置默认值', settings)
        self.assertNotIn('未手动修改时使用 .env', settings)

    def test_github_and_fofa_dispatch_failures_remain_visible(self):
        github_source = self.source("backend/app/utils/github_task.py")
        fofa_source = self.source("backend/app/routes/taskFofa.py")
        submit_github = github_source[
            github_source.index("def submit_github_task"):
            github_source.index("def github_cron_run")
        ]

        self.assertNotIn("delete_one", submit_github)
        self.assertIn('"status": TaskStatus.ERROR', submit_github)
        self.assertIn("if isinstance(task_data, str):", github_source)
        self.assertIn("return submit_task(task_data)", fofa_source)
        self.assertNotIn("celerytask.xingxun_task.delay", fofa_source)

    def test_task_sync_locks_before_dispatch(self):
        source = self.source("backend/app/routes/task.py")
        sync_block = source[source.index("class SyncTask"):source.index("sync_scope_fields")]

        self.assertLess(
            sync_block.index("sync_status\": TaskSyncStatus.WAITING"),
            sync_block.index("celerytask.xingxun_task.delay"),
        )
        self.assertIn('"sync_status": TaskSyncStatus.ERROR', sync_block)
        self.assertNotIn("find_one_and_replace", sync_block)

    def test_task_schedule_updates_after_successful_dispatch(self):
        source = self.source("backend/app/helpers/task_schedule.py")
        route_source = self.source("backend/app/routes/task_schedule.py")
        frontend_source = self.source("frontend/src/views/PlanningTasks.vue")
        recurrent = source[source.index("def run_recurrent_scan"):source.index("def run_future_scan")]
        future = source[source.index("def run_future_scan"):source.index("def find_task_schedule")]

        self.assertLess(
            recurrent.index("submit_task_schedule(item)"),
            recurrent.index('item["run_number"]'),
        )
        self.assertLess(
            future.index("submit_task_schedule(item)"),
            future.index('item["status"] = TaskScheduleStatus.DONE'),
        )
        self.assertIn('item["status"] = TaskScheduleStatus.ERROR', future)
        self.assertIn(
            'item.get("status") != TaskScheduleStatus.SCHEDULED',
            route_source,
        )
        self.assertIn("record.status !== 'scheduled'", frontend_source)
        self.assertIn("record.status !== 'stop'", frontend_source)

    def test_paused_monitor_manual_run_and_concurrency_lock(self):
        scheduler_source = self.source("backend/app/scheduler.py")
        worker_source = self.source("backend/app/tasks/scheduler.py")

        run_job = scheduler_source[scheduler_source.index("def run_job"):scheduler_source.index("def find_job")]
        self.assertNotIn("recover_job(job_id)", run_job)
        self.assertIn("manual_run=True", run_job)
        self.assertIn("def acquire_job_run", scheduler_source)
        self.assertIn("active_task_id", scheduler_source)
        self.assertIn("def release_job_run", scheduler_source)
        self.assertIn("manual_run=False", worker_source)
        self.assertIn('options.get("scheduler_id")', scheduler_source)
        stop_active = scheduler_source[
            scheduler_source.index("def stop_job_active_tasks"):
            scheduler_source.index("def remove_scope_target_jobs")
        ]
        self.assertIn('{"options.job_id": job_id}', stop_active)
        self.assertIn('{"options.scheduler_id": job_id}', stop_active)
        remove_target = scheduler_source[
            scheduler_source.index("def remove_scope_target_jobs"):
            scheduler_source.index("def stop_job(")
        ]
        self.assertIn("normalized_target", remove_target)
        self.assertIn("str(value).lower()", remove_target)
        scheduler_loop = scheduler_source[
            scheduler_source.index("def asset_monitor_scheduler"):
            scheduler_source.index("def cleanup_zombie_tasks")
        ]
        self.assertNotIn("find_one_and_replace", scheduler_loop)
        update_run = scheduler_source[
            scheduler_source.index("def update_job_run"):
            scheduler_source.index("def asset_monitor_scheduler")
        ]
        self.assertNotIn("find_one_and_replace", update_run)
        self.assertIn('"status": SchedulerStatus.STOP', update_run)

    def test_batch_task_stop_validates_before_mutating(self):
        source = self.source("backend/app/routes/task.py")
        block = source[
            source.index("class BatchStopTask"):
            source.index("class StopTask")
        ]
        self.assertLess(block.index("find_one"), block.index("stop_task(task_id)"))
        self.assertIn("return result", block)

    def test_massdns_architecture_mismatch_fails_during_build(self):
        dockerfile = self.source("Dockerfile")
        self.assertIn("当前源码仅包含 x86-64 MassDNS", dockerfile)
        self.assertIn('test "$(dpkg --print-architecture)" = "amd64"', dockerfile)

    def test_github_threat_manual_runs_are_asynchronous(self):
        route_source = self.source("backend/app/routes/github_threat.py")
        celery_source = self.source("backend/app/celerytask.py")
        modules_source = self.source("backend/app/modules/__init__.py")
        threat_source = self.source("backend/app/tasks/github_threat_monitor.py")
        worker_source = self.source("backend/start_worker_prod.sh")
        frontend_source = self.source("frontend/src/views/GithubManage.vue")

        self.assertEqual(
            3,
            route_source.count('dispatch_threat_intelligence_task("'),
        )
        self.assertIn("def github_threat_task", celery_source)
        self.assertIn(
            "@celery.task(queue=CeleryRoutingKey.THREAT_TASK)",
            celery_source,
        )
        self.assertIn('THREAT_TASK = "threattask"', modules_source)
        self.assertIn("def acquire_threat_lock", threat_source)
        self.assertIn("def dispatch_threat_intelligence_task", threat_source)
        self.assertIn("def run_threat_intelligence_task", threat_source)
        self.assertIn("def normalize_threat_interval", threat_source)
        self.assertIn('utils.conn_db("runtime_lock")', threat_source)
        self.assertIn("def parse_radar_config", route_source)
        self.assertEqual(3, route_source.count("enabled, interval = parse_radar_config()"))
        self.assertIn("worker -Q threattask", worker_source)
        self.assertIn("THREAT_PID=$!", worker_source)
        self.assertIn("任务已下发", route_source)
        self.assertIn("任务已在执行或排队", route_source)
        self.assertNotIn("title: '扫描结束'", frontend_source)

    def test_cve_dingding_message_uses_markdown_paragraphs(self):
        source = self.source("backend/app/tasks/github_threat_monitor.py")
        self.assertIn('f"**CVE 编号：** {cve_id}\\n\\n"', source)
        self.assertIn('f"**漏洞名称：**', source)
        self.assertIn('f"**漏洞类型：**', source)
        self.assertIn('f"**风险等级：**', source)
        self.assertIn('f"**CVSS：**', source)
        self.assertIn('f"**已知在野利用：**', source)
        self.assertIn('f"**项目地址：** [{repo_url}]({repo_url})\\n\\n"', source)
        self.assertIn('f"**官方描述：**\\n\\n"', source)

    def test_syslog_routes_do_not_return_internal_ttl_datetime(self):
        dashboard_source = self.source("backend/app/routes/dashboard.py")
        syslog_source = self.source("backend/app/routes/syslog.py")

        self.assertIn('{"_id": 0, "created_at": 0}', dashboard_source)
        self.assertIn("collection.find(query, {'created_at': 0})", syslog_source)

    def test_github_monitor_stop_delete_and_dispatch_are_guarded(self):
        utils_source = self.source("backend/app/utils/github_task.py")
        route_source = self.source("backend/app/routes/github_scheduler.py")
        github_task_route = self.source("backend/app/routes/github_task.py")
        celery_source = self.source("backend/app/celerytask.py")
        task_source = self.source("backend/app/tasks/github.py")
        search_source = self.source("backend/app/services/githubSearch.py")
        frontend_source = self.source("frontend/src/views/GithubManage.vue")

        for marker in (
            "active_task_id",
            "def claim_github_monitor_run",
            "def release_github_scheduler_lock",
            "def stop_github_scheduler_tasks",
            "def github_scheduler_has_active_task",
        ):
            self.assertIn(marker, utils_source)

        self.assertIn("claim_github_monitor_run", celery_source)
        self.assertIn("skip stale message", celery_source)
        self.assertIn("release_github_scheduler_lock", task_source)
        self.assertIn("stop_github_scheduler_tasks(_id)", utils_source)
        self.assertNotIn("find_one_and_replace", utils_source)

        terminal_check = celery_source.index(
            'item.get("status") in [TaskStatus.STOP, TaskStatus.ERROR, TaskStatus.DONE]'
        )
        monitor_claim = celery_source.index(
            "if action == CeleryAction.GITHUB_TASK_MONITOR:"
        )
        self.assertLess(terminal_check, monitor_claim)
        self.assertGreaterEqual(task_source.count("if not Config.GITHUB_TOKEN:"), 2)
        self.assertIn("transient_error =", search_source)
        self.assertIn("raise\n", search_source)

        run_once = utils_source[
            utils_source.index("def run_github_scheduler_once"):
            utils_source.index("def github_cron_run")
        ]
        self.assertIn('"manual_run": True', run_once)
        self.assertIn("github_scheduler_has_active_task", run_once)
        self.assertNotIn("last_run_", run_once)
        self.assertNotIn("next_run_", run_once)
        self.assertNotIn("run_number", run_once)
        self.assertIn("@ns.route('/run_once/')", route_source)
        self.assertIn('data.get("manual_run", False)', celery_source)
        self.assertIn("立即执行", frontend_source)
        self.assertIn("/github_scheduler/run_once/", frontend_source)
        stop_task = github_task_route[
            github_task_route.index("class StopXingxunGithubTask"):
        ]
        self.assertLess(
            stop_task.index("tasks.append(task_data)"),
            stop_task.index("for task_data in tasks"),
        )
        self.assertIn("taskCanBatchStop", frontend_source)
        self.assertIn("taskCanBatchDelete", frontend_source)
        self.assertIn(':disabled="record.status !== \'stop\'"', frontend_source)

    def test_dictionary_files_can_be_managed_without_exposing_builtin_files(self):
        manager_source = self.source("backend/app/utils/dictionary_file_manager.py")
        asset_route = self.source("backend/app/routes/dictionary.py")
        brute_route = self.source("backend/app/routes/brute_dict.py")
        frontend_source = self.source("frontend/src/views/SystemSettings.vue")

        for marker in (
            "def validate_dictionary_name",
            "MAX_DICTIONARY_FILE_SIZE",
            "def create_dictionary_file",
            "def create_dictionary_from_upload",
            "def rename_dictionary_file",
            "def delete_dictionary_file",
            "os.path.commonpath",
        ):
            self.assertIn(marker, manager_source)

        for route_source in (asset_route, brute_route):
            for route in (
                "@ns.route('/file/create')",
                "@ns.route('/file/upload')",
                "@ns.route('/file/rename')",
                "@ns.route('/file/delete')",
            ):
                self.assertIn(route, route_source)
            self.assertIn("BUILTIN_DICT_NAMES", route_source)
            self.assertIn("get_dictionary_path", route_source)

        self.assertIn("handleDictionaryUpload", frontend_source)
        self.assertIn("handleCreateDictionary", frontend_source)
        self.assertIn("handleRenameDictionary", frontend_source)
        self.assertIn("handleDeleteDictionaryFile", frontend_source)
        self.assertIn("unifiedSelectedBuiltin", frontend_source)
        self.assertIn("info-circle-outlined", frontend_source)
        self.assertIn("只影响侧边栏“企业资产查询”", frontend_source)

    def test_syslog_storage_and_display_are_bounded_and_filterable(self):
        utils_source = self.source("backend/app/utils/__init__.py")
        route_source = self.source("backend/app/routes/syslog.py")
        dashboard_route = self.source("backend/app/routes/dashboard.py")
        dashboard_view = self.source("frontend/src/views/Dashboard.vue")

        self.assertIn("_LOG_MESSAGE_MAX_LENGTH = 4000", utils_source)
        self.assertIn("_sanitize_log_message", utils_source)
        self.assertIn("message_truncated", utils_source)
        self.assertIn("_last_emit_error_at", utils_source)
        self.assertIn("scope", route_source)
        self.assertIn("start_time", route_source)
        self.assertIn("after_id", route_source)
        self.assertIn("{'important': True}", dashboard_route)
        self.assertIn("logHistoryScope", dashboard_view)
        self.assertIn("logHistoryTimeRange", dashboard_view)
        self.assertIn("copyLogMessage", dashboard_view)
        self.assertIn('"_resolve_public_ips": "公网IP解析"', utils_source)
        self.assertIn('"set_domain_info_list": "监控域名整理"', utils_source)
        self.assertIn("@ns.route('/cleanup/preview')", route_source)
        self.assertIn("@ns.route('/cleanup')", route_source)
        self.assertIn("build_syslog_cleanup_query", route_source)
        self.assertIn("openLogCleanup", dashboard_view)
        self.assertIn("previewLogCleanup", dashboard_view)
        self.assertIn("confirmLogCleanup", dashboard_view)
        self.assertEqual(
            2, dashboard_view.count(
                ':getPopupContainer="getLogCleanupPopupContainer"'
            )
        )
        self.assertIn("closest?.('.ant-modal-content')", dashboard_view)
        self.assertIn("不会删除任务、资产、扫描结果或Docker容器日志", dashboard_view)
        self.assertNotIn('<a-select-option value="success">', dashboard_view)

    def test_syslog_cleanup_query_validates_range_and_scope(self):
        path = ROOT / "backend" / "app" / "utils" / "syslog_cleanup.py"
        spec = importlib.util.spec_from_file_location(
            "syslog_cleanup_for_test", path
        )
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)

        all_query = module.build_syslog_cleanup_query(
            "all", "2026-07-01 00:00:00", "2026-07-22 23:59:59"
        )
        self.assertIn("$or", all_query)
        self.assertEqual(all_query["$or"][0]["created_at"]["$gte"].year, 2026)
        self.assertEqual(
            all_query["$or"][1]["create_time"]["$lte"],
            "2026-07-22 23:59:59",
        )

        task_query = module.build_syslog_cleanup_query(
            "task", "2026-07-01 00:00:00", "2026-07-22 23:59:59"
        )
        self.assertEqual(
            task_query["$and"][1]["task_id"]["$nin"],
            [None, "", "global"],
        )

        invalid_cases = (
            ("unknown", "2026-07-01 00:00:00", "2026-07-22 23:59:59"),
            ("all", "2026-07-23 00:00:00", "2026-07-22 23:59:59"),
            ("all", "2026/07/01", "2026-07-22 23:59:59"),
        )
        for scope, start_time, end_time in invalid_cases:
            with self.assertRaises(ValueError):
                module.build_syslog_cleanup_query(scope, start_time, end_time)

    def test_syslog_history_titles_are_translated_for_existing_records(self):
        utils_source = self.source("backend/app/utils/__init__.py")
        self.assertIn("stored_title == raw_title", utils_source)
        self.assertIn(
            'item["title"] = _LOG_TITLE_MAP.get(raw_title, raw_title)',
            utils_source,
        )

    def test_system_config_update_event_has_initialized_logger(self):
        source = self.source("backend/app/routes/system_config.py")
        self.assertIn("from app.utils import auth, get_logger", source)
        self.assertIn("logger = get_logger()", source)
        self.assertLess(
            source.index("logger = get_logger()"),
            source.index("系统全局配置已更新"),
        )

    def test_syslog_retention_is_configurable_and_updates_ttl_immediately(self):
        class DeleteResult:
            deleted_count = 4

        class FakeCollection:
            def __init__(self):
                self.dropped = []
                self.created = []
                self.deleted_query = None

            def list_indexes(self):
                return [{
                    "name": "created_at_1",
                    "key": {"created_at": 1},
                    "expireAfterSeconds": 30 * 86400,
                }]

            def drop_index(self, name):
                self.dropped.append(name)

            def create_index(self, keys, **kwargs):
                self.created.append((keys, kwargs))

            def delete_many(self, query):
                self.deleted_query = query
                return DeleteResult()

        collection = FakeCollection()
        app_module = types.ModuleType("app")
        utils_module = types.ModuleType("app.utils")
        conn_module = types.ModuleType("app.utils.conn")
        conn_module.conn_db = lambda name: collection
        path = ROOT / "backend" / "app" / "utils" / "syslog_retention.py"
        spec = importlib.util.spec_from_file_location("syslog_retention_test", path)
        module = importlib.util.module_from_spec(spec)
        with patch.dict(sys.modules, {
            "app": app_module,
            "app.utils": utils_module,
            "app.utils.conn": conn_module,
        }):
            spec.loader.exec_module(module)

        self.assertEqual(4, module.ensure_syslog_retention(7))
        self.assertEqual(["created_at_1"], collection.dropped)
        self.assertEqual(7 * 86400, collection.created[0][1]["expireAfterSeconds"])
        self.assertIn("$or", collection.deleted_query)

        performance = self.source("backend/app/utils/performance_config.py")
        route = self.source("backend/app/routes/system_config.py")
        dashboard = self.source("backend/app/routes/dashboard.py")
        settings = self.source("frontend/src/views/SystemSettings.vue")
        self.assertIn('"syslog_retention_days"', performance)
        self.assertIn('"default": 30', performance)
        self.assertIn('"effect_label": "即时生效"', performance)
        self.assertIn("ensure_syslog_retention", route)
        self.assertIn("ensure_syslog_retention", dashboard)
        self.assertIn("option.effect_label || '新任务生效'", settings)
        self.assertIn("originalSyslogRetentionDays", settings)
        self.assertIn("确认缩短页面日志保留时间", settings)
        self.assertIn("确认保存并清理", settings)


if __name__ == "__main__":
    unittest.main()
