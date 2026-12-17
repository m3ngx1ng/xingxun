import datetime
import re
import time
import uuid
from lxml import etree
from pymongo import ReturnDocument
from pymongo.errors import DuplicateKeyError
from app import utils
from app.utils.push import telegram_send, dingding_send
from app.config import Config
from app.services.cveIntelligence import CveIntelligenceClient

logger = utils.get_logger()

THREAT_LOCK_SECONDS = 2 * 60 * 60


def acquire_threat_lock(task_type):
    lock_id = "github_threat_lock_{}".format(task_type)
    token = uuid.uuid4().hex
    now = int(time.time())
    lock_db = utils.conn_db("runtime_lock")
    item = lock_db.find_one_and_update(
        {
            "_id": lock_id,
            "$or": [
                {"expires_at": {"$lte": now}},
                {"expires_at": {"$exists": False}},
            ],
        },
        {"$set": {
            "token": token,
            "expires_at": now + THREAT_LOCK_SECONDS,
            "update_time": utils.curr_date(),
        }},
        return_document=ReturnDocument.AFTER,
    )
    if item:
        return token

    try:
        lock_db.insert_one({
            "_id": lock_id,
            "token": token,
            "expires_at": now + THREAT_LOCK_SECONDS,
            "update_time": utils.curr_date(),
        })
        return token
    except DuplicateKeyError:
        return None


def release_threat_lock(task_type, token):
    if not token:
        return
    utils.conn_db("runtime_lock").delete_one({
        "_id": "github_threat_lock_{}".format(task_type),
        "token": token,
    })


def dispatch_threat_intelligence_task(task_type):
    if task_type not in {"cve", "tools", "hackers"}:
        raise ValueError("不支持的 Github 威胁情报任务类型: {}".format(task_type))

    token = acquire_threat_lock(task_type)
    if not token:
        return None

    from app import celerytask
    try:
        return celerytask.github_threat_task.delay(task_type, token)
    except Exception:
        release_threat_lock(task_type, token)
        raise

def get_github_headers():
    return {
        'Authorization': f"token {Config.GITHUB_TOKEN}" if Config.GITHUB_TOKEN else "",
        'Accept': 'application/vnd.github.v3+json'
    }


from app.utils.push import unified_push

class ThreatIntelligencePush:
    @staticmethod
    def push_msg(title, body):
        # Determine push_type from title
        if 'CVE' in title:
            push_type = 'github_cve'
        elif '工具' in title or '监控' in title:
            push_type = 'github_tools'
        elif '大佬' in title or '动态' in title:
            push_type = 'github_hackers'
        else:
            push_type = 'github_leak' # Fallback
            
        unified_push(push_type, title, body)

