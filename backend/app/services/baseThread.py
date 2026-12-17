import threading
import collections
import time
import requests.exceptions
from lxml import etree
from app import utils
from app.modules import DomainInfo
from app.utils.resource_control import clamp_concurrency
logger = utils.get_logger()


class BaseThread(object):
    def __init__(self, targets, concurrency=6):
        self.concurrency = clamp_concurrency(concurrency)
        self.semaphore = threading.Semaphore(self.concurrency)
        self.targets = targets
        self._summary_lock = threading.Lock()
        self.processed_count = 0
        self.failed_count = 0
        self.error_samples = []
        self.log_task_id = utils.get_log_task_id()

    def _record_success(self):
        with self._summary_lock:
            self.processed_count += 1

    def _record_failure(self, target, error):
        with self._summary_lock:
            self.processed_count += 1
            self.failed_count += 1
            if len(self.error_samples) < 5:
                self.error_samples.append({
                    "target": str(target)[:300],
                    "error": str(error)[:500],
                })

    def get_run_summary(self):
        return {
            "total": len(self.targets),
            "processed": self.processed_count,
            "success": max(0, self.processed_count - self.failed_count),
            "failed": self.failed_count,
            "error_samples": list(self.error_samples),
        }

    def work(self, site):
        raise NotImplementedError()

    def _work(self, url):
        utils.set_log_task_id(self.log_task_id)
        try:
            self.work(url)
            self._record_success()
        except requests.exceptions.RequestException as e:
            self._record_failure(url, e)

        except etree.Error as e:
            self._record_failure(url, e)

        except Exception as e:
            self._record_failure(url, e)
            logger.warning("error on {}".format(url))
            logger.exception(e)

        except BaseException as e:
            logger.warning("BaseException on {}".format(url))
            raise e
        finally:
            utils.clear_log_task_id()
            self.semaphore.release()

    def _run(self):
        deque = collections.deque(maxlen=5000)
        cnt = 0

        for target in self.targets:
            if isinstance(target, str):
                target = target.strip()

            cnt += 1
            logger.debug("[{}/{}] work on {}".format(cnt, len(self.targets), target))

            if not target:
                continue

            self.semaphore.acquire()
            t1 = threading.Thread(target=self._work, args=(target,))
            # 可以快速结束程序
            t1.setDaemon(True)
            t1.start()

            deque.append(t1)

        for t in list(deque):
            while t.is_alive():
                time.sleep(0.2)

        if self.failed_count:
            summary = self.get_run_summary()
            samples = "\n".join(
                "- 目标：{}\n  原因：{}".format(
                    item["target"], item["error"]
                )
                for item in summary["error_samples"]
            )
            logger.warning(
                "%s部分目标处理失败：候选 %s，已处理 %s，成功 %s，失败 %s"
                "%s",
                getattr(self, "log_name", self.__class__.__name__),
                summary["total"], summary["processed"], summary["success"],
                summary["failed"],
                "\n失败样例：\n{}".format(samples) if samples else "",
                extra={
                    "log_title": getattr(
                        self, "log_name", self.__class__.__name__
                    )
                },
            )


class ThreadMap(BaseThread):
    def __init__(self, fun, items, arg=None, concurrency=6):
        super(ThreadMap, self).__init__(targets=items, concurrency=concurrency)
        if not callable(fun):
            raise TypeError("fun must be callable.")

        self._arg = arg
        self._fun = fun
        self._result_map = {}

    def work(self, item):
        if self._arg:
            result = self._fun(item, self._arg)
        else:
            result = self._fun(item)

        if result:
            self._result_map[str(item)] = result

    def run(self):
        self._run()
        return self._result_map


def thread_map(fun, items, arg=None, concurrency=6):
    t = ThreadMap(fun=fun, items=items, arg=arg, concurrency=concurrency)
    return t.run()
