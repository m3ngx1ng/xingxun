from typing import List
import subprocess
from app import utils
from app.config import Config
import os
import json
import shlex
from app.modules import WihRecord
from app.utils.resource_control import get_env_int
from app.utils.wih_config import write_runtime_wih_rules

logger = utils.get_logger()


class InfoHunter(object):
    # 从JS中收集，子域名，AK SK 等信息
    def __init__(self, sites: list):
        self.sites = set(sites)

        tmp_path = Config.TMP_PATH
        rand_str = utils.random_choices()

        # wih 目标文件
        self.wih_target_path = os.path.join(tmp_path, "wih_target_{}.txt".format(rand_str))

        # wih 结果文件
        self.wih_result_path = os.path.join(tmp_path, "wih_result_{}.json".format(rand_str))
        self.wih_rule_path = os.path.join(
            tmp_path, "wih_rules_{}.yml".format(rand_str)
        )

        self.wih_bin_path = Config.WIH_BIN_PATH

    def _get_target_file(self):
        with open(self.wih_target_path, "w") as f:
            for site in self.sites:
                f.write(site + "\n")

    def _delete_file(self):
        for path in (
            self.wih_target_path, self.wih_result_path, self.wih_rule_path
        ):
            try:
                if os.path.exists(path):
                    os.unlink(path)
            except OSError as exc:
                logger.warning("WIH临时文件清理失败 %s：%s", path, exc)

    def exec_wih(self):
        concurrency = get_env_int("XINGXUN_WIH_CONCURRENCY", 2, 1, 10)
        command = [self.wih_bin_path,
                   "-r {}".format(self.wih_rule_path),
                   "-J",
                   "-o {}".format(self.wih_result_path),
                   "--concurrency {}".format(concurrency),
                   "--log-level zero",  # 不输出日志
                   "--concurrency-per-site 1",  # 每个站点的并发数
                   "--disable-ak-sk-output",  # 禁止 AK/SK 单独保存
                   "-t {}".format(self.wih_target_path),
                   ]

        proxy_url = (Config.EXTERNAL_COMMAND_PROXY_URL or "").strip()
        logger.info("%s，外部命令行代理：%s", " ".join(command), "已配置" if proxy_url else "未配置")
        # 01：命令执行器会重新拆分参数，保留代理凭证中的特殊字符。
        if proxy_url:
            command.append("--proxy {}".format(shlex.quote(proxy_url)))
        utils.exec_system(command, timeout=5 * 24 * 60 * 60)

    def check_have_wih(self) -> bool:
        command = [self.wih_bin_path, "--version"]
        try:
            output = utils.check_output(command, timeout=2 * 60)
            if "version:" in str(output):
                return True
        except Exception as e:
            logger.debug("{}".format(str(e)))

        return False

    def dump_result(self) -> list:
        results = []

        # 检查结果文件是否存在
        if not os.path.exists(self.wih_result_path):
            return results

        with open(self.wih_result_path, "r") as f:
            while True:
                line = f.readline()
                if not line:
                    break

                data = json.loads(line)
                site = data["target"]
                records = data.get("records", [])
                for item in records:
                    content = item["content"]
                    if item["tag"]:
                        content = "{} ({})".format(content, item["tag"])

                    record_dict = {
                        "record_type": item["id"],
                        "content": content,
                        "source": item["source"],
                        "site": site,
                        "fnv_hash": item["hash"],
                    }

                    results.append(WihRecord(**record_dict))

        return results

    def run(self):
        if not self.check_have_wih():
            logger.warning("not found webInfoHunter binary")
            return []

        results = []
        try:
            self._get_target_file()
            write_runtime_wih_rules(Config.WIH_RULE_PATH, self.wih_rule_path)
            self.exec_wih()
            results = self.dump_result()
        finally:
            self._delete_file()

        return results


def run_wih(sites: List[str]) -> List[WihRecord]:
    logger.info("run webInfoHunter, sites: {}".format(len(sites)))
    hunter = InfoHunter(sites)
    results = hunter.run()

    logger.info("webInfoHunter result: {}".format(len(results)))

    return results