class GithubCveMonitorTask:
    def __init__(self):
        self.collection = "github_cve_history"
        self.intelligence_client = CveIntelligenceClient()
        
    def fetch_mitre_cve_desc(self, cve_id):
        try:
            url = f"https://cve.mitre.org/cgi-bin/cvename.cgi?name={cve_id}"
            res = utils.http_req(url, timeout=(10, 10))
            if res:
                html = etree.HTML(res.text)
                des = html.xpath('//*[@id="GeneratedTable"]/table//tr[4]/td/text()')[0].strip()
                return des
        except Exception as e:
            logger.warning(f"Fetch MITRE desc failed for {cve_id}: {e}")
        return "No description available on MITRE yet."

    def fetch_official_intelligence(self, cve_id):
        now = int(time.time())
        try:
            data = self.intelligence_client.fetch(cve_id)
            data.update({
                "enriched_at": utils.curr_date(),
                "last_enrich_attempt": now,
                "next_enrich_at": now + (24 * 3600 if data.get("severity") == "UNKNOWN" else 0),
            })
            return data, True
        except Exception as exc:
            logger.warning("Fetch official CVE intelligence failed for %s: %s", cve_id, exc)
            return {
                "cve_title": "官方情报暂未补全",
                "vulnerability_type": "暂未识别",
                "cwe_id": "",
                "cwe_ids": [],
                "severity": "UNKNOWN",
                "severity_zh": "未知",
                "cvss_score": None,
                "cvss_version": "",
                "cvss_vector": "",
                "known_exploited": False,
                "affected_products": "",
                "published_at": "",
                "official_updated_at": "",
                "official_url": "https://www.cve.org/CVERecord?id={}".format(cve_id),
                "intelligence_source": "MITRE页面降级",
                "desc": self.fetch_mitre_cve_desc(cve_id),
                "last_enrich_attempt": now,
                "next_enrich_at": now + 3600,
            }, False

    def enrich_history(self, db, limit=10):
        """分批补全旧数据，并定期重试尚无评分的新 CVE。"""
        now = int(time.time())
        query = {
            "$or": [
                {
                    "$and": [
                        {"enriched_at": {"$exists": False}},
                        {"$or": [
                            {"next_enrich_at": {"$exists": False}},
                            {"next_enrich_at": {"$lte": now}},
                        ]},
                    ]
                },
                {"severity": "UNKNOWN", "next_enrich_at": {"$lte": now}},
                {"desc_zh": {"$exists": False}},
            ]
        }
        for item in db.find(query).sort("insert_time", -1).limit(limit):
            cve_id = item.get("cve_name")
            if not cve_id:
                continue
            data, _success = self.fetch_official_intelligence(cve_id)
            db.update_one({"_id": item["_id"]}, {"$set": data})

    @staticmethod
    def build_push_body(cve_id, repo_url, intelligence):
        score = intelligence.get("cvss_score")
        cvss = "未提供"
        if score is not None:
            cvss = "{}（CVSS {}）".format(
                score,
                intelligence.get("cvss_version") or "未知版本",
            )
        return (
            f"**CVE 编号：** {cve_id}\n\n"
            f"**漏洞名称：** {intelligence.get('cve_title') or '暂未提供'}\n\n"
            f"**漏洞类型：** {intelligence.get('vulnerability_type') or '暂未识别'}\n\n"
            f"**CWE：** {intelligence.get('cwe_id') or '暂未提供'}\n\n"
            f"**风险等级：** {intelligence.get('severity_zh') or '未知'}\n\n"
            f"**CVSS：** {cvss}\n\n"
            f"**CVSS 向量：** {intelligence.get('cvss_vector') or '暂未提供'}\n\n"
            f"**已知在野利用：** {'是' if intelligence.get('known_exploited') else '否'}\n\n"
            f"**受影响产品：** {intelligence.get('affected_products') or '暂未提供'}\n\n"
            f"**项目地址：** [{repo_url}]({repo_url})\n\n"
            f"**官方描述：**\n\n"
            f"{intelligence.get('desc_zh') or intelligence.get('desc') or '暂未提供'}"
        )

    def run(self):
        logger.info("Starting Github CVE Monitor Task...")
        year = datetime.datetime.now().year
        today_date = str(datetime.date.today())
        api = f"https://api.github.com/search/repositories?q=CVE-{year}&sort=updated&per_page=100"
        db = utils.conn_db(self.collection)
        
        try:
            res = utils.github_http_req(api, headers=get_github_headers(), timeout=(10, 10))
            if not res or res.status_code != 200:
                logger.error("Failed to fetch Github repos for CVE.")
                self.enrich_history(db)
                return False

            items = res.json().get('items', [])[:100]

            for item in items:
                cve_name_raw = item['name'].upper()
                cve_match = re.findall(r'(CVE-\d+-\d+)', cve_name_raw)
                if not cve_match:
                    continue
                    
                cve_id = cve_match[0]
                pushed_at = ""
                try:
                    pushed_at = re.findall(r'\d{4}-\d{2}-\d{2}', item.get('pushed_at', ''))[0]
                except:
                    continue
                repo_url = item['html_url']

                if pushed_at != today_date:
                    continue

                if db.find_one({"cve_name": cve_id}):
                    continue 
                
                logger.info(f"New CVE found: {cve_id}")
                intelligence, _success = self.fetch_official_intelligence(cve_id)
                
                title = f"🚨 发现新公开的 {cve_id} Github 利用代码！"
                body = self.build_push_body(cve_id, repo_url, intelligence)
                ThreatIntelligencePush.push_msg(title, body)

                history = {
                    "cve_name": cve_id,
                    "cve_url": repo_url,
                    "pushed_at": today_date,
                    "repo_name": item.get("full_name") or item.get("name"),
                    "repo_description": item.get("description") or "",
                    "repo_stars": item.get("stargazers_count") or 0,
                    "insert_time": utils.curr_date(),
                }
                history.update(intelligence)
                db.insert_one(history)

            self.enrich_history(db)
            return True
        except Exception as e:
            logger.exception(f"GithubCveMonitorTask Error: {e}")
            return False


