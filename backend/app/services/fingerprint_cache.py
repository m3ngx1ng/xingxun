from .fingerprint import FingerPrint, sanitize_fingerprint_rule
from app.utils import get_logger, conn_db, load_file, curr_date_obj
import time
import json
import pymongo
from pymongo.errors import BulkWriteError
from app.config import Config

logger = get_logger()


# 用于缓存指纹数据，避免每次请求都从MongoDB中获取数据
class FingerPrintCache:
    def __init__(self):
        self.cache = None
        self.last_update_time = 0
        self.cache_ttl = 60  # seconds

    def is_cache_valid(self):
        return self.cache is not None

    def get_data(self):
        if self.is_cache_valid():
            return self.cache

        # 如果缓存无效，则重新从MongoDB中获取数据
        self.cache = self.fetch_data_from_mongodb()
        return self.cache

    def _auto_seed_if_empty(self):
        db = conn_db('fingerprint')
        db.create_index("name", unique=True)
        if db.count_documents({}) == 0:
            logger.info("Fingerprint collection is empty. Auto-seeding from webapp.json...")
            try:
                web_app_rules = json.loads("\n".join(load_file(Config.web_app_rule)))
                docs = []
                for rule_name, rule_detail in web_app_rules.items():
                    if "fofa_rule" in rule_detail and rule_detail["fofa_rule"]:
                        docs.append({
                            "name": rule_name,
                            "human_rule": rule_detail["fofa_rule"],
                            "update_date": curr_date_obj()
                        })
                if docs:
                    db.insert_many(docs, ordered=False)
                    logger.info(f"Successfully seeded {len(docs)} fingerprints.")
            except BulkWriteError:
                logger.info("Auto-seed concurrency detected: duplicate fingerprints safely ignored.")
            except Exception as e:
                logger.error(f"Failed to auto-seed fingerprints: {e}")

    def fetch_data_from_mongodb(self) -> [FingerPrint]:
        self._auto_seed_if_empty()
        items = list(conn_db('fingerprint').find())
        builtin_rules = self._load_builtin_rules()
        finger_list = []
        invalid_rules = []
        sanitized_count = 0
        empty_after_sanitize = []
        for rule in items:
            name = rule.get('name', '')
            raw_rule = rule.get('human_rule', '')
            human_rule = raw_rule
            removed_clauses = []
            if name in builtin_rules:
                human_rule, removed_clauses = sanitize_fingerprint_rule(raw_rule)
            if removed_clauses:
                sanitized_count += 1
                if human_rule:
                    conn_db('fingerprint').update_one(
                        {'_id': rule.get('_id')},
                        {'$set': {
                            'human_rule': human_rule,
                            'update_date': curr_date_obj(),
                        }},
                    )
            if not human_rule:
                empty_after_sanitize.append(name)
                if name in builtin_rules:
                    conn_db('fingerprint').delete_one({'_id': rule.get('_id')})
                continue
            try:
                finger = FingerPrint(name, human_rule)
                finger.build_parsed()
            except Exception as exc:
                replacement = builtin_rules.get(name)
                if replacement and replacement != human_rule:
                    try:
                        finger = FingerPrint(name, replacement)
                        finger.build_parsed()
                        conn_db('fingerprint').update_one(
                            {'_id': rule.get('_id')},
                            {'$set': {
                                'human_rule': replacement,
                                'update_date': curr_date_obj(),
                            }},
                        )
                        logger.warning(
                            "指纹规则%s无法解析，已使用内置修正规则", name
                        )
                    except Exception as replacement_exc:
                        invalid_rules.append((name, str(replacement_exc)))
                        continue
                else:
                    invalid_rules.append((name, str(exc)))
                    continue
            finger_list.append(finger)

        if sanitized_count:
            logger.warning(
                "已清理%s条指纹规则中的通用误报子句；%s条规则清理后无有效特征，已跳过",
                sanitized_count,
                len(empty_after_sanitize),
            )

        if invalid_rules:
            logger.warning(
                "已跳过%s条无法解析的指纹规则，示例：%s",
                len(invalid_rules),
                "; ".join(
                    "{}: {}".format(name, error[:160])
                    for name, error in invalid_rules[:5]
                ),
            )

        self.last_update_time = time.time()
        return finger_list

    def _load_builtin_rules(self):
        try:
            with open(Config.web_app_rule, 'r', encoding='utf-8') as handle:
                data = json.load(handle)
            rules = {}
            for name, detail in data.items():
                if not isinstance(detail, dict):
                    continue
                expression, _ = sanitize_fingerprint_rule(
                    detail.get('fofa_rule', '')
                )
                if expression:
                    rules[name] = expression
            return rules
        except (OSError, ValueError, TypeError) as exc:
            logger.warning("加载内置指纹规则失败：%s", exc)
            return {}

    def update_cache(self, force=False):
        # 手动更新缓存，带TTL防止高并发启动时频繁查库
        if force or self.cache is None or (time.time() - self.last_update_time > self.cache_ttl):
            self.cache = self.fetch_data_from_mongodb()


finger_db_cache = FingerPrintCache()


def finger_db_identify(variables: dict) -> [str]:
    finger_list = finger_db_cache.get_data()
    finger_name_list = []

    for finger in finger_list:
        try:
            if finger.identify(variables):
                finger_name_list.append(finger.app_name)
        except Exception as e:
            logger.warning("error on identify {} {}".format(finger.app_name, e))

    return finger_name_list


def have_human_rule_from_db(rule: str) -> bool:
    query = {
        "human_rule": rule,
    }

    if conn_db('fingerprint').find_one(query):
        return True
    else:
        return False
