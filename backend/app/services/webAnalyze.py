import time
import json
import os
import signal
import subprocess
import tempfile
from app import utils
from app.config import Config
from app.utils.resource_control import component_concurrency
logger = utils.get_logger()


# 批量模式看门狗：每目标预算 25 秒（goto 15s + 静置 3s + 分析），再加 30 秒启动/收尾余量
def _batch_timeout(target_count, concurrency):
    return int(target_count / max(1, concurrency)) * 25 + 30


class WebAnalyze(object):
    """批量动态指纹识别：一个 Chromium 实例复用处理全部目标（浏览器只冷启动一次）。

    driver_pptr.js 改为 JSONL 输出（每目标一行），本类负责：
      - 写批量任务文件 → 起一个 node 进程 → 解析每行结果
      - 逐目标归因成功/失败，保持 BaseThread 式的失败样例统计口径
      - 超时杀进程组时，已输出未超时的行仍可入结果（部分成功优于整批丢弃）
    """

    def __init__(self, sites, concurrency=3):
        self.targets = [s for s in sites if s]
        self.concurrency = concurrency
        self.analyze_map = {}
        self.processed_count = 0
        self.failed_count = 0
        self.error_samples = []
        self.log_name = "WebAnalyze"

    def _record_failure(self, target, error):
        self.processed_count += 1
        self.failed_count += 1
        if len(self.error_samples) < 5:
            self.error_samples.append({
                "target": str(target)[:300],
                "error": str(error)[:500],
            })

    def _parse_jsonl(self, output):
        """逐行解析 driver 的 JSONL 输出，返回 {url: applications} 映射与逐目标错误"""
        results = {}
        errors = {}
        for line in output.decode('utf-8', 'replace').splitlines():
            line = line.strip()
            if not line:
                continue
            try:
                item = json.loads(line)
            except ValueError:
                continue
            url = item.get("url")
            if not url:
                continue
            if item.get("error"):
                # driver 内该目标分析抛错（error 字段非空）
                errors[url] = item["error"]
            else:
                results[url] = item.get("applications", [])
        return results, errors

    def run(self):
        t1 = time.time()
        logger.info("start WebAnalyze {}".format(len(self.targets)))
        try:
            self._run()
        finally:
            elapse = time.time() - t1
            logger.info("end WebAnalyze elapse {}".format(elapse))
            self._log_summary()
        return self.analyze_map

    def _run(self):
        if not self.targets:
            return

        # 写批量任务文件（driver 一个进程处理全部目标）
        fd, task_path = tempfile.mkstemp(suffix=".json")
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as f:
                json.dump({"concurrency": self.concurrency, "targets": self.targets}, f)

            cmd_parameters = ['node', Config.DRIVER_PPTR_JS, '--file={}'.format(task_path)]
            logger.debug("WebAnalyze=> {}".format(" ".join(cmd_parameters)))

            process = subprocess.Popen(
                cmd_parameters,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                start_new_session=True,
            )

            batch_timeout = _batch_timeout(len(self.targets), self.concurrency)
            timed_out = False
            try:
                output, stderr = process.communicate(timeout=batch_timeout)
            except subprocess.TimeoutExpired:
                timed_out = True
                os.killpg(process.pid, signal.SIGTERM)
                try:
                    # SIGTERM 后收一把剩余输出：已分析完的目标结果仍可救回
                    output, stderr = process.communicate(timeout=5)
                except subprocess.TimeoutExpired:
                    os.killpg(process.pid, signal.SIGKILL)
                    output, stderr = process.communicate()
        finally:
            try:
                os.unlink(task_path)
            except OSError:
                pass

        results, errors = self._parse_jsonl(output)

        # 逐目标归因
        for site in self.targets:
            if site in results:
                self.analyze_map[site] = results[site]
                self.processed_count += 1
            elif site in errors:
                self._record_failure(site, errors[site])
            elif timed_out:
                self._record_failure(site, "批量指纹识别超过{}秒（进程被终止）".format(batch_timeout))
            else:
                reason = (
                    "动态指纹识别进程退出码{}：{}".format(
                        process.returncode,
                        stderr.decode('utf-8', 'replace').strip()[:500] or "无错误输出",
                    )
                )
                self._record_failure(site, reason)

    def _log_summary(self):
        if self.failed_count:
            samples = "\n".join(
                "- 目标：{}\n  原因：{}".format(
                    item["target"], item["error"]
                )
                for item in self.error_samples
            )
            logger.warning(
                "%s部分目标处理失败：候选 %s，已处理 %s，成功 %s，失败 %s%s",
                self.log_name,
                len(self.targets), self.processed_count,
                self.processed_count - self.failed_count, self.failed_count,
                "\n失败样例：\n{}".format(samples) if samples else "",
                extra={"log_title": self.log_name},
            )


def web_analyze(sites, concurrency=None):
    concurrency = component_concurrency(
        concurrency, "XINGXUN_WEB_ANALYZE_CONCURRENCY", 3, 16
    )
    s = WebAnalyze(sites, concurrency=concurrency)
    return s.run()
