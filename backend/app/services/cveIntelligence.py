import re

from app import utils


CWE_NAMES_ZH = {
    "CWE-20": "输入验证不当",
    "CWE-22": "路径遍历",
    "CWE-59": "链接解析不当",
    "CWE-77": "命令注入",
    "CWE-78": "操作系统命令注入",
    "CWE-79": "跨站脚本（XSS）",
    "CWE-89": "SQL注入",
    "CWE-94": "代码注入",
    "CWE-119": "内存缓冲区操作不当",
    "CWE-120": "缓冲区溢出",
    "CWE-125": "越界读取",
    "CWE-190": "整数溢出",
    "CWE-200": "敏感信息泄露",
    "CWE-269": "权限管理不当",
    "CWE-287": "身份认证不当",
    "CWE-306": "关键功能缺少认证",
    "CWE-312": "敏感信息明文存储",
    "CWE-319": "敏感信息明文传输",
    "CWE-352": "跨站请求伪造（CSRF）",
    "CWE-400": "资源消耗失控（拒绝服务）",
    "CWE-416": "释放后使用（UAF）",
    "CWE-434": "危险文件上传",
    "CWE-476": "空指针解引用",
    "CWE-502": "不安全反序列化",
    "CWE-611": "XML外部实体注入（XXE）",
    "CWE-732": "关键资源权限配置不当",
    "CWE-787": "越界写入",
    "CWE-798": "硬编码凭证",
    "CWE-862": "缺少授权检查",
    "CWE-863": "授权检查不正确",
    "CWE-918": "服务端请求伪造（SSRF）",
    "CWE-943": "NoSQL注入",
    "CWE-1321": "原型链污染",
    "CWE-1336": "服务端模板注入（SSTI）",
}

TEXT_TYPE_RULES = (
    (r"remote code execution|arbitrary code execution|execute arbitrary code", "远程代码执行（RCE）"),
    (r"authentication bypass|bypass authentication", "身份认证绕过"),
    (r"privilege escalation|elevation of privilege", "权限提升"),
    (r"sql injection", "SQL注入"),
    (r"cross[- ]site scripting|\bxss\b", "跨站脚本（XSS）"),
    (r"server[- ]side request forgery|\bssrf\b", "服务端请求伪造（SSRF）"),
    (r"xml external entity|\bxxe\b", "XML外部实体注入（XXE）"),
    (r"command injection|os command", "命令注入"),
    (r"path traversal|directory traversal", "路径遍历"),
    (r"unsafe deserialization|deserialization of untrusted", "不安全反序列化"),
    (r"use[- ]after[- ]free", "释放后使用（UAF）"),
    (r"out[- ]of[- ]bounds write|buffer overflow", "越界写入/缓冲区溢出"),
    (r"out[- ]of[- ]bounds read", "越界读取"),
    (r"information disclosure|sensitive information", "敏感信息泄露"),
    (r"denial of service|resource consumption", "拒绝服务（DoS）"),
)

SEVERITY_ZH = {
    "CRITICAL": "严重",
    "HIGH": "高危",
    "MEDIUM": "中危",
    "LOW": "低危",
    "NONE": "无",
    "UNKNOWN": "未知",
}

CVSS_KEYS = (
    ("cvssV4_0", "4.0"),
    ("cvssV3_1", "3.1"),
    ("cvssV3_0", "3.0"),
    ("cvssV2_0", "2.0"),
)


def _localized_text(items):
    if not isinstance(items, list):
        return ""
    for language in ("zh-CN", "zh", "en"):
        for item in items:
            if isinstance(item, dict) and item.get("lang") == language and item.get("value"):
                return str(item["value"]).strip()
    for item in items:
        if isinstance(item, dict) and item.get("value"):
            return str(item["value"]).strip()
    return ""


def _contains_chinese(value):
    return bool(re.search(r"[\u4e00-\u9fff]", str(value or "")))


def _build_chinese_summary(result):
    description = result.get("desc") or ""
    if _contains_chinese(description):
        return description

    summary = [
        "漏洞类型：{}".format(result.get("vulnerability_type") or "暂未识别"),
        "风险等级：{}".format(result.get("severity_zh") or "未知"),
    ]
    if result.get("affected_products"):
        summary.append("受影响产品：{}".format(result["affected_products"]))
    text = "；".join(summary) + "。"
    if description:
        text += "\n\n官方英文描述：{}".format(description)
    return text


def _severity_from_score(score):
    try:
        score = float(score)
    except (TypeError, ValueError):
        return "UNKNOWN"
    if score >= 9.0:
        return "CRITICAL"
    if score >= 7.0:
        return "HIGH"
    if score >= 4.0:
        return "MEDIUM"
    if score > 0:
        return "LOW"
    return "NONE"


def _all_containers(record):
    containers = record.get("containers") or {}
    result = []
    cna = containers.get("cna")
    if isinstance(cna, dict):
        result.append(cna)
    result.extend(item for item in (containers.get("adp") or []) if isinstance(item, dict))
    return result


