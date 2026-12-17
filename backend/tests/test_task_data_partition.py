import importlib.util
import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parents[2]


def load_task_query_module():
    path = ROOT / "backend" / "app" / "utils" / "task_query.py"
    spec = importlib.util.spec_from_file_location("task_query", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class TaskDataPartitionTest(unittest.TestCase):
    def test_task_query_excludes_asset_scope_copies(self):
        task_query = load_task_query_module()

        query = task_query.build_task_data_query("task-1")

        self.assertEqual("task-1", query["task_id"])
        self.assertEqual({"$in": [None, ""]}, query["scope_id"])

    def test_task_query_keeps_additional_filters(self):
        task_query = load_task_query_module()

        query = task_query.build_task_data_query(
            "task-1",
            {"ip_type": "PUBLIC"},
        )

        self.assertEqual("PUBLIC", query["ip_type"])
        self.assertEqual({"$in": [None, ""]}, query["scope_id"])

    def test_task_scope_query_only_matches_synced_assets(self):
        task_query = load_task_query_module()

        query = task_query.build_task_scope_data_query("task-1")

        self.assertEqual("task-1", query["task_id"])
        self.assertEqual(
            {"$exists": True, "$nin": [None, ""]},
            query["scope_id"],
        )

    def test_task_delete_uses_separate_raw_and_scope_flags(self):
        route_source = (
            ROOT / "backend" / "app" / "routes" / "task.py"
        ).read_text(encoding="utf-8")

        self.assertIn("'del_task_data'", route_source)
        self.assertIn("'del_scope_data'", route_source)
        self.assertIn("build_task_scope_data_query(task_id)", route_source)

    def test_task_detail_and_asset_sync_use_partition_query(self):
        route_source = (
            ROOT / "backend" / "app" / "routes" / "__init__.py"
        ).read_text(encoding="utf-8")
        sync_source = (
            ROOT / "backend" / "app" / "services" / "syncAsset.py"
        ).read_text(encoding="utf-8")

        self.assertIn("collection in TASK_RESULT_COLLECTIONS", route_source)
        self.assertIn("build_task_data_query(task_id, query)", route_source)
        self.assertIn("build_task_data_query(self.task_id)", sync_source)

    def test_global_asset_search_has_unique_group_keys(self):
        route_source = (
            ROOT / "backend" / "app" / "routes" / "__init__.py"
        ).read_text(encoding="utf-8")

        self.assertIn("GLOBAL_RESULT_GROUP_KEYS", route_source)
        self.assertIn("build_global_dedup_data", route_source)
        self.assertIn('"related_task_ids"', route_source)
        self.assertIn('"related_scope_ids"', route_source)


if __name__ == "__main__":
    unittest.main()