class GithubToolsMonitorTask:
    def __init__(self):
        self.collection = "github_tools_target"

    def run(self):
        logger.info("Starting Github Tools Monitor Task...")
        db = utils.conn_db(self.collection)
        targets = list(db.find({})) 
        success = True
        
        for target in targets:
            repo_url = target.get('repo_url')
            if not repo_url:
                success = False
                continue
                
            try:
                api_releases = f"{repo_url}/releases"
                res = utils.github_http_req(api_releases, headers=get_github_headers(), timeout=(10, 10))
                
                if not res or res.status_code != 200:
                    success = False
                    continue

                if len(res.json()) > 0:
                    latest = res.json()[0]
                    new_tag = latest.get('tag_name', '')
                    try:
                        new_pushed_at = re.findall(r'\d{4}-\d{2}-\d{2}', latest.get('published_at', ''))[0]
                    except:
                        new_pushed_at = ""
                    
                    old_tag = target.get('last_tag', '')
                    if new_tag != old_tag:
                        # 只有非首次监控（old_tag不为空）时，才推送更新通知
                        if old_tag != '':
                            update_log = latest.get('body', 'No update log provided.')
                            download_url = latest.get('html_url')
                            tool_name = repo_url.split('/')[-1]
                            
                            title = f"🛠️ 工具 [{tool_name}] 发布了新版本: {new_tag}"
                            body = f"**地址**: {download_url}\n**更新日志**:\n{update_log}"
                            
                            ThreatIntelligencePush.push_msg(title, body)
                            
                        # 无论是否首次，都更新数据库记录为最新版本
                        db.update_one({"_id": target["_id"]}, {"$set": {"last_tag": new_tag, "last_commit_time": new_pushed_at}})
            except Exception as e:
                logger.error(f"Failed to check tool {repo_url}: {e}")
                success = False
        return success

class GithubHackersMonitorTask:
    def __init__(self):
        self.collection = "github_hackers_target"
        self.history_collection = "github_hackers_history" # 记录推送过的仓库，避免重复
        
    def run(self):
        logger.info("Starting Github Hackers Monitor Task...")
        db = utils.conn_db(self.collection)
        history_db = utils.conn_db(self.history_collection)
        
        targets = list(db.find({}))
        today_date = str(datetime.date.today())
        success = True
        
        for target in targets:
            github_id = target.get('github_id')
            if not github_id:
                success = False
                continue
                
            try:
                api = f"https://api.github.com/users/{github_id}/repos?sort=created&direction=desc"
                res = utils.github_http_req(api, headers=get_github_headers(), timeout=(10, 10))
                
                if not res or res.status_code != 200:
                    success = False
                    continue
                    
                repos = res.json()
                for repo in repos:
                    # 避免遍历太多，只看最近几条
                    if isinstance(repo, dict):
                        fork = repo.get('fork', False)
                        created_at_raw = repo.get('created_at', '')
                        if not created_at_raw: continue
                        
                        created_at = re.findall(r'\d{4}-\d{2}-\d{2}', created_at_raw)
                        if created_at and created_at[0] == today_date and not fork:
                            full_name = repo.get('full_name')
                            # 检查是否已推送
                            if not history_db.find_one({"full_name": full_name}):
                                name = repo.get('name')
                                description = repo.get('description') or "作者未写描述"
                                download_url = repo.get('html_url')
                                
                                title = f"👨‍💻 大佬 [{github_id}] 分享了一款新工具!"
                                body = (
                                    f"**工具名称**: {name}\n"
                                    f"**项目地址**: {download_url}\n"
                                    f"**工具描述**: {description}\n"
                                )
                                ThreatIntelligencePush.push_msg(title, body)
                                
                                history_db.insert_one({
                                    "full_name": full_name,
                                    "insert_time": utils.curr_date()
                                })
            except Exception as e:
                logger.error(f"Failed to check hacker {github_id}: {e}")
                success = False
        return success