def _extract_cvss(containers):
    metrics = []
    fallback_severity = ""
    for container in containers:
        for metric in container.get("metrics") or []:
            if not isinstance(metric, dict):
                continue
            metrics.append(metric)
            other = metric.get("other") or {}
            content = other.get("content") or {}
            if isinstance(content, dict):
                raw = str(content.get("other") or "").upper()
                if raw in SEVERITY_ZH:
                    fallback_severity = raw

    for key, version in CVSS_KEYS:
        for metric in metrics:
            value = metric.get(key)
            if not isinstance(value, dict):
                continue
            score = value.get("baseScore")
            severity = str(value.get("baseSeverity") or "").upper()
            if severity not in SEVERITY_ZH:
                severity = _severity_from_score(score)
            return {
                "severity": severity,
                "severity_zh": SEVERITY_ZH.get(severity, "未知"),
                "cvss_score": score,
                "cvss_version": str(value.get("version") or version),
                "cvss_vector": str(value.get("vectorString") or ""),
            }

    severity = fallback_severity if fallback_severity in SEVERITY_ZH else "UNKNOWN"
    return {
        "severity": severity,
        "severity_zh": SEVERITY_ZH.get(severity, "未知"),
        "cvss_score": None,
        "cvss_version": "",
        "cvss_vector": "",
    }


def _extract_problem_types(cna, title, description):
    cwe_ids = []
    official_names = []
    for group in cna.get("problemTypes") or []:
        if not isinstance(group, dict):
            continue
        for item in group.get("descriptions") or []:
            if not isinstance(item, dict):
                continue
            cwe_id = str(item.get("cweId") or "").upper().strip()
            official = str(item.get("description") or "").strip()
            if not cwe_id:
                match = re.search(r"CWE-\d+", official, re.I)
                cwe_id = match.group(0).upper() if match else ""
            if cwe_id and cwe_id not in cwe_ids:
                cwe_ids.append(cwe_id)
            if official and official not in official_names:
                official_names.append(official)

    text = "{} {}".format(title, description).lower()
    classified = []
    for pattern, label in TEXT_TYPE_RULES:
        if re.search(pattern, text, re.I) and label not in classified:
            classified.append(label)

    cwe_labels = []
    for cwe_id in cwe_ids:
        name = CWE_NAMES_ZH.get(cwe_id)
        if name:
            label = "{} {}".format(cwe_id, name)
        else:
            official = next((name for name in official_names if cwe_id in name.upper()), "")
            label = official or cwe_id
        if label not in cwe_labels:
            cwe_labels.append(label)

    vulnerability_types = classified + [item for item in cwe_labels if item not in classified]
    return {
        "cwe_id": ", ".join(cwe_ids),
        "cwe_ids": cwe_ids,
        "vulnerability_type": "；".join(vulnerability_types) or "暂未识别",
    }


def _extract_affected_products(cna):
    products = []
    for affected in cna.get("affected") or []:
        if not isinstance(affected, dict):
            continue
        vendor = str(affected.get("vendor") or "").strip()
        product = str(affected.get("product") or "").strip()
        value = " / ".join(item for item in (vendor, product) if item and item != "n/a")
        if value and value not in products:
            products.append(value)
        if len(products) >= 10:
            break
    return "；".join(products)


def _is_known_exploited(containers):
    for container in containers:
        for metric in container.get("metrics") or []:
            other = metric.get("other") if isinstance(metric, dict) else None
            if isinstance(other, dict) and str(other.get("type") or "").lower() == "kev":
                return True
        for reference in container.get("references") or []:
            if "known-exploited-vulnerabilities" in str(reference.get("url") or "").lower():
                return True
    return False


def normalize_cve_record(record):
    metadata = record.get("cveMetadata") or {}
    containers = _all_containers(record)
    cna = (record.get("containers") or {}).get("cna") or {}
    title = str(cna.get("title") or "").strip()
    description = _localized_text(cna.get("descriptions") or [])
    result = {
        "cve_title": title or "官方暂未提供漏洞名称",
        "desc": description or "官方暂未提供漏洞描述",
        "affected_products": _extract_affected_products(cna),
        "published_at": str(metadata.get("datePublished") or ""),
        "official_updated_at": str(metadata.get("dateUpdated") or ""),
        "official_url": "https://www.cve.org/CVERecord?id={}".format(metadata.get("cveId") or ""),
        "known_exploited": _is_known_exploited(containers),
        "intelligence_source": "CVE.org",
    }
    result.update(_extract_problem_types(cna, title, description))
    result.update(_extract_cvss(containers))
    result["desc_zh"] = _build_chinese_summary(result)
    return result


class CveIntelligenceClient:
    def fetch(self, cve_id):
        url = "https://cveawg.mitre.org/api/cve/{}".format(cve_id)
        response = utils.http_req(url, timeout=(10, 20))
        if not response or response.status_code != 200:
            raise RuntimeError("CVE.org 请求失败")
        data = response.json()
        if (data.get("cveMetadata") or {}).get("state") != "PUBLISHED":
            raise RuntimeError("CVE 记录尚未公开")
        return normalize_cve_record(data)
