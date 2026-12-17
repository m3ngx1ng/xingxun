"""验证新安装连接约定。"""
import unittest
from pathlib import Path

import yaml


ROOT = Path(__file__).resolve().parents[2]


class FreshInstallationTest(unittest.TestCase):
    def test_compose_layout(self):
        source = (ROOT / "docker-compose.yml").read_text(encoding="utf-8")
        compose = yaml.safe_load(source)
        self.assertEqual(
            set(compose["services"]),
            {"xingxun-web", "xingxun-worker", "xingxun-frontend", "mongodb", "rabbitmq", "icp_query"},
        )
        self.assertIn("./data/xingxun}:${XINGXUN_DATA_ROOT:-/data/xingxun}", source)
        self.assertIn("./data/mongodb-xingxun}:/data/db", source)
        self.assertIn("./data/rabbitmq-xingxun}:/var/lib/rabbitmq", source)
        for service in compose["services"].values():
            self.assertTrue(set(service.get("depends_on", {})).issubset(compose["services"]))

    def test_environment_defaults(self):
        source = (ROOT / ".env.example").read_text(encoding="utf-8")
        self.assertIn("COMPOSE_PROJECT_NAME=xingxun", source)
        self.assertIn("XINGXUN_MONGO_DB=xingxun", source)
        self.assertIn("XINGXUN_MONGODB_DATA_DIR=./data/mongodb-xingxun", source)
        self.assertIn("XINGXUN_RABBITMQ_DATA_DIR=./data/rabbitmq-xingxun", source)

    def test_startup_entrypoints(self):
        web = (ROOT / "backend/start_web_prod.sh").read_text(encoding="utf-8")
        worker = (ROOT / "backend/start_worker_prod.sh").read_text(encoding="utf-8")
        celery = (ROOT / "backend/app/celerytask.py").read_text(encoding="utf-8")
        self.assertIn("app.main:xingxun_app", web)
        self.assertIn("SCAN_QUEUES=xingxuntask", worker)
        self.assertIn("GITHUB_QUEUES=xingxungithub", worker)
        self.assertIn("def xingxun_task", celery)
        self.assertIn("def xingxun_github", celery)

    def test_runtime_configuration(self):
        config = yaml.safe_load((ROOT / "backend/config.yaml").read_text(encoding="utf-8"))
        self.assertIn("XINGXUN", config)
        self.assertEqual(config["MONGO"]["DB"], "xingxun")
        self.assertIn("@rabbitmq:5672/", config["CELERY"]["BROKER_URL"])
        self.assertIn("@mongodb:27017/", config["MONGO"]["URI"])
        self.assertIn("xingxun_app = Flask", (ROOT / "backend/app/main.py").read_text(encoding="utf-8"))

    def test_docker_uses_bullseye_archive_sources(self):
        dockerfile = (ROOT / "Dockerfile").read_text(encoding="utf-8")
        self.assertEqual(dockerfile.count("http://archive.debian.org/"), 4)
        self.assertEqual(dockerfile.count("Acquire::Check-Valid-Until=false"), 2)
        self.assertNotIn("mirrors.aliyun.com/debian", dockerfile)


if __name__ == "__main__":
    unittest.main()
