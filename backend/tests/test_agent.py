"""Agent首版的轻量单元与安全策略测试；通过替身避免连接数据库和外部模型。"""
import importlib.util
import sys
import types
import unittest
from pathlib import Path
from unittest.mock import patch


ROOT = Path(__file__).resolve().parents[1]


def load_agent_module():
    """提供应用依赖替身，导入 Agent 模块但不连接 MongoDB。"""
    app_module = types.ModuleType("app")
    config_module = types.ModuleType("app.config")
    config_module.Config = type("Config", (), {"AUTH": True})
    utils_module = types.ModuleType("app.utils")
    utils_module.auth = lambda func: func
    utils_module.conn_db = lambda name: None
    utils_module.get_logger = lambda: __import__("logging").getLogger("agent-test")
    utils_module.user_login_header = lambda: {"type": "login", "username": "admin"}
    query_module = types.ModuleType("app.utils.task_query")
    query_module.build_task_data_query = lambda task_id: {"task_id": task_id}
    bson_module = types.ModuleType("bson")
    bson_module.ObjectId = lambda value: "oid:" + str(value)
    app_module.__path__ = []
    utils_module.__path__ = []
    with patch.dict(sys.modules, {
        "app": app_module,
        "app.config": config_module,
        "app.utils": utils_module,
        "app.utils.task_query": query_module,
        "bson": bson_module,
    }):
        path = ROOT / "app" / "agent.py"
        spec = importlib.util.spec_from_file_location("xingxun_agent_test", path)
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
    return module, utils_module, config_module


AGENT, UTILS, CONFIG = load_agent_module()


class AgentSafetyTest(unittest.TestCase):
    def test_asset_collection_is_fixed_allowlist(self):
        with self.assertRaises(ValueError):
            AGENT._run_tool("list_task_assets", {
                "task_id": "a" * 24, "collection": "system_config",
            })

    def test_tool_rejects_injected_mongo_query_arguments(self):
        with self.assertRaises(ValueError):
            AGENT._run_tool("list_tasks", {"page": 1, "filter": {"$where": "1"}})

    def test_task_id_must_be_a_24_character_hex_string(self):
        with self.assertRaises(ValueError):
            AGENT._clean_id("not-an-object-id")
        self.assertEqual("oid:" + "a" * 24, AGENT._clean_id("a" * 24))

    def test_task_text_redacts_common_credentials(self):
        text = "Authorization: Bearer secret123 https://example.test/?token=abc123 api_key=xyz"
        cleaned = AGENT._sanitize_context(text)
        self.assertNotIn("secret123", cleaned)
        self.assertNotIn("abc123", cleaned)
        self.assertNotIn("api_key=xyz", cleaned)

    def test_config_update_preserves_masked_key(self):
        collection = FakeCollection({"_id": AGENT.CONFIG_ID, "api_key": "secret", "enabled": False})
        with patch.object(AGENT, "conn_db", return_value=collection):
                with AGENT.blueprint.app_context():
                    with patch.object(AGENT, "request") as request:
                        request.method = "POST"
                        request.get_json.return_value = {"api_key": AGENT.SECRET_MASK, "enabled": True}
                        response, status = AGENT.agent_config()
        self.assertEqual(200, status)
        self.assertEqual("secret", collection.document["api_key"])
        self.assertTrue(collection.document["enabled"])
        self.assertEqual("********", response.get_json()["data"]["api_key"])

    def test_sessions_require_authenticated_platform_user(self):
        original = UTILS.user_login_header
        UTILS.user_login_header = lambda: {"type": "api", "username": "XINGXUN-API"}
        try:
            with patch.object(CONFIG.Config, "AUTH", True):
                with AGENT.blueprint.app_context():
                    with patch.object(AGENT, "request") as request:
                        request.method = "GET"
                        response, status = AGENT.agent_sessions()
            self.assertEqual(403, status)
        finally:
            UTILS.user_login_header = original


class FakeCollection:
    def __init__(self, document):
        self.document = dict(document)

    def find_one(self, query):
        return dict(self.document) if self.document else None

    def update_one(self, query, update, upsert=False):
        self.document.update(update.get("$set", {}))


if __name__ == "__main__":
    unittest.main()