LAST_RUN = {
    "cve": 0,
    "tools": 0,
    "hackers": 0
}


def normalize_threat_interval(value):
    if isinstance(value, bool):
        return 6
    if not isinstance(value, (int, str)):
        return 6
    if isinstance(value, str) and not value.strip().isdigit():
        return 6
    try:
        value = int(value)
    except (TypeError, ValueError):
        return 6
    if value < 1 or value > 168:
        return 6
    return value


def run_threat_intelligence_task(task_type, lock_token=None):
    task_map = {
        "cve": GithubCveMonitorTask,
        "tools": GithubToolsMonitorTask,
        "hackers": GithubHackersMonitorTask,
    }
    task_class = task_map.get(task_type)
    if not task_class:
        raise ValueError("不支持的 Github 威胁情报任务类型: {}".format(task_type))

    token = lock_token or acquire_threat_lock(task_type)
    if not token:
        logger.info("Github 威胁情报任务已在执行或排队，跳过: %s", task_type)
        return None

    lock = utils.conn_db("runtime_lock").find_one({
        "_id": "github_threat_lock_{}".format(task_type),
        "token": token,
    })
    if not lock:
        logger.info("Github 威胁情报消息锁已失效，跳过旧消息: %s", task_type)
        return None

    try:
        return task_class().run()
    finally:
        release_threat_lock(task_type, token)

def threat_intelligence_scheduler():
    now = time.time()
    # CVE 抓取频率通过 DB 动态配置
    conf = utils.conn_db("system_config").find_one({"_id": "cve_radar_config"}) or {"enabled": False, "interval": 6}
    if conf.get("enabled", False):
        cve_interval_hours = normalize_threat_interval(conf.get("interval", 6))
        if now - LAST_RUN["cve"] > 3600 * cve_interval_hours:
            try:
                dispatch_threat_intelligence_task("cve")
                LAST_RUN["cve"] = now
            except Exception as e:
                logger.error(f"CVE schedule error: {e}")
        
    # Tools 抓取频率通过 DB 动态配置
    tools_conf = utils.conn_db("system_config").find_one({"_id": "tools_radar_config"}) or {"enabled": False, "interval": 6}
    if tools_conf.get("enabled", False):
        tools_interval_hours = normalize_threat_interval(tools_conf.get("interval", 6))
        if now - LAST_RUN["tools"] > 3600 * tools_interval_hours:
            try:
                dispatch_threat_intelligence_task("tools")
                LAST_RUN["tools"] = now
            except Exception as e:
                logger.error(f"Tools schedule error: {e}")

    # Hackers 抓取频率通过 DB 动态配置
    hackers_conf = utils.conn_db("system_config").find_one({"_id": "hackers_radar_config"}) or {"enabled": False, "interval": 6}
    if hackers_conf.get("enabled", False):
        hackers_interval_hours = normalize_threat_interval(hackers_conf.get("interval", 6))
        if now - LAST_RUN["hackers"] > 3600 * hackers_interval_hours:
            try:
                dispatch_threat_intelligence_task("hackers")
                LAST_RUN["hackers"] = now
            except Exception as e:
                logger.error(f"Hackers schedule error: {e}")
