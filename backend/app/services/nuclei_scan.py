import json
import os.path
import subprocess
import shlex

from app.config import Config
from app import utils
from app.toolbox import resolver
from app.utils.resource_control import get_env_int


logger = utils.get_logger()


class NucleiScan(object):
    def __init__(self, targets: list):
        self.targets = targets

        tmp_path = Config.TMP_PATH
        rand_str = utils.random_choices()

        self.nuclei_target_path = os.path.join(tmp_path,
                                               "nuclei_target_{}.txt".format(rand_str))

        self.nuclei_result_path = os.path.join(tmp_path,
                                               "nuclei_result_{}.json".format(rand_str))

        self.nuclei_bin_path = resolver.binary("nuclei")
        self.nuclei_templates_dir = resolver.templates_dir()
        self.concurrency = get_env_int("XINGXUN_NUCLEI_CONCURRENCY", 5, 1, 25)
        self.bulk_size = get_env_int("XINGXUN_NUCLEI_BULK_SIZE", 5, 1, 25)
        self.rate_limit = get_env_int("XINGXUN_NUCLEI_RATE_LIMIT", 50, 1, 1000)

        # 在nuclei 2.9.1 中 将-json 参数改成了 -jsonl 参数。
        self.nuclei_json_flag = None

    def _check_json_flag(self):
        json_flag = ["-json", "-jsonl"]
        for x in json_flag:
            command = [self.nuclei_bin_path, "-duc", x, "-version"]
            pro = subprocess.run(command, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
            if pro.returncode == 0:
                self.nuclei_json_flag = x
                return

        assert self.nuclei_json_flag

    def _delete_file(self):
        try:
            os.unlink(self.nuclei_target_path)
            # 删除结果临时文件
            if os.path.exists(self.nuclei_result_path):
                os.unlink(self.nuclei_result_path)
        except Exception as e:
            logger.warning(e)

    def check_have_nuclei(self) -> bool:
        if not self.nuclei_bin_path:
            return False
        command = [self.nuclei_bin_path, "-version"]
        try:
            pro = subprocess.run(command, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
            if pro.returncode == 0:
                return True
        except Exception as e:
            logger.debug("{}".format(str(e)))

        return False

    def _gen_target_file(self):
        with open(self.nuclei_target_path, "w") as f:
            for domain in self.targets:
                domain = domain.strip()
                if not domain:
                    continue
                f.write(domain + "\n")

    def dump_result(self) -> list:
        results = []
        with open(self.nuclei_result_path, "r") as f:
            while True:
                line = f.readline()
                if not line:
                    break

                data = json.loads(line)
                item = {
                    "template_url": data.get("template-url", ""),
                    "template_id": data.get("template-id", ""),
                    "vuln_name": data.get("info", {}).get("name", ""),
                    "vuln_severity": data.get("info", {}).get("severity", ""),
                    "vuln_url": data.get("matched-at", ""),
                    "curl_command": data.get("curl-command", ""),
                    "target": data.get("host", "")
                }
                # 保存引擎输出的证据及扩展字段，历史摘要无法恢复原文。
                item["raw_result"] = data
                results.append(item)

        return results

    def exec_nuclei(self):
        self._gen_target_file()

        command = [self.nuclei_bin_path, "-duc",
                   "-tags cve,http",
                   "-severity low,medium,high,critical",
                   "-c {}".format(self.concurrency),
                   "-bs {}".format(self.bulk_size),
                   "-rl {}".format(self.rate_limit),
                   "-l {}".format(self.nuclei_target_path),
                   "-t {}".format(self.nuclei_templates_dir),
                   self.nuclei_json_flag,  # 在nuclei 2.9.1 中 将 -json 参数改成了 -jsonl 参数
                   "-stats",
                   "-stats-interval 60",
                   "-o {}".format(self.nuclei_result_path),
                   ]
        proxy_url = (Config.EXTERNAL_COMMAND_PROXY_URL or "").strip()
        logger.info("%s，外部命令行代理：%s", " ".join(command), "已配置" if proxy_url else "未配置")
        # 01：命令执行器会重新拆分参数，保留代理凭证中的特殊字符。
        if proxy_url:
            command.extend(["-proxy", shlex.quote(proxy_url)])
        utils.exec_system(command, timeout=96*60*60)

    def run(self):
        if not self.check_have_nuclei():
            # 不静默返回空结果：工具缺失必须让任务失败并提示，避免误判“扫描完成无漏洞”。
            raise Exception("未找到 Nuclei 可执行文件，请先在「工具库」页面下载安装后再执行扫描")
        if not self.nuclei_templates_dir:
            raise Exception("未找到 Nuclei 模板目录，请先在「工具库」页面下载安装 Nuclei 模板")

        self._check_json_flag()

        self.exec_nuclei()

        results = self.dump_result()

        # 删除临时文件
        self._delete_file()

        return results


def nuclei_scan(targets: list):
    if not targets:
        return []

    n = NucleiScan(targets=targets)
    return n.run()
