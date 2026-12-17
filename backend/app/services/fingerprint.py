import hashlib
from .expr import parse_expression, evaluate_expression

# 缓存，避免重复解析
parsed_cache = {}

WEAK_STANDALONE_CLAUSES = {
    'body="generator"',
    'body="description"',
    'body="title"',
    'body="name"',
    'body="content"',
    'header="Content-Type: application/json"',
}


def sanitize_fingerprint_rule(expression):
    """剔除已证实会命中通用页面的独立OR子句。"""
    expression = str(expression or "").strip()
    if not expression or "&&" in expression:
        return expression, []

    clauses = [item.strip() for item in expression.split(" || ")]
    removed = [item for item in clauses if item in WEAK_STANDALONE_CLAUSES]
    retained = [item for item in clauses if item not in WEAK_STANDALONE_CLAUSES]
    return " || ".join(retained), removed


class FingerPrint:
    def __init__(self, app_name: str, human_rule: str):
        self.app_name = app_name
        self.human_rule = human_rule
        self.parsed = None

    def identify(self, variables: dict) -> bool:
        if self.parsed is None:
            self.build_parsed()

        return evaluate_expression(self.parsed, variables)

    def build_parsed(self):
        rule_hash = hashlib.md5(self.human_rule.encode()).hexdigest()
        if rule_hash in parsed_cache:
            self.parsed = parsed_cache[rule_hash]
        else:
            self.parsed = parse_expression(self.human_rule)
            parsed_cache[rule_hash] = self.parsed
